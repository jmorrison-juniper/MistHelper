"""Verify paging consistency and grant validation before selected MSP reads."""

from pathlib import Path
from typing import Any

import pytest

from src.interfaces.portals.licensing_comparison.export.history.selection import LicenseHistoryError
from src.interfaces.portals.licensing_comparison.export.history.service import LicenseHistoryService
from tests.integration.web_portal.licensing_comparison import test_service as service_cases
from tests.integration.web_portal.licensing_comparison.access import test_transport_contract as transport
from tests.integration.web_portal.licensing_comparison.access.test_transport_contract import no_wait as no_wait


class TestPagingCompleteness:
    """Reject inconsistent page sequences through the real SDK response boundary."""

    def test_snapshot_total_change_between_pages_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, no_wait: list[float]
    ) -> None:
        """Discard the whole grant when a later page changes its total."""
        first = transport.page(
            200, [transport.org("org-a")], transport.ORGS_PATH + "?page=2", headers=transport.paging(1, 3, 1)
        )
        second = transport.page(200, [transport.org("org-b")], headers=transport.paging(2, 2, 1))
        session = transport.PagedSession({transport.ORGS_PATH + "?page=2": [second]})
        choices, errors = transport.discover_msp(monkeypatch, session, {transport.MSP_ID: first})
        assert choices == []
        assert len(errors) == 1
        assert "incomplete paging evidence" in (errors[0].error or "")

    def test_paging_order_first_page_must_be_one(self, monkeypatch: pytest.MonkeyPatch, no_wait: list[float]) -> None:
        """Reject a read that begins with page two."""
        first = transport.page(200, [transport.org("org-a")], headers=transport.paging(2, 2, 1))
        choices, errors = transport.discover_msp(monkeypatch, transport.PagedSession({}), {transport.MSP_ID: first})
        assert choices == []
        assert len(errors) == 1

    def test_paging_order_skipped_page_is_refused(self, monkeypatch: pytest.MonkeyPatch, no_wait: list[float]) -> None:
        """Reject a continuation that skips page two."""
        first = transport.page(
            200, [transport.org("org-a")], transport.ORGS_PATH + "?page=2", headers=transport.paging(1, 3, 1)
        )
        third = transport.page(
            200, [transport.org("org-b")], transport.ORGS_PATH + "?page=4", headers=transport.paging(3, 3, 1)
        )
        session = transport.PagedSession({transport.ORGS_PATH + "?page=2": [third]})
        choices, errors = transport.discover_msp(monkeypatch, session, {transport.MSP_ID: first})
        assert choices == []
        assert len(errors) == 1

    def test_snapshot_limit_change_between_pages_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, no_wait: list[float]
    ) -> None:
        """Reject a continuation that changes the page limit."""
        first = transport.page(
            200, [transport.org("org-a")], transport.ORGS_PATH + "?page=2", headers=transport.paging(1, 2, 1)
        )
        second = transport.page(200, [], headers=transport.paging(2, 2, 2))
        session = transport.PagedSession({transport.ORGS_PATH + "?page=2": [second]})
        choices, errors = transport.discover_msp(monkeypatch, session, {transport.MSP_ID: first})
        assert choices == []
        assert len(errors) == 1

    def test_snapshot_cumulative_count_mismatch_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, no_wait: list[float]
    ) -> None:
        """Reject a final page that cannot complete the declared total."""
        first = transport.page(
            200, [transport.org("org-a")], transport.ORGS_PATH + "?page=2", headers=transport.paging(1, 2, 1)
        )
        second = transport.page(200, [], headers=transport.paging(2, 2, 1))
        session = transport.PagedSession({transport.ORGS_PATH + "?page=2": [second]})
        choices, errors = transport.discover_msp(monkeypatch, session, {transport.MSP_ID: first})
        assert choices == []
        assert len(errors) == 1


class TestGrantCompleteness:
    """Reject malformed MSP evidence before comparison and history reads."""

    @pytest.mark.parametrize(
        "bad_grant",
        [
            None,
            {"scope": "msp", "msp_id": None},
            {"scope": "msp", "msp_id": ""},
            {"scope": "msp", "msp_id": "bad value"},
            {"scope": "msp", "msp_id": 12},
        ],
    )
    def test_malformed_msp_grant_refuses_discovery(
        self, monkeypatch: pytest.MonkeyPatch, no_wait: list[float], bad_grant: Any
    ) -> None:
        """Do not conceal a malformed privilege beside a valid MSP grant."""
        grants = [{"scope": "msp", "msp_id": transport.MSP_ID}, bad_grant]
        monkeypatch.setattr(
            transport.licensing_api.self_api, "getSelf", lambda _session: transport.page(200, {"privileges": grants})
        )
        context = transport.ServiceContext(transport.PagedSession({}), None, None, {})
        choices, errors = transport.OrganizationAccess(context, transport.MistApiRequester(context)).discover()
        assert choices == []
        assert len(errors) == 1
        assert "invalid access grants" in (errors[0].error or "")

    def test_malformed_msp_grant_stops_selected_reads_before_license_calls(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Reject comparison before any MSP list or license request."""
        grants = [{"scope": "msp", "msp_id": "msp-1"}, {"scope": "msp", "msp_id": None}]
        api = service_cases.StubMistApi(
            monkeypatch, {"getSelf": service_cases.api_response(200, {"privileges": grants})}
        )
        payload, error, status = service_cases.service_for_test().compare(["org-2"], [], {})
        assert payload is None
        assert error == "Organization discovery is incomplete. Refresh the organization list and try again."
        assert status == 503
        assert [call[0] for call in api.calls] == ["getSelf"]

    def test_history_export_refuses_an_msp_selection_when_a_grant_is_malformed(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Reject unverified MSP selections before any history file or license read."""
        grants = [{"scope": "msp", "msp_id": "msp-1"}, {"scope": "msp", "msp_id": None}]
        api = service_cases.StubMistApi(
            monkeypatch, {"getSelf": service_cases.api_response(200, {"privileges": grants})}
        )
        service = LicenseHistoryService(transport.ServiceContext(service_cases.API_SESSION, "org-1", "Primary", {}))
        with pytest.raises(LicenseHistoryError, match="cannot access one selected organization"):
            service.export(["org-2"], ["json", "yaml", "csv"], tmp_path)
        assert [call[0] for call in api.calls] == ["getSelf"]
        assert list(tmp_path.iterdir()) == []
