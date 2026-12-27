"""Unit tests for AddressCorrector write-back (1003-site-address-audit).

All Mist calls are mocked -- no live API is touched. Tests cover the correctable
filter, the per-site review/confirm loop, the fetch-modify-PUT update, and the
fail-soft behavior on permission/API errors.
"""

import logging
import sys  # Model an operator with an interactive terminal.
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest
import requests  # Simulate a structured HTTP rejection without making a request.

from src.mist.resources.site.address_audit import address_corrector as corr_mod
from src.mist.resources.site.address_audit.address_corrector import AddressCorrector
from src.mist.resources.site.address_audit.audit_reporter import AddressAuditReporter  # Inspect the saved private CSV.
from src.mist.resources.site.address_audit.models import AddressRow, AuditResult, MatchedSite
from web_portal.menu_registry import build_static_menu_actions
from web_portal.services.operation import OperationExecutor


def _result(issue="MISSING_SUITE", site_id="s1", mist="100 Main St", suggested="100 Main St Suite 5, Town, FL"):
    """Build an AuditResult for write-back tests."""
    row = AddressRow(
        serial="1", model="SSR130", address="100 Main St Suite 5", city="Town", state="FL", zip_code="33000"
    )
    site = MatchedSite(
        site_id=site_id,
        site_name="Store 181",
        mist_address={"address": mist},
        match_strategy="serial",
    )
    return AuditResult(address_row=row, matched_site=site, issue_type=issue, suggested_address=suggested)


class TestCorrectable:
    """The correctable filter selects only pushable corrections."""

    def test_includes_correctable_states(self):
        """MISSING_SUITE/MISSING_NUMBER/WRONG_STREET/CSV_BETTER/AMBIGUOUS with a diff are included."""
        results = [
            _result(issue=s) for s in ("MISSING_SUITE", "MISSING_NUMBER", "WRONG_STREET", "CSV_BETTER", "AMBIGUOUS")
        ]
        assert len(AddressCorrector(MagicMock()).correctable(results)) == 5

    def test_excludes_non_correctable_states(self):
        """ADDRESS_MATCH / MIST_BETTER / NO_RESULT / UNMATCHED are excluded."""
        results = [_result(issue=s) for s in ("ADDRESS_MATCH", "MIST_BETTER", "NO_RESULT", "UNMATCHED")]
        assert AddressCorrector(MagicMock()).correctable(results) == []

    def test_excludes_when_no_site_id(self):
        """A row without a site_id cannot be pushed."""
        assert AddressCorrector(MagicMock()).correctable([_result(site_id="")]) == []

    def test_excludes_when_suggestion_equals_current(self):
        """No push when the suggestion equals the current Mist address (case-insensitive)."""
        same = _result(mist="100 Main St Suite 5, Town, FL", suggested="100 Main St Suite 5, Town, FL")
        assert AddressCorrector(MagicMock()).correctable([same]) == []


def test_unconfirmed_site_write_fails_even_if_portal_validation_is_bypassed(monkeypatch, tmp_path: Path) -> None:
    """The real per-site prompt aborts a worker without a site write or a success result."""
    monkeypatch.chdir(tmp_path)
    sites = MagicMock()
    monkeypatch.setattr(corr_mod.mistapi.api.v1.sites, "sites", sites)
    corrector = AddressCorrector(None)
    push = Mock(side_effect=AssertionError("A site write requires per-site confirmation."))
    monkeypatch.setattr(corrector, "_push", push)
    menu_actions = build_static_menu_actions()
    menu_actions["195"] = replace(menu_actions["195"], handler=lambda: corrector.review_and_apply([_result()]))
    executor = OperationExecutor(menu_actions, None, None, None)
    run = executor._create_run("195")
    try:
        executor._execute_operation(run, {"input_context_answers": {"address_audit_writeback_gate": "y"}})
    finally:
        executor.shutdown(0)
    assert run["status"] == "failed"
    assert run["error_message"] == "Operation requires interactive input (not available in web portal)"
    assert not run.get("completion_message")
    push.assert_not_called()
    sites.getSiteInfo.assert_not_called()
    sites.updateSiteInfo.assert_not_called()


