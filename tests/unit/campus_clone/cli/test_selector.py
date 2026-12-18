"""Behavior tests for the read-only clone selector. Every provider and console is an injected fake."""

from collections.abc import Mapping

import pytest

from src.interfaces.campus_clone.cli.models import (
    CloneSelection,
    OperatorContext,
    ScopeChoice,
    SelectionOutcome,
    SelectionStatus,
)
from src.interfaces.campus_clone.cli.selector import CloneSelectionCli, DiscoveryProviders, _StopSelection
from src.interfaces.campus_clone.cli.validation import SelectionValidationError

MSP_ID = "11111111-1111-1111-1111-111111111111"  # MSP that owns both organizations in these tests
PROD_ORG = "22222222-2222-2222-2222-222222222222"  # Production organization for the source side
LAB_ORG = "33333333-3333-3333-3333-333333333333"  # Lab organization for the destination side
PROD_SITE = "44444444-4444-4444-4444-444444444444"  # Source site inside the production organization
LAB_SITE = "55555555-5555-5555-5555-555555555555"  # Destination site inside the lab organization
SESSION_MARKER = "SESSION-MARKER-NOT-FOR-OUTPUT"  # Text that must never reach operator output


class FakeSession:
    """Stand-in for a caller-supplied session object whose text must never be printed."""

    def __repr__(self) -> str:
        """Return a marker that the tests check for in operator output."""
        return SESSION_MARKER


class ScriptedConsole:
    """Console that returns scripted answers. An exception item in the script is raised instead of returned."""

    def __init__(self, answers: list[str | BaseException]) -> None:
        """Store the script and empty output buffers."""
        self._answers = list(answers)  # Scripted operator answers in order
        self.lines: list[str] = []  # Every line the selector showed
        self.prompts: list[str] = []  # Every prompt the selector asked

    def ask(self, prompt: str) -> str:
        """Return the next scripted answer, raise the scripted exception, or raise EOFError when the script ends."""
        self.prompts.append(prompt)  # Record the prompt for the tests
        if not self._answers:  # An exhausted script behaves like end of input
            raise EOFError
        answer = self._answers.pop(0)  # Take the next scripted item
        if isinstance(answer, BaseException):  # Simulate an interrupt or other raised input
            raise answer
        return answer

    def show(self, text: str) -> None:
        """Record one line of operator output."""
        self.lines.append(text)  # Keep the line for assertions


class FakeReads:
    """Read-only providers that record each call and return scripted rows or a scripted error."""

    def __init__(
        self,
        org_rows: object | None = None,
        sites_by_org: Mapping[str, object] | None = None,
        org_error: BaseException | None = None,
    ) -> None:
        """Store the scripted rows and the optional error for the organization read."""
        self._org_rows = org_rows if org_rows is not None else default_orgs()  # Organization rows to return
        self._sites_by_org = dict(sites_by_org) if sites_by_org is not None else default_sites()  # Sites per org
        self._org_error = org_error  # Error to raise from the organization read, when set
        self.org_calls: list[tuple[object, str]] = []  # Each organization read with its arguments
        self.site_calls: list[tuple[object, str]] = []  # Each site read with its arguments

    def list_msp_orgs(self, mist_session: object, msp_id: str) -> object:
        """Record one organization read and return the scripted rows or raise the scripted error."""
        self.org_calls.append((mist_session, msp_id))  # Record the call before any result
        if self._org_error is not None:  # Simulate a failed read
            raise self._org_error
        return self._org_rows

    def list_org_sites(self, mist_session: object, org_id: str) -> object:
        """Record one site read and return the scripted sites for that organization."""
        self.site_calls.append((mist_session, org_id))  # Record the call before any result
        return self._sites_by_org.get(org_id, [])

    def providers(self) -> DiscoveryProviders:
        """Return the bundle that the selector receives at the composition boundary."""
        return DiscoveryProviders(list_msp_orgs=self.list_msp_orgs, list_org_sites=self.list_org_sites)


def default_orgs() -> list[dict[str, object]]:
    """Return two organizations: one production and one lab."""
    return [{"id": PROD_ORG, "name": "Prod", "msp_id": MSP_ID}, {"id": LAB_ORG, "name": "Lab", "msp_id": MSP_ID}]


