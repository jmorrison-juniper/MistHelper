"""Unit tests for ComparisonTableRenderer (1003-site-address-audit)."""

import builtins
import logging  # Exercise the production suppression filter.
import sys  # Simulate an attached operator terminal.
from dataclasses import replace  # Avoid changing the shared site fixture.
from pathlib import Path  # Isolate the input choices and report.
from unittest.mock import Mock  # Detect any unapproved correction.

import pytest  # Restore the streams and portal context after each case.

from src.mist.resources.site.address_audit import address_corrector  # Replace the SDK rather than the review.
from src.mist.resources.site.address_audit import comparison_display as display_mod
from src.mist.resources.site.address_audit.audit_engine import AddressAuditEngine  # Use the real output boundary.
from src.mist.resources.site.address_audit.comparison_display import ComparisonTableRenderer
from src.mist.resources.site.address_audit.models import AddressRow, AuditCounters, AuditResult, MatchedSite
from web_portal.services.input_hook import InputInterceptor, web_input_context

_ROW = AddressRow(
    serial="2012233588", model="SSR130", address="100 Main St Suite 5", city="Town", state="FL", zip_code="33000"
)
_SITE = MatchedSite(
    site_id="s1",
    site_name="Store 181",
    mist_address={"address": "100 Main St", "city": "Town", "state": "FL", "zip": "33000"},
    snmp_location="08095 - 100 Main St Suite 5",
    match_strategy="serial",
    match_confidence=1.0,
)


def _result(suggested="100 Main St Suite 5, Town, FL", issue="MISSING_SUITE"):
    """Build an AuditResult for rendering tests."""
    return AuditResult(
        address_row=_ROW,
        matched_site=_SITE,
        issue_type=issue,
        suggested_address=suggested,
        source="Nominatim",
    )


class TestRender:
    """ComparisonTableRenderer.render output."""

    def test_missing_site_and_location(self) -> None:
        """Show placeholders for an unmatched row instead of losing the CSV address."""
        result = _result(suggested="", issue="UNMATCHED")  # Do not suggest a correction without a site.
        result.matched_site = MatchedSite(site_name=None, snmp_location=None)  # No site supplied either label.
        table = ComparisonTableRenderer().render([result])  # Exercise the normal seven columns.
        cells = [cell.strip() for cell in table.splitlines()[3].split("|")[1:-1]]  # Read the data row.
        assert cells[:5] == ["-", "-", "100 Main St Suite 5 Town FL 33000", "(none)", "-"]  # Keep the input.
        assert cells[-1] == "UNMATCHED"  # Never imply that a missing site matched.

    def test_render_contains_headers_and_data(self):
        """The rendered table includes all column headers and the site name."""
        rendered = ComparisonTableRenderer().render([_result()])
        for header in ["Site Name", "Current Mist Address", "Suggested Address", "Issue Type"]:
            assert header in rendered
        assert "Store 181" in rendered
        assert "MISSING_SUITE" in rendered

    def test_long_values_truncated(self):
        """A very long suggested address is truncated with an ellipsis."""
        result = _result(suggested="X" * 100)  # Use a different value for each private column.
        result.matched_site = replace(_SITE, snmp_location="Z" * 80)  # Supply a long SNMP location.
        rendered = ComparisonTableRenderer().render([result])  # Exercise the real terminal layout.
        assert "X" * 37 + "..." in rendered and "X" * 38 not in rendered  # Limit the suggestion to 40 characters.
        assert "Z" * 37 + "..." in rendered and "Z" * 38 not in rendered  # Use the same limit for the location.


def _attach_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """Attach after pytest replaces its setup streams with the test streams."""
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)  # Model the local CLI or SSH terminal.
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)  # Provide an interactive input stream.


