"""Tests that the selector never claims identity or session authentication, never leaks provider text,
and matches its input contract."""

import logging

import pytest

from src.interfaces.campus_clone.cli import selector as selector_module
from src.interfaces.campus_clone.cli.models import OperatorContext, SelectionOutcome, SelectionStatus
from src.interfaces.campus_clone.cli.selector import CloneSelectionCli
from src.interfaces.campus_clone.cli.validation import ChoiceValidator, SelectionValidationError
from src.interfaces.campus_clone.discovery.msp_orgs.schema.records import MspOrgDiscoveryResult, MspOrgRecord
from src.interfaces.campus_clone.discovery.site.site_list.schema.records import SiteRecord
from tests.unit.campus_clone.cli.test_selector import (
    LAB_ORG,
    MSP_ID,
    PROD_ORG,
    FakeReads,
    FakeSession,
    ScriptedConsole,
    build_cli,
    default_msps,
    run_selection,
)

HAPPY_ANSWERS = ["1", "1", "1", "2", "1"]  # MSP, source org, source site, destination org, destination site
SECRET_TEXT = "https://mist.example/api/v1/msps/secret-token"  # Provider error text that must never leave the selector


def is_affirmative_verification(line: str) -> bool:
    """Return True when a line says something was verified or authenticated without the word unverified."""
    lowered = line.lower()  # Compare without letter case
    if "unverified" in lowered:  # A line that names the gap is an honest statement
        return False
    return "verified" in lowered or "authenticated" in lowered  # Any other mention is a claim


class TestUnverifiedAuthentication:
    """Identity and session are caller supplied, so every output must mark them as unverified."""

    def test_outcome_lists_identity_and_session_as_unverified(self) -> None:
        """A selection outcome names both caller-supplied inputs as unverified."""
        outcome, _, _ = run_selection(HAPPY_ANSWERS, reads=None)

        assert "operator identity" in outcome.unverified  # Identity is not checked against any directory
        assert "Mist session authentication" in outcome.unverified  # Session is only checked for presence

    def test_summary_labels_identity_as_unverified(self) -> None:
        """The operator line says the identity is unverified and was supplied by the caller."""
        _, console, _ = run_selection(HAPPY_ANSWERS)

        operator_lines = [line for line in console.lines if line.startswith("Operator identity (unverified")]
        assert operator_lines == ["Operator identity (unverified, supplied by the caller): msp.operator"]

    def test_notice_states_session_authentication_is_unverified(self) -> None:
        """The notice shown before the menus names the session as unverified."""
        _, console, _ = run_selection([])  # End of input after the notice

        assert any("Mist session authentication is unverified" in line for line in console.lines)

    def test_scope_selection_does_not_claim_a_device_selection(self) -> None:
        """The scope selector reports that it does not select devices."""
        outcome, console, _ = run_selection(HAPPY_ANSWERS)

        assert outcome.selected_devices == ()
        assert "Scope selection alone does not select devices." in console.lines

    def test_no_output_line_claims_verification_or_authentication(self) -> None:
        """No operator line says that a user or identity was verified or authenticated."""
        _, console, _ = run_selection(HAPPY_ANSWERS)

        claims = [line for line in console.lines if is_affirmative_verification(line)]  # Every false claim
        assert claims == []

    @pytest.mark.parametrize("answers", [[], ["q"], ["1"] * 5])
    def test_no_write_is_authorized_for_any_status(self, answers: list[str]) -> None:
        """Cancelled and failed runs, like selected runs, never authorize a write."""
        outcome, _, _ = run_selection(answers)

        assert outcome.status is not SelectionStatus.SELECTED  # These runs did not select anything
        assert outcome.write_authorized is False  # Write denial holds for every status


class TestNoneInput:
    """A missing input stops the run before any provider call, and a missing console falls back safely."""

    def test_none_rows_fail_closed_without_any_provider_call(self) -> None:
        """A None MSP row input fails the run as FAILED and makes no organization read."""
        console = ScriptedConsole(["1"])  # The operator would pick one item if the run reached the menu
        reads = FakeReads()  # Records every provider call for the assertion
        context = OperatorContext(operator_identity="msp.operator", mist_session=FakeSession())  # Valid context
        outcome = CloneSelectionCli(context, None, reads.providers(), console).run()  # None rows, no defaults

        assert outcome.status is SelectionStatus.FAILED  # Missing rows stop the run
        assert reads.org_calls == []  # No provider call happened before the rows were rejected

    def test_none_console_uses_standard_console(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A None console selects the standard console, which this test replaces with a scripted one."""
        scripted = ScriptedConsole(["q"])  # Operator quits at the first prompt
        monkeypatch.setattr(selector_module, "StandardConsole", lambda: scripted)  # Never touch real stdin
        context = OperatorContext(operator_identity="msp.operator", mist_session=FakeSession())  # Valid context
        outcome = CloneSelectionCli(context, default_msps(), FakeReads().providers(), console=None).run()

        assert outcome.status is SelectionStatus.CANCELLED  # The quit word ended the run
        assert scripted.prompts == [
            "Enter a number from 1 through 1, or q to cancel: "
        ]  # The default console got the menu prompt


class TestExceptionPrivacy:
    """Provider error text stays out of logs and outcomes, and the selector never raises it."""

    def test_provider_error_text_never_reaches_logs_or_outcome(self, caplog: pytest.LogCaptureFixture) -> None:
        """A provider error that holds a token-bearing URL leaves no trace in logs or the outcome."""
        caplog.set_level(logging.DEBUG)  # Capture every level the selector emits
        outcome, console, _ = run_selection(["1"], reads=FakeReads(org_error=OSError(SECRET_TEXT)))

        assert outcome.status is SelectionStatus.FAILED  # The read failure is reported as a safe outcome
        assert "secret-token" not in caplog.text  # No log record copied the provider message
        assert "secret-token" not in repr(outcome)  # The outcome holds only the safe reason
        assert all("secret-token" not in line for line in console.lines)  # Output stays clean

    def test_run_returns_outcome_instead_of_raising_provider_error(self) -> None:
        """A provider that raises does not make run raise, so no traceback carries its text to the caller."""
        reads = FakeReads(org_error=RuntimeError(SECRET_TEXT))

        outcome = build_cli(ScriptedConsole(["1"]), reads).run()

        assert isinstance(outcome, SelectionOutcome)  # Control returns normally with an outcome


class TestDiscoveryContract:
    """The selector accepts row mappings, and it rejects the discovery dataclasses without an adapter."""

    def test_rejects_discovery_result_object_as_organization_list(self) -> None:
        """A discovery result object is not a list of rows, so the composition boundary must adapt it."""
        result = MspOrgDiscoveryResult(
            msp_id=MSP_ID,
            orgs=(MspOrgRecord(org_id=PROD_ORG, name="Prod", msp_id_reported=True, orggroup_ids=None),),
        )

        with pytest.raises(SelectionValidationError, match="must be a list"):
            ChoiceValidator().org_choices(result)

    def test_rejects_missing_site_list(self) -> None:
        """A None site list, which means the site read returned nothing, fails closed with a list error."""
        with pytest.raises(SelectionValidationError, match="site list must be a list"):
            ChoiceValidator().site_choices(None, LAB_ORG)  # No rows at all must not become an empty site menu

    def test_rejects_real_site_record_without_name(self) -> None:
        """A site record with no name fails the current contract, which requires a printable name."""
        record = SiteRecord(site_id="44444444-4444-4444-4444-444444444444", org_id=LAB_ORG, name=None)

        with pytest.raises(SelectionValidationError):
            ChoiceValidator().site_choices([record], LAB_ORG)