def default_sites() -> dict[str, list[dict[str, object]]]:
    """Return one site in each organization, with each site naming its own organization."""
    return {
        PROD_ORG: [{"id": PROD_SITE, "name": "Prod HQ", "org_id": PROD_ORG}],
        LAB_ORG: [{"id": LAB_SITE, "name": "Lab HQ", "org_id": LAB_ORG}],
    }


def default_msps() -> list[dict[str, object]]:
    """Return one MSP row with its name and ID."""
    return [{"id": MSP_ID, "name": "Acme MSP"}]


def build_cli(console: ScriptedConsole, reads: FakeReads, msps: object | None = None) -> CloneSelectionCli:
    """Build the selector with a caller-supplied context and the injected fakes."""
    context = OperatorContext(operator_identity="msp.operator", mist_session=FakeSession())  # Valid context
    rows = msps if msps is not None else default_msps()  # MSP rows, valid unless a test overrides them
    return CloneSelectionCli(context, rows, reads.providers(), console)  # Inject every dependency


def run_selection(
    answers: list[str | BaseException],
    reads: FakeReads | None = None,
    msps: object | None = None,
) -> tuple[SelectionOutcome, ScriptedConsole, FakeReads]:
    """Run one selection with scripted answers and return the outcome, the console, and the reads."""
    console = ScriptedConsole(answers)  # Script the operator
    provider_fakes = reads if reads is not None else FakeReads()  # Default fakes return valid data
    outcome = build_cli(console, provider_fakes, msps).run()  # Run the selection once
    return outcome, console, provider_fakes


class TestHappyPath:
    """A complete, valid run returns four distinct scopes and never authorizes a write."""

    def test_returns_four_distinct_scopes_with_names_and_ids(self) -> None:
        """The chosen names and IDs match the menu picks, and each side reads its own organization."""
        # Picks in order: MSP, source org, source site, destination org, destination site
        outcome, _, reads = run_selection(["1", "1", "1", "2", "1"])

        assert outcome.status is SelectionStatus.SELECTED  # The run completed
        assert outcome.selection == CloneSelection(  # Compare all four scopes and the MSP in one exact check
            msp=ScopeChoice(MSP_ID, "Acme MSP"),  # MSP pick matches the first row
            source_org=ScopeChoice(PROD_ORG, "Prod"),  # Source org is the production org
            source_site=ScopeChoice(PROD_SITE, "Prod HQ"),  # Source site is inside it
            destination_org=ScopeChoice(LAB_ORG, "Lab"),  # Destination org is the lab org
            destination_site=ScopeChoice(LAB_SITE, "Lab HQ"),  # Destination site is inside it
        )
        assert [msp for _, msp in reads.org_calls] == [MSP_ID]  # One organization read for the chosen MSP
        assert [org for _, org in reads.site_calls] == [PROD_ORG, LAB_ORG]  # One site read per chosen organization

    def test_outcome_never_authorizes_a_write(self) -> None:
        """A selected outcome reports write_authorized as False and lists each unavailable feature."""
        outcome, _, _ = run_selection(["1", "1", "1", "2", "1"])

        assert outcome.write_authorized is False  # Selection never grants write permission
        assert any("Cloning is not available" in line for line in outcome.unavailable)  # Cloning is named as missing
        assert any("Writes are not available" in line for line in outcome.unavailable)  # Writes are named as missing

    def test_shows_notice_and_never_claims_completeness(self) -> None:
        """The console states the limits and names inventory completeness as not proven."""
        _, console, _ = run_selection(["1", "1", "1", "2", "1"])

        assert any("Not proven: inventory completeness" in line for line in console.lines)  # Completeness not claimed
        assert any("Cloning is not available" in line for line in console.lines)  # Unavailable features are shown

    def test_passes_session_to_reads_without_printing_it(self) -> None:
        """Reads receive the injected session object itself, and operator output never shows its text."""
        session = FakeSession()  # One session object, so the read can be matched by identity
        console = ScriptedConsole(["1", "1", "1", "2", "1"])  # Complete a full selection
        reads = FakeReads()  # Default fakes return valid data
        context = OperatorContext(operator_identity="msp.operator", mist_session=session)  # Inject the session
        CloneSelectionCli(context, default_msps(), reads.providers(), console).run()  # Run the selection once

        assert reads.org_calls[0][0] is session  # The exact session object reached the read function
        assert all(SESSION_MARKER not in line for line in console.lines)  # The session text stays out of output