class TestOperatorReview:
    """Exercise menu choices inside the audit filter, not only the table return value."""

    def test_terminal_review_and_quit(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Show the comparison and invalid choice, then quit without saving or changing Mist."""
        _attach_terminal(monkeypatch)  # Exercise the interactive review.
        monkeypatch.chdir(tmp_path)  # A mistaken save must not change a real report.
        monkeypatch.setattr(builtins, "input", Mock(side_effect=["x", "q"]))  # Require a second prompt.
        engine = AddressAuditEngine(renderer=None)  # Without a custom renderer, the menu must still show the choices.
        write = Mock()  # Detect any attempt to enter the correction workflow.
        monkeypatch.setattr(engine, "_offer_write_back", write)  # Prevent external changes on regression.
        results = [_result()]  # Include the private columns and a possible correction.
        with engine._console_logs_to_file_only():  # Reproduce the real suppression boundary.
            table = ComparisonTableRenderer().render(results)  # Build the full operator review.
            engine._finish(results, None, AuditCounters(total_rows=1, by_state={"MISSING_SUITE": 1}))  # Quit.
        text = capsys.readouterr().out  # Check visibility rather than just the return value.
        assert table in text and "100 Main St" in text  # The terminal must include the actual comparison.
        assert "Audit complete" in text and "[1]" in text and "[q]" in text  # Explain the available actions.
        assert "Invalid choice" in text and "No file saved." in text  # Confirm the response and safe exit.
        assert not list(tmp_path.rglob("*.csv"))  # Quit must leave no report.
        write.assert_not_called()  # No approval means no correction review.

    @pytest.mark.parametrize("answers", [None, {"address_audit_post_table": "q"}])
    def test_web_review_stays_private(
        self,
        capsys: pytest.CaptureFixture[str],
        caplog: pytest.LogCaptureFixture,
        answers: dict[str, str] | None,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Neither a named nor a positional portal queue owns the process terminal."""
        _attach_terminal(monkeypatch)  # A worker can inherit the terminal of the server.
        with caplog.at_level(logging.DEBUG), web_input_context([], answers):  # Simulate a shared worker with a TTY.
            table = ComparisonTableRenderer().render([_result()])  # Keep the table available to its direct caller.
            if answers is not None:  # Check what the portal receives instead of the table.
                counts = AuditCounters(total_rows=1, by_state={"MISSING_SUITE": 1}, cache_hits=1)  # No private data.
                assert ComparisonTableRenderer().prompt_post_table(counts) == "quit"  # Use the named answer.
                assert "1 MISSING_SUITE" in caplog.text  # The operator still sees the classification count.
                assert "cache hits: 1, external lookups: 0" in caplog.text  # The portal gets the same totals.
        assert "100 Main St" in table  # A missing row must not make the privacy test pass.
        assert "100 Main St" not in caplog.text + capsys.readouterr().out  # No diagnostic or terminal copy.
        ComparisonTableRenderer().render([_result()])  # Restore the operator terminal after portal execution.
        assert "100 Main St" in capsys.readouterr().out  # The portal context must not affect another run.

    def test_redirected_output_hides_review(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Do not copy private columns into redirected output or diagnostic files."""
        monkeypatch.setattr(sys.stdout, "isatty", lambda: False)  # Model a redirected CLI process.
        with caplog.at_level(logging.INFO):  # Capture the actual table log level.
            table = ComparisonTableRenderer().render([_result()])  # The CSV can still use the results.
        assert "Store 181" in table  # Exercise a nonempty table.
        assert "Store 181" not in capsys.readouterr().out + caplog.text  # The output has no terminal owner.

    def test_file_choices_and_save(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Show file choices and save the comparison without approving any correction."""
        _attach_terminal(monkeypatch)  # File names require a local terminal.
        monkeypatch.chdir(tmp_path)  # Confine the report to a temporary directory.
        monkeypatch.setattr(builtins, "input", Mock(side_effect=["0", "2", "3", "q", "1", "n"]))  # Retry both lists.
        engine = AddressAuditEngine()  # Exercise both file selectors and the save branch.
        files = ["first.tsv", "second.csv"]  # Keep the order independent of directory enumeration.
        with engine._console_logs_to_file_only():  # Keep diagnostic noise out of the operator output.
            assert engine._prompt_csv_choice(files) == "second.csv"  # Choose the primary file.
            assert engine._prompt_business_csv_choice(files, files[1]) is None  # Skip the optional authority.
            engine._finish([_result()], None, AuditCounters(total_rows=1, by_state={"MISSING_SUITE": 1}))  # Save.
        text = capsys.readouterr().out  # Verify the operator saw each decision.
        assert "[1] first.tsv" in text and "[2] second.csv (primary file)" in text  # Identify both options.
        assert text.count("Invalid selection") == 2  # Both prompts explain an invalid response.
        assert "Saved to" in text and "No Mist changes made" in text  # Report the two independent outcomes.
        assert len(list((tmp_path / "data").glob("address_audit_*.csv"))) == 1  # The save must be real.

    def test_missing_and_invalid_inputs(
        self, capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Explain the difference between a missing file and an unusable file."""
        monkeypatch.chdir(tmp_path)  # Do not inspect operator files.
        engine = AddressAuditEngine()  # Use the real CSV parser.
        engine.run(None, "org", ui_geocode=None)  # The interactive default must stop before browser setup.
        assert "No CSV/TSV files found" in capsys.readouterr().out  # The operator must know where to start.
        data = tmp_path / "data"  # Use the normal input location.
        data.mkdir(exist_ok=True)  # Prepare the only candidate.
        (data / "empty.csv").write_text("", encoding="utf-8")  # The file contains no usable rows.
        engine.run(None, "org", ui_geocode=False)  # Stop before any external read.
        assert "No valid rows" in capsys.readouterr().out  # Do not report a missing file.


class TestCorrectionReview:
    """Keep rejected and unavailable corrections distinct from successful changes."""

    @pytest.mark.parametrize("status_code", [403, 503])
    def test_rejected_update(
        self, status_code: int, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Report a failed correction on the terminal without a false success."""
        _attach_terminal(monkeypatch)  # Approve only after the test can see the private values.
        monkeypatch.setattr(builtins, "input", Mock(side_effect=["y", "y", "n"]))  # Decline the second report.
        sites = Mock()  # Isolate the full read and update sequence.
        sites.getSiteInfo.return_value = Mock(data={"id": "s1", "address": "100 Main St"}, status_code=200)
        sites.updateSiteInfo.return_value = Mock(status_code=status_code)  # The service rejects the correction.
        monkeypatch.setattr(address_corrector.mistapi.api.v1.sites, "sites", sites)  # Never contact Mist.
        AddressAuditEngine()._offer_write_back([_result()], None)  # Exercise both approvals and the summary.
        sites.updateSiteInfo.assert_called_once()  # A failure must not trigger a second update.
        text = capsys.readouterr().out  # Inspect the operator channel, not a diagnostic.
        assert "FAILED: Mist rejected" in text and "0 pushed, 0 skipped, 1 failed" in text
        assert "PUSHED." not in text  # Make an incorrect success notice fail the test.

    def test_unavailable_terminal(self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        """Return to the menu before accepting a blind site decision."""
        answers = Mock(side_effect=["yes"])  # Allow the batch but no more questions.
        monkeypatch.setattr(builtins, "input", answers)  # Extra prompts must fail the case.
        monkeypatch.setattr(sys.stdin, "isatty", lambda: False)  # No operator owns this stream.
        sites = Mock()  # Detect even a read before the site decision.
        monkeypatch.setattr(address_corrector.mistapi.api.v1.sites, "sites", sites)  # Block network access.
        AddressAuditEngine()._offer_write_back([_result()], None)  # Require a visible private review.
        assert "Address corrections stopped" in capsys.readouterr().out  # Explain why the action stopped.
        assert not sites.mock_calls  # No review means no read or update.
        answers.assert_called_once()  # Only the batch question reached the operator.


class TestPrompt:
    """ComparisonTableRenderer.prompt_post_table choices."""

    def test_exhausted_portal_queue_quits(self, monkeypatch):
        """An exhausted portal queue returns quit after one prompt."""
        prompt_count = 0

        def counted_input(prompt=""):
            """Count each portal prompt before the queue supplies its answer."""
            nonlocal prompt_count
            prompt_count += 1
            return InputInterceptor._patched_input(prompt)

        monkeypatch.setattr(builtins, "input", counted_input)
        with web_input_context([]):
            action = ComparisonTableRenderer().prompt_post_table(AuditCounters())  # Do not infer a choice.
        assert action == "quit"
        assert prompt_count == 1

    def test_save_choice(self, monkeypatch):
        """Entering 1 returns 'save'."""
        monkeypatch.setattr(display_mod.InputUtils, "safe_input", staticmethod(lambda *a, **k: "1"))
        assert ComparisonTableRenderer().prompt_post_table(AuditCounters()) == "save"  # Explicit save.

    def test_quit_choice(self, monkeypatch):
        """Entering q returns 'quit'."""
        monkeypatch.setattr(display_mod.InputUtils, "safe_input", staticmethod(lambda *a, **k: "q"))
        assert ComparisonTableRenderer().prompt_post_table(AuditCounters()) == "quit"  # Explicit refusal.

    def test_invalid_then_valid(self, monkeypatch):
        """An invalid entry re-prompts until a valid choice is given."""
        answers = iter(["x", "1"])
        monkeypatch.setattr(display_mod.InputUtils, "safe_input", staticmethod(lambda *a, **k: next(answers)))
        assert ComparisonTableRenderer().prompt_post_table(AuditCounters()) == "save"  # Retry the invalid choice.
