"""Verify menu 238 mode selection and the organization license history CLI for every MSP grant count."""

from __future__ import annotations

import builtins
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import mistapi.api.v1.msps.licenses as msp_licenses_sdk
import mistapi.api.v1.msps.orgs as msp_orgs_sdk
import mistapi.api.v1.orgs.licenses as org_licenses_sdk
import mistapi.api.v1.self.self as self_sdk
import pytest

import src.interfaces.portals.licensing_comparison.api as licensing_api
from src.foundation.support.utils.input_utils import InputUtils
from src.operations.exporting.export.msp_license_exporter import MSPLicenseExporter

DIRECT_ORG = "org-direct"  # Organization that the session can read directly.
ORG_A = "org-a"  # First organization in the multi-grant scenarios.
ORG_B = "org-b"  # Second organization in the multi-grant scenarios.
MSP_PAYLOAD: dict[str, Any] = {"licenses": [{"id": "msp-lic-1", "type": "SUB-MAN"}], "amendments": []}

# Each grant case names the grants, the direct organization, the organizations per MSP, and the expected reads.
GRANT_CASES: dict[str, dict[str, Any]] = {
    "zero": {"grants": [], "direct": DIRECT_ORG, "by_msp": {}, "expected": [DIRECT_ORG]},
    "one": {
        "grants": ["msp-1"],
        "direct": None,
        "by_msp": {"msp-1": [(ORG_A, "Alpha"), (ORG_B, "Beta")]},
        "expected": [ORG_A, ORG_B],
    },
    "many": {
        "grants": ["msp-1", "msp-2"],
        "direct": None,
        "by_msp": {"msp-1": [(ORG_A, "Alpha")], "msp-2": [(ORG_B, "Beta")]},
        "expected": [ORG_A, ORG_B],
    },
}


def _ok(data: Any) -> SimpleNamespace:
    """Build a successful SDK-shaped response."""
    return SimpleNamespace(status_code=200, data=data, next=None)


def _orgs_page(rows: list[dict[str, str]]) -> SimpleNamespace:
    """Build a successful organization list with one complete page of Mist paging evidence."""
    paging = {"X-Page-Limit": "1000", "X-Page-Page": "1", "X-Page-Total": str(len(rows))}  # One complete page.
    return SimpleNamespace(status_code=200, data=rows, next=None, headers=paging)