class TestRejectedChoices:
    """Invalid and duplicate choices are refused, and the operator can correct them."""

    def test_same_destination_org_as_source_is_refused_then_corrected(self) -> None:
        """Picking the source organization again for the destination shows a refusal, then accepts another."""
        outcome, console, reads = run_selection(["1", "1", "1", "1", "2", "1"])

        assert outcome.status is SelectionStatus.SELECTED  # The corrected choice completed the run
        assert any(line.startswith("Not accepted:") and "different organization" in line for line in console.lines)
        assert [org for _, org in reads.site_calls] == [PROD_ORG, LAB_ORG]  # Only valid orgs were read

    def test_destination_site_equal_to_source_site_fails_after_retries(self) -> None:
        """A destination site with the source site ID is refused on every try, so the run fails closed."""
        sites = default_sites()
        sites[LAB_ORG] = [{"id": PROD_SITE, "name": "Duplicate", "org_id": LAB_ORG}]  # Same ID as the source site
        reads = FakeReads(sites_by_org=sites)

        outcome, console, _ = run_selection(["1", "1", "1", "2"] + ["1"] * 5, reads=reads)

        assert outcome.status is SelectionStatus.FAILED  # No selection after the retries run out
        assert outcome.selection is None  # Nothing was selected
        assert "Too many invalid entries" in outcome.reason
        assert sum(1 for line in console.lines if line.startswith("Not accepted:")) == 5  # Each try was refused

    @pytest.mark.parametrize("entry", ["0", "9", "abc", "-1", "  "])
    def test_out_of_range_or_malformed_entry_is_refused_and_retried(self, entry: str) -> None:
        """A malformed entry shows a refusal and the next valid entry still completes the run."""
        outcome, console, _ = run_selection([entry, "1", "1", "1", "2", "1"])

        assert outcome.status is SelectionStatus.SELECTED  # The later valid entries completed the run
        assert any(line.startswith("Not accepted:") for line in console.lines)  # The bad entry was refused


