"""Verify export selection against the browser's complete discovery snapshot."""

from unittest.mock import Mock

import pytest

from src.interfaces.portals.licensing_comparison.export.history.selection import LicenseHistoryError
from src.interfaces.portals.licensing_comparison.export.operator_access.operator_bridge import (
    OperatorExportRequest,
    OperatorLicensingBridge,
)
from src.mist.access.auth.operator.sessions.operator_sessions import OperatorSessionService


@pytest.mark.parametrize("selection", [None, [], ["known", "known"], ["unknown"], "known", [None]])
def test_invalid_or_ungranted_selection_never_widens(selection: object) -> None:
    """Refuse a malformed or ungranted request before a job can start."""
    with pytest.raises(LicenseHistoryError) as failure:
        OperatorExportRequest.resolve({"organization_ids": selection}, [{"org_id": "known", "name": "Known"}])
    assert failure.value.message in ("invalid_input", "organization_not_granted")
    assert failure.value.status in (400, 403)


def test_missing_discovery_does_not_trigger_a_discovery_request() -> None:
    """Require a browser-visible snapshot before accepting a selection."""
    with pytest.raises(LicenseHistoryError, match="discovery_required") as failure:
        OperatorExportRequest.resolve({"organization_ids": ["known"]}, None)
    assert failure.value.status == 409


def test_complete_discovered_selection_has_no_separate_count_limit() -> None:
    """Preserve every selected organization and all three default formats."""
    discovered = [{"org_id": f"organization-{number}", "name": f"Organization {number}"} for number in range(51)]
    identifiers = [choice["org_id"] for choice in discovered]
    selection, formats = OperatorExportRequest.resolve({"organization_ids": identifiers}, discovered)
    assert selection.organizations == discovered
    assert selection.requested_count == 51
    assert formats == ["json", "yaml", "csv"]


@pytest.mark.parametrize(
    "payload",
    [
        [],
        None,
        {"organization_ids": ["known"], "formats": []},
        {"organization_ids": ["known"], "formats": ["csv", "csv"]},
    ],
)
def test_invalid_request_or_formats_are_refused(payload: object) -> None:
    """Refuse malformed payloads instead of choosing a broader default."""
    with pytest.raises(LicenseHistoryError, match="invalid_input") as failure:
        OperatorExportRequest.resolve(payload, [{"org_id": "known", "name": "Known"}])
    assert failure.value.status == 400


def test_zero_grants_remain_empty_without_starting_an_export() -> None:
    """An authenticated empty grant list never expands into a shared account export."""
    service = Mock(spec=OperatorSessionService)
    service.status.return_value = {"signed_in": True}
    service.run_licensing.return_value = {"ok": True, "organizations": [], "discovery_errors": []}
    jobs = Mock()
    bridge = OperatorLicensingBridge(service, jobs, {})
    assert bridge.discover("browser-token") == ({"organizations": [], "errors": []}, 200)
    with pytest.raises(LicenseHistoryError, match="organization_not_granted") as failure:
        bridge.start_export("browser-token", {"organization_ids": ["unknown"]})
    assert failure.value.status == 403
    service.run_licensing.assert_called_once_with("browser-token", "organizations", {})
    jobs.submit.assert_not_called()