@pytest.fixture
def mist(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    """Serve a synthetic Mist session and record every license read by organization."""
    monkeypatch.chdir(tmp_path)  # WHY: organization exports write to ./data, so keep them in the test folder.
    monkeypatch.setattr(licensing_api.RateLimitingUtils, "get_rate_limited_delay", lambda *_a: (None, 0.0))
    world = SimpleNamespace(grants=[], by_msp={}, summary_orgs=[], msp_fetches=[], self_calls=0)

    def get_self(_session: object) -> SimpleNamespace:
        """Return the session grants and count the discovery call."""
        world.self_calls += 1  # Count discovery so tests can prove that a legacy run skips it.
        return _ok({"privileges": [{"scope": "msp", "msp_id": msp_id} for msp_id in world.grants]})

    def list_msp_orgs(_session: object, msp_id: str) -> SimpleNamespace:
        """Return the organizations that one MSP grant exposes."""
        return _orgs_page([{"id": org_id, "name": name} for org_id, name in world.by_msp.get(msp_id, [])])

    def summary(_session: object, org_id: str) -> SimpleNamespace:
        """Record one organization summary read and return an empty valid root."""
        world.summary_orgs.append(org_id)  # Every organization license read is recorded here.
        return _ok({"licenses": [], "entitled": {}, "summary": {}})

    def msp_licenses(_session: object, msp_id: str) -> SimpleNamespace:
        """Record one legacy MSP license read and return a valid body."""
        world.msp_fetches.append(msp_id)  # The legacy path reads one MSP, never organizations.
        return _ok(MSP_PAYLOAD)

    monkeypatch.setattr(self_sdk, "getSelf", get_self)
    monkeypatch.setattr(msp_orgs_sdk, "listMspOrgs", list_msp_orgs)
    monkeypatch.setattr(org_licenses_sdk, "getOrgLicensesSummary", summary)
    monkeypatch.setattr(org_licenses_sdk, "getOrgLicensesBySite", lambda _s, _o: _ok([]))
    monkeypatch.setattr(msp_licenses_sdk, "listMspLicenses", msp_licenses)
    return world


@pytest.fixture
def menu_session(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Route the menu through a fake active session. The test sets its grants and organization per case."""
    session = MagicMock()  # The menu hands this object to the SDK and to the console.
    session.apisession = MagicMock()  # The SDK boundary receives this session object.
    session.org_id = DIRECT_ORG  # Replaced per grant case by install_case.
    session.msp_privileges = []  # Replaced per grant case by install_case.
    monkeypatch.setattr(
        "src.operations.exporting.export.msp_license_exporter.SourceDependencyResolver",
        session,
    )  # Route the menu through the synthetic session.
    return session


def _install_case(mist: Any, session: Any, case: str) -> None:
    """Load one grant case into the synthetic Mist session and the menu session."""
    definition = GRANT_CASES[case]  # The scenario for this grant count.
    mist.grants = list(definition["grants"])  # Grants that getSelf returns.
    mist.by_msp = dict(definition["by_msp"])  # Organizations that each grant exposes.
    session.org_id = definition["direct"]  # The active organization, or None when the session has none.
    session.msp_privileges = [{"msp_id": grant} for grant in definition["grants"]]  # Cached grants for the picker.


def _script_prompts(monkeypatch: pytest.MonkeyPatch, answers: dict[str, Any]) -> MagicMock:
    """Answer each operator prompt by its context name and fail on any unscripted prompt."""

    def respond(_prompt: str, *_args: Any, **keywords: Any) -> str:
        """Return the scripted answer, raise a scripted interrupt, or fail the test."""
        context = keywords.get("context")  # Each prompt names its context.
        if context not in answers:  # A prompt the test did not script is a failure.
            raise AssertionError(f"unexpected operator prompt: {context}")
        return answers[context]  # The scripted answer for this prompt.

    responder = MagicMock(side_effect=respond)  # Record each prompt for later checks.
    monkeypatch.setattr(InputUtils, "safe_input", responder)  # Replace the operator input for this test.
    return responder


def _history_files(tmp_path: Path) -> list[Path]:
    """Return every organization history file that the export wrote under ./data."""
    data_directory = tmp_path / "data"  # The export writes to the runtime data folder.
    return sorted(data_directory.glob("mist_org_license_history_*")) if data_directory.exists() else []


class TestOrganizationModeForEveryGrantCount:
    """The organization option works with zero, one, and several MSP grants."""

    @pytest.mark.parametrize("case", sorted(GRANT_CASES))
    def test_full_export_reads_each_discovered_organization_and_writes_three_files(
        self, monkeypatch: pytest.MonkeyPatch, mist: Any, menu_session: Any, tmp_path: Path, case: str
    ) -> None:
        """Mode 2 with every organization kept reads each one and writes all three formats."""
        _install_case(mist, menu_session, case)
        _script_prompts(
            monkeypatch,
            {
                "msp_license.mode": "2",
                "license_history.deselect": "",
                "license_history.confirm": "YES",
                "license_history.formats": "",
            },
        )
        MSPLicenseExporter.licenses()
        assert sorted(mist.summary_orgs) == sorted(GRANT_CASES[case]["expected"])  # Each organization, once.
        assert mist.msp_fetches == []  # The organization option never calls the legacy MSP read.
        assert [path.suffix for path in _history_files(tmp_path)] == [".csv", ".json", ".yaml"]  # One run, three files.

    @pytest.mark.parametrize("case", ["one", "many"])
    def test_deselected_organization_is_not_read(
        self, monkeypatch: pytest.MonkeyPatch, mist: Any, menu_session: Any, case: str
    ) -> None:
        """Deselecting the first organization removes it from every license read."""
        _install_case(mist, menu_session, case)
        _script_prompts(
            monkeypatch,
            {
                "msp_license.mode": "2",
                "license_history.deselect": "1",
                "license_history.confirm": "YES",
                "license_history.formats": "json",
            },
        )
        MSPLicenseExporter.licenses()
        assert mist.summary_orgs == GRANT_CASES[case]["expected"][1:]  # Only the remaining organizations were read.

    def test_deselecting_every_organization_reads_nothing_and_writes_nothing(
        self, monkeypatch: pytest.MonkeyPatch, mist: Any, menu_session: Any, tmp_path: Path
    ) -> None:
        """Removing every organization refuses the export, so no license read starts."""
        _install_case(mist, menu_session, "many")
        _script_prompts(monkeypatch, {"msp_license.mode": "2", "license_history.deselect": "1,2"})
        MSPLicenseExporter.licenses()
        assert mist.summary_orgs == []  # The preview refused the empty result.
        assert _history_files(tmp_path) == []  # No file was written.

    @pytest.mark.parametrize("case", sorted(GRANT_CASES))
    def test_no_confirmation_reads_and_writes_nothing(
        self, monkeypatch: pytest.MonkeyPatch, mist: Any, menu_session: Any, tmp_path: Path, case: str
    ) -> None:
        """Any answer other than YES cancels the export before the first license read."""
        _install_case(mist, menu_session, case)
        _script_prompts(
            monkeypatch,
            {"msp_license.mode": "2", "license_history.deselect": "", "license_history.confirm": ""},
        )
        MSPLicenseExporter.licenses()
        assert mist.summary_orgs == []  # A cancelled run sends no license request.
        assert _history_files(tmp_path) == []  # A cancelled run writes no file.

    def test_no_accessible_organization_stops_without_a_license_read(
        self, monkeypatch: pytest.MonkeyPatch, mist: Any, menu_session: Any, tmp_path: Path
    ) -> None:
        """Zero grants and no active organization leave nothing to read, so the export stops."""
        mist.grants = []  # No MSP grant.
        menu_session.org_id = None  # No active organization either.
        menu_session.msp_privileges = []  # The picker has nothing to show.
        _script_prompts(monkeypatch, {"msp_license.mode": "2"})
        MSPLicenseExporter.licenses()
        assert mist.self_calls == 1  # Discovery ran once and found nothing.
        assert mist.summary_orgs == []  # No license request was sent.
        assert _history_files(tmp_path) == []  # No file was written.


class TestModeSelectionKeepsTheLegacyDefault:
    """The MSP export stays the default, and every invalid or unsafe answer stops safely."""

    def test_default_answer_exports_the_only_msp_and_skips_discovery(
        self, monkeypatch: pytest.MonkeyPatch, mist: Any, menu_session: Any, tmp_path: Path
    ) -> None:
        """An empty mode answer with one grant runs the legacy MSP export only."""
        _install_case(mist, menu_session, "one")
        _script_prompts(monkeypatch, {"msp_license.mode": ""})
        MSPLicenseExporter.licenses()
        assert mist.msp_fetches == ["msp-1"]  # The legacy read ran once for the only grant.
        assert mist.self_calls == 0  # The legacy path does not start organization discovery.
        assert mist.summary_orgs == [] and _history_files(tmp_path) == []  # No organization read or history file.

    def test_manual_msp_prompt_still_runs_when_no_grant_exists(
        self, monkeypatch: pytest.MonkeyPatch, mist: Any, menu_session: Any
    ) -> None:
        """With zero grants, mode 1 keeps the manual MSP identifier prompt."""
        _install_case(mist, menu_session, "zero")
        monkeypatch.setattr(InputUtils, "prompt_msp_id", lambda: "msp-typed")  # The manual fallback answer.
        _script_prompts(monkeypatch, {"msp_license.mode": "1"})
        MSPLicenseExporter.licenses()
        assert mist.msp_fetches == ["msp-typed"]  # The typed identifier reached the legacy read.

    def test_end_of_input_at_the_mode_prompt_keeps_the_msp_default(
        self, monkeypatch: pytest.MonkeyPatch, mist: Any, menu_session: Any, tmp_path: Path
    ) -> None:
        """A closed input stream uses the default answer 1 through the real input path."""
        _install_case(mist, menu_session, "one")

        def closed_input(_prompt: str = "") -> str:
            """Simulate a disconnected SSH session at the mode prompt."""
            raise EOFError  # InputUtils converts this into its default answer.

        monkeypatch.setattr(builtins, "input", closed_input)
        MSPLicenseExporter.licenses()
        assert mist.msp_fetches == ["msp-1"]  # The default answer ran the MSP export.
        assert mist.summary_orgs == [] and _history_files(tmp_path) == []  # The organization path never started.

    def test_interrupt_at_the_mode_prompt_never_starts_organization_history(
        self, monkeypatch: pytest.MonkeyPatch, mist: Any, menu_session: Any, tmp_path: Path
    ) -> None:
        """Ctrl+C returns a blank answer, so no organization discovery or read starts."""
        _install_case(mist, menu_session, "many")

        def interrupted_input(_prompt: str = "") -> str:
            """Simulate Ctrl+C at every prompt, which the picker also treats as a cancel."""
            raise KeyboardInterrupt  # InputUtils returns an empty answer for an interrupt.

        monkeypatch.setattr(builtins, "input", interrupted_input)
        MSPLicenseExporter.licenses()
        assert mist.self_calls == 0  # Organization discovery never started.
        assert mist.summary_orgs == [] and mist.msp_fetches == []  # No license read ran.
        assert _history_files(tmp_path) == []  # No file was written.

    @pytest.mark.parametrize("answer", ["x", "3", "all"])
    def test_unknown_mode_answer_stops_before_any_request(
        self, monkeypatch: pytest.MonkeyPatch, mist: Any, menu_session: Any, answer: str
    ) -> None:
        """A mode answer other than 1, 2, or blank stops before discovery or a license read."""
        _install_case(mist, menu_session, "many")
        _script_prompts(monkeypatch, {"msp_license.mode": answer})
        MSPLicenseExporter.licenses()
        assert mist.self_calls == 0  # Discovery never ran.
        assert mist.msp_fetches == [] and mist.summary_orgs == []  # No license read ran in either mode.


class TestPreviewMatchesExport:
    """The export reads exactly the organizations that the operator saw in the preview."""

    def test_organization_found_after_the_preview_is_not_read(
        self, monkeypatch: pytest.MonkeyPatch, mist: Any, menu_session: Any
    ) -> None:
        """Keeping every organization must not pull in an organization that discovery adds later."""
        _install_case(mist, menu_session, "one")  # The preview shows Alpha and Beta.
        discovery_calls = {"count": 0}  # Counts each discovery of the MSP grant.

        def changing_orgs(_session: object, _msp_id: str) -> SimpleNamespace:
            """Return the preview organizations first, then one extra organization on the later discovery."""
            discovery_calls["count"] += 1  # Each call is one discovery pass.
            rows = [(ORG_A, "Alpha"), (ORG_B, "Beta")]  # The organizations that the operator sees.
            if discovery_calls["count"] > 1:  # The export discovers again before it reads.
                rows.append(("org-new", "Newly added"))  # An organization the operator never saw.
            return _orgs_page([{"id": org_id, "name": name} for org_id, name in rows])

        monkeypatch.setattr(msp_orgs_sdk, "listMspOrgs", changing_orgs)
        _script_prompts(
            monkeypatch,
            {
                "msp_license.mode": "2",
                "license_history.deselect": "",
                "license_history.confirm": "YES",
                "license_history.formats": "",
            },
        )
        MSPLicenseExporter.licenses()
        assert discovery_calls["count"] == 2  # One preview discovery and one export discovery.
        assert sorted(mist.summary_orgs) == [ORG_A, ORG_B]  # The new organization was never read.

    def test_organization_removed_after_the_preview_refuses_the_export(
        self, monkeypatch: pytest.MonkeyPatch, mist: Any, menu_session: Any, tmp_path: Path
    ) -> None:
        """A previewed organization that discovery no longer returns stops the export before any read."""
        _install_case(mist, menu_session, "one")
        discovery_calls = {"count": 0}  # Counts each discovery of the MSP grant.

        def shrinking_orgs(_session: object, _msp_id: str) -> SimpleNamespace:
            """Return both organizations for the preview, then only Alpha for the export."""
            discovery_calls["count"] += 1  # Each call is one discovery pass.
            rows = [(ORG_A, "Alpha"), (ORG_B, "Beta")] if discovery_calls["count"] == 1 else [(ORG_A, "Alpha")]
            return _orgs_page([{"id": org_id, "name": name} for org_id, name in rows])

        monkeypatch.setattr(msp_orgs_sdk, "listMspOrgs", shrinking_orgs)
        _script_prompts(
            monkeypatch,
            {
                "msp_license.mode": "2",
                "license_history.deselect": "",
                "license_history.confirm": "YES",
                "license_history.formats": "",
            },
        )
        MSPLicenseExporter.licenses()
        assert mist.summary_orgs == []  # The export refused the stale selection before any read.
        assert _history_files(tmp_path) == []  # No file was written.