class TestCancellation:
    """End of input, interrupts, and an explicit quit all end the run as CANCELLED with no selection."""

    def test_default_console_reads_quit_from_terminal(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The default console reads the terminal and cancels before an organization read."""
        prompts: list[str] = []

        def read_quit(prompt: str) -> str:
            prompts.append(prompt)
            return "q"

        monkeypatch.setattr("builtins.input", read_quit)
        reads = FakeReads()
        context = OperatorContext(operator_identity="msp.operator", mist_session=FakeSession())
        outcome = CloneSelectionCli(context, default_msps(), reads.providers(), console=None).run()

        assert outcome.status is SelectionStatus.CANCELLED
        assert outcome.selection is None
        assert reads.org_calls == []
        assert prompts == ["Enter a number from 1 through 1, or q to cancel: "]
        assert "Choose the MSP." in capsys.readouterr().out

    @pytest.mark.parametrize("event", [EOFError("private-input"), KeyboardInterrupt("private-input")])
    def test_cancellation_does_not_retain_input_exception(self, event: BaseException) -> None:
        """Do not keep a private input exception in the internal selection stop."""
        selector = build_cli(ScriptedConsole([event]), FakeReads())
        with pytest.raises(_StopSelection) as error:
            selector._ask("Choose one.")
        assert error.value.__cause__ is None
        assert error.value.__context__ is None

    def test_end_of_input_at_first_prompt_cancels_without_reads(self) -> None:
        """EOF before any choice cancels the run and makes no provider call."""
        outcome, _, reads = run_selection([])

        assert outcome.status is SelectionStatus.CANCELLED  # EOF is a cancellation, not a failure
        assert outcome.selection is None  # Nothing was selected
        assert reads.org_calls == []  # No provider call happened after EOF

    def test_keyboard_interrupt_cancels_safely(self) -> None:
        """Ctrl+C during a menu returns CANCELLED with an operator-safe reason."""
        outcome, _, _ = run_selection(["1", KeyboardInterrupt()])

        assert outcome.status is SelectionStatus.CANCELLED  # The interrupt is handled, not raised
        assert outcome.selection is None  # No partial selection escapes
        assert "interrupted" in outcome.reason

    @pytest.mark.parametrize("word", ["q", "Q", " quit "])
    def test_quit_word_cancels_the_run(self, word: str) -> None:
        """The operator can stop at any prompt by typing a quit word."""
        outcome, _, _ = run_selection([word])

        assert outcome.status is SelectionStatus.CANCELLED  # The quit word ends the run
        assert outcome.selection is None  # No selection was made


class TestFailClosed:
    """Missing identity, empty data, and failed reads stop the run before any choice is made."""

    def test_provider_error_does_not_retain_private_exception_context(self) -> None:
        """Do not retain a provider error inside the internal selection stop."""
        selector = build_cli(ScriptedConsole([]), FakeReads())

        def fail() -> object:
            raise OSError("private-provider-marker")

        with pytest.raises(_StopSelection) as error:
            selector._read("organizations", fail)
        assert error.value.__context__ is None

    def test_validation_does_not_retain_validator_traceback(self) -> None:
        """Do not retain a validator traceback inside the internal selection stop."""
        selector = build_cli(ScriptedConsole([]), FakeReads())

        def fail() -> object:
            raise SelectionValidationError("Invalid input.")

        with pytest.raises(_StopSelection) as error:
            selector._validate(fail)
        assert error.value.__cause__ is None
        assert error.value.__context__ is None

    @pytest.mark.parametrize("identity", [None, "  "])
    def test_missing_identity_fails_before_any_read(self, identity: object) -> None:
        """A missing or blank identity fails the run before the provider is called."""
        console = ScriptedConsole(["1"])
        reads = FakeReads()
        context = OperatorContext(operator_identity=identity, mist_session=FakeSession())  # type: ignore[arg-type]
        outcome = CloneSelectionCli(context, default_msps(), reads.providers(), console).run()

        assert outcome.status is SelectionStatus.FAILED  # Identity is required
        assert reads.org_calls == []  # The provider was never called

    def test_missing_session_fails_before_any_read(self) -> None:
        """A None session fails the run before the provider is called."""
        console = ScriptedConsole(["1"])
        reads = FakeReads()
        context = OperatorContext(operator_identity="msp.operator", mist_session=None)
        outcome = CloneSelectionCli(context, default_msps(), reads.providers(), console).run()

        assert outcome.status is SelectionStatus.FAILED  # Session is required
        assert "session is missing" in outcome.reason
        assert reads.org_calls == []  # The provider was never called

    def test_empty_msp_list_fails(self) -> None:
        """An empty MSP list means nothing can be selected, so the run fails."""
        outcome, _, _ = run_selection(["1"], msps=[])

        assert outcome.status is SelectionStatus.FAILED  # Empty data fails closed
        assert outcome.selection is None

    def test_empty_organization_list_fails(self) -> None:
        """An organization read that returns no rows fails the run before any org is chosen."""
        outcome, _, _ = run_selection(["1"], reads=FakeReads(org_rows=[]))

        assert outcome.status is SelectionStatus.FAILED  # No organization can be selected
        assert "empty" in outcome.reason

    def test_empty_site_list_fails(self) -> None:
        """A site read that returns no rows fails the run before a site is chosen."""
        reads = FakeReads(sites_by_org={PROD_ORG: []})

        outcome, _, _ = run_selection(["1", "1"], reads=reads)

        assert outcome.status is SelectionStatus.FAILED  # No site can be selected
        assert outcome.selection is None

    def test_provider_error_fails_without_leaking_its_message(self) -> None:
        """A failed read returns FAILED with the read label only, and the error text stays out of output."""
        secret_url = "https://mist.example/api/v1/msps/secret-token"
        reads = FakeReads(org_error=OSError(secret_url))

        outcome, console, _ = run_selection(["1"], reads=reads)

        assert outcome.status is SelectionStatus.FAILED  # A read failure is not a selection
        assert "organizations could not be read" in outcome.reason
        assert all("secret-token" not in line for line in console.lines + [outcome.reason])  # Message not copied