class TestUpdateSiteAddress:
    """The fetch-modify-PUT mechanics."""

    @pytest.mark.parametrize(
        ("status", "record"),
        [
            (403, {"id": "s1", "address": "OLD"}),
            (503, {"id": "s1", "address": "OLD"}),
            (None, {"id": "s1", "address": "OLD"}),
            (200, {"address": "OLD"}),
            (200, {"id": "other", "address": "OLD"}),
            (200, {"id": "s1", "address": "CHANGED"}),
            (200, {"id": "s1", "address": None}),
        ],
    )
    def test_unverified_review_stops_before_update(
        self, monkeypatch: pytest.MonkeyPatch, status: int | None, record: dict[str, str | None]
    ) -> None:
        """A refused read or a changed target invalidates the approval, even with a plausible response body."""
        sites = Mock()
        sites.getSiteInfo.return_value = Mock(status_code=status, data=record)
        sites.updateSiteInfo.return_value = Mock(status_code=200)
        monkeypatch.setattr(corr_mod.mistapi.api.v1.sites, "sites", sites)
        outcome = AddressCorrector(None)._push("Store", "s1", "OLD", "NEW")
        sites.updateSiteInfo.assert_not_called()
        assert outcome.action == "failed" and "review" in outcome.error.lower()

    def test_fetch_modify_put_preserves_other_fields(self, monkeypatch):
        """Only 'address' changes; everything else in the site record is preserved on PUT."""
        get_resp = MagicMock(status_code=200)
        get_resp.data = {
            "id": "s1",
            "address": "OLD",
            "latlng": {"lat": 1, "lng": 2},
            "timezone": "X",
            "country_code": "US",
        }
        put_resp = MagicMock()
        put_resp.status_code = 200
        sites = MagicMock()
        sites.getSiteInfo.return_value = get_resp
        sites.updateSiteInfo.return_value = put_resp
        monkeypatch.setattr(corr_mod.mistapi.api.v1.sites, "sites", sites)
        api = MagicMock()
        ok = AddressCorrector(api)._update_site_address("s1", "OLD", "NEW ADDRESS")
        assert ok is True
        assert get_resp.data["address"] == "OLD"  # The SDK response remains evidence of the old state.
        body = sites.updateSiteInfo.call_args.args[2]
        assert body["address"] == "NEW ADDRESS"  # changed
        assert body["latlng"] == {"lat": 1, "lng": 2}  # preserved
        assert body["timezone"] == "X" and body["country_code"] == "US"  # preserved

    def test_non_2xx_is_failure(self, monkeypatch):
        """A non-2xx status (e.g. 403 read-only token) is a failed update."""
        get_resp = MagicMock(status_code=200)
        get_resp.data = {"id": "s1", "address": "OLD"}
        put_resp = MagicMock()
        put_resp.status_code = 403
        sites = MagicMock()
        sites.getSiteInfo.return_value = get_resp
        sites.updateSiteInfo.return_value = put_resp
        monkeypatch.setattr(corr_mod.mistapi.api.v1.sites, "sites", sites)
        assert AddressCorrector(MagicMock())._update_site_address("s1", "OLD", "NEW") is False
        sites.updateSiteInfo.assert_called_once()

    def test_empty_site_record_is_failure(self, monkeypatch):
        """An empty/list site payload cannot be written back."""
        get_resp = MagicMock(status_code=200)
        get_resp.data = []
        sites = MagicMock()
        sites.getSiteInfo.return_value = get_resp
        monkeypatch.setattr(corr_mod.mistapi.api.v1.sites, "sites", sites)
        assert AddressCorrector(MagicMock())._update_site_address("s1", "OLD", "NEW") is None
        sites.updateSiteInfo.assert_not_called()

    def test_http_503_push_is_failed_outcome(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """An HTTP 503 update produces a failed outcome without a success message."""
        record = {"id": "s1", "address": "OLD", "latlng": {"lat": 1, "lng": 2}, "timezone": "X"}
        sites = MagicMock()
        sites.getSiteInfo.return_value = MagicMock(status_code=200, data=record.copy())
        sites.updateSiteInfo.return_value = MagicMock(status_code=503)
        monkeypatch.setattr(corr_mod.mistapi.api.v1.sites, "sites", sites)
        api = MagicMock()
        with caplog.at_level(logging.INFO, logger=corr_mod.__name__):
            outcome = AddressCorrector(api)._push("Store 181", "s1", "OLD", "NEW")
        assert outcome.action == "failed"
        assert outcome.error == "update rejected"
        assert (outcome.site_name, outcome.site_id, outcome.before, outcome.after) == ("Store 181", "s1", "OLD", "NEW")
        assert [entry for entry in caplog.record_tuples if entry[1] == logging.WARNING] == [
            (corr_mod.__name__, logging.WARNING, "  FAILED: Mist rejected the update (check token permissions).")
        ]
        assert not any("PUSHED" in message for message in caplog.messages)
        sites.getSiteInfo.assert_called_once_with(api, "s1")
        sites.updateSiteInfo.assert_called_once_with(api, "s1", record | {"address": "NEW"})


class TestReviewAndApply:
    """The per-site review/confirm loop."""

    @pytest.fixture(autouse=True)
    def operator_terminal(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Use interactive streams for the tests that answer per-site prompts."""
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)  # Simulate an operator at the keyboard.
        monkeypatch.setattr(sys.stdout, "isatty", lambda: True)  # Keep the review on a terminal.

    def test_private_decline(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Show the operator both values without placing either one in a diagnostic record."""
        monkeypatch.setattr(sys.stdout, "isatty", lambda: True)  # The capture fixture replaces the terminal.
        monkeypatch.setattr(corr_mod.InputUtils, "safe_input", Mock(return_value="n"))  # Decline this site.
        push = Mock()  # Refusal must prevent the SDK call.
        corrector = AddressCorrector(None)  # The operator needs no account to decline.
        monkeypatch.setattr(corrector, "_push", push)  # Isolate Mist from the review.
        with caplog.at_level(logging.DEBUG):  # Include even debug records in the privacy check.
            row = _result(site_id="Private ID", mist="Private old", suggested="Private new")  # Track all three values.
            outcomes = corrector.review_and_apply([row])  # Check the real decision log.
        text = capsys.readouterr().out  # Inspect the actual prompt context.
        assert "BEFORE: Private old" in text and "AFTER:  Private new" in text  # Both values must be visible.
        assert "1 skipped" in text and "Private" not in caplog.text  # Report counts only to diagnostics.
        assert outcomes[0].action == "skipped"  # Preserve the report outcome.
        push.assert_not_called()  # A decline must make no change.

    def test_no_blind_approval(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A redirected terminal cannot review a correction, even with a queued yes."""
        monkeypatch.setattr(sys.stdout, "isatty", lambda: False)  # Simulate an output pipe.
        answer = Mock(return_value="yes")  # This must not replace a visible review.
        monkeypatch.setattr(corr_mod.InputUtils, "safe_input", answer)  # Detect an unsafe prompt.
        corrector = AddressCorrector(None)  # Exercise the actual per-site gate.
        push = Mock()  # Do not contact a real site.
        monkeypatch.setattr(corrector, "_push", push)  # Trap an accidental write.
        with pytest.raises(EOFError, match="interactive terminal"):  # Stop before any confirmation.
            corrector.review_and_apply([_result()])  # Supply an otherwise eligible change.
        answer.assert_not_called()  # Never ask for a decision without the review.
        push.assert_not_called()  # No site can change.

    def test_yes_pushes_no_skips(self, monkeypatch):
        """'y' pushes the correction; 'n' records a skip; both appear in outcomes."""
        corrector = AddressCorrector(MagicMock())
        monkeypatch.setattr(corrector, "_update_site_address", lambda *_: True)
        answers = iter(["y", "n"])
        monkeypatch.setattr(corr_mod.InputUtils, "safe_input", staticmethod(lambda *a, **k: next(answers)))
        outcomes = corrector.review_and_apply([_result(site_id="s1"), _result(site_id="s2")])
        assert [o.action for o in outcomes] == ["pushed", "skipped"]

    @pytest.mark.parametrize("status", [403, 503, None])
    def test_push_failure_is_failed_outcome(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture, status: int | None
    ) -> None:
        """Preserve the reviewed values and a safe failure reason, not the raw request details."""
        response = requests.Response()  # Error replies can be false in a Boolean check.
        response.status_code = status  # A transport error has no HTTP status.
        failure = requests.HTTPError("private-detail", response=response) if status else RuntimeError("private-detail")
        corrector = AddressCorrector(None)  # Use a simulated update, not an authenticated session.
        monkeypatch.setattr(corrector, "_update_site_address", Mock(side_effect=failure))  # Fail after approval.
        monkeypatch.setattr(corr_mod.InputUtils, "safe_input", Mock(return_value="y"))  # Review the synthetic site.
        with caplog.at_level(logging.DEBUG):  # Include diagnostic records as well as the public notice.
            outcomes = corrector.review_and_apply([_result(mist="Old street", suggested="New street")])
            report = AddressAuditReporter().save_corrections(outcomes, str(tmp_path))  # Inspect the real CSV.
        saved = Path(report).read_text(encoding="utf-8")  # Verify the error column and the private values together.
        expected = f"HTTP {status}" if status else "RuntimeError"  # Preserve structured error evidence.
        assert outcomes[0].action == "failed" and outcomes[0].error == expected
        assert f"Old street,New street,failed,{expected}" in saved  # Keep both reviewed values.
        assert "private-detail" not in saved + caplog.text  # Never copy the exception message.

    def test_no_targets_returns_empty(self, monkeypatch):
        """With nothing correctable, review_and_apply returns [] and prompts nothing."""
        spy = MagicMock()
        monkeypatch.setattr(corr_mod.InputUtils, "safe_input", spy)
        assert AddressCorrector(MagicMock()).review_and_apply([_result(issue="ADDRESS_MATCH")]) == []
        spy.assert_not_called()
