"""Prove the budget boundary between the E2E test phases and the session teardown.

Issue #3517 records the defect. `pytest-timeout` arms one timer for the setup,
the call, and the teardown of each item. Pytest ends every session fixture
inside the teardown phase of the last item, so a slow session teardown once
consumed the budget of one test and ended the process with no report.

How this guard works:
    It writes a synthetic pytest project under a temporary directory and runs
    it in a subprocess, because the thread method of the plugin ends the
    process through `os._exit(1)`. The synthetic project loads the two repair
    hooks from the real `tests/e2e/conftest.py`, so this guard proves the
    shipped code and not a copy. Each synthetic test uses `time.sleep` only.
    The last test also stalls before it reports. The stall models a loaded host,
    so the item budget must still leave room for the teardown to start.
    Timing assertions start before the test loop, so they include all item
    setup, calls, and teardown, but not collection or interpreter startup.
    The reported wall clock cost still includes the whole subprocess.

Why the guard pins the thread method:
    The plugin selects the signal method where `signal.SIGALRM` exists, and the
    signal method raises inside the running frame instead of ending the
    process. The measured evidence of #3517 comes from a Windows workstation,
    which has no `SIGALRM`. The guard passes `--timeout-method=thread` so that
    the same decision runs on every platform.
"""

import json
import logging
import os
import re
import subprocess  # nosec B404 - The guard runs the current interpreter with a fixed argument list.
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import pytest

logger = logging.getLogger(__name__)  # A module logger keeps the record source readable.

REPO_ROOT = Path(__file__).resolve().parents[3]  # The repository root holds the real E2E conftest.
E2E_CONFTEST_PATH = REPO_ROOT / "tests" / "e2e" / "conftest.py"  # The file under test.
REQUIRED_HOOK_NAMES = ("pytest_runtest_teardown", "pytest_runtest_logreport")  # The two repair hooks.

TEST_BUDGET_SECONDS = 4.0  # The synthetic per-item budget, which stands for E2E_TIMEOUT_SECONDS.
LAST_TEST_SLEEP_SECONDS = 1.5  # The last test sleeps before the stall, so the teardown can start in budget.
REPORT_STALL_SECONDS = 1.0  # A stall before the last test reports, which models a loaded host.
TEARDOWN_SLEEP_SECONDS = 6.0  # The synthetic session teardown costs more than one item budget.
GENEROUS_TEARDOWN_BUDGET_SECONDS = 20.0  # A budget that the synthetic teardown cannot exceed.
TIGHT_TEARDOWN_BUDGET_SECONDS = 2.5  # A budget that the synthetic teardown must exceed.
RUN_LIMIT_SECONDS = 120.0  # Stop a stuck subprocess, so this guard cannot block a suite.

SUMMARY_PATTERN = re.compile(r"=+ .*\b(passed|failed|error)\b.* in [0-9.]+s")  # The pytest summary line.

CONFTEST_TEMPLATE = '''"""Synthetic conftest that loads the real MistHelper E2E repair hooks."""

import importlib.util
import sys
import time

import pytest

_SPEC = importlib.util.spec_from_file_location("misthelper_e2e_conftest", r"{conftest_path}")
_MODULE = importlib.util.module_from_spec(_SPEC)
sys.modules["misthelper_e2e_conftest"] = _MODULE
_SPEC.loader.exec_module(_MODULE)

pytest_runtest_logreport = _MODULE.pytest_runtest_logreport


def pytest_collection_modifyitems(config, items):
    mark = pytest.mark.timeout({test_budget})
    for item in items:
        item.add_marker(mark)


@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session):
    root = session.config.rootpath
    (root / "execution-start.marker").write_text(str(time.monotonic()), encoding="ascii")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    if call.when == "call" and item.session.items[-1] is item:  # Stall only the report of the last test.
        time.sleep({report_stall})  # Model the bookkeeping delay of a loaded host.
    yield


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_teardown(item, nextitem):
    if nextitem is None:  # Only the last item starts the session teardown.
        marker = item.config.rootpath / "budget-start.marker"  # Name the marker of the teardown budget.
        marker.write_text(str(time.monotonic()), encoding="ascii")  # Stamp the start before the repair arms.
{repair_call}


@pytest.fixture(scope="session", autouse=True)
def slow_session_teardown(request):
    root = request.config.rootpath
    yield
    (root / "teardown-start.marker").write_text(str(time.monotonic()), encoding="ascii")  # Store the start time.
    print("SESSION TEARDOWN START", flush=True)
    time.sleep({teardown_sleep})
    (root / "teardown-end.marker").write_text("ended", encoding="ascii")
    print("SESSION TEARDOWN END", flush=True)
'''

TEST_MODULE_TEMPLATE = '''"""Synthetic tests that use time.sleep only."""

import time


def test_one_passes():
    time.sleep(0.05)
    assert True


def test_two_fails():
    time.sleep(0.05)
    assert 1 == 2, "This failure must appear in the report."


def test_three_is_slow():
    time.sleep({last_test_sleep})
    assert True
'''


@dataclass
class PytestRunResult:
    """Hold the measured result of one synthetic pytest run."""

    label: str  # The scenario name, for the measured summary.
    return_code: int  # The exit code of the subprocess.
    output: str  # The combined standard output and standard error.
    elapsed_seconds: float  # The wall clock cost of the run.
    trail_path: Path  # The phase trail that the run wrote.
    execution_seconds: float  # The child test and teardown cost, without interpreter startup.

    def has_summary(self) -> bool:
        """Report whether pytest printed its report.

        Returns:
            True when the output holds the short summary section or the final
            count line, and False when the process ended before the report.
        """
        if "short test summary info" in self.output:  # The usual short summary section.
            return True  # Pytest reached its reporting stage.
        return SUMMARY_PATTERN.search(self.output) is not None  # The final count line.

    def teardown_started(self) -> bool:
        """Report whether the synthetic session teardown began.

        Returns:
            True when the synthetic fixture wrote its start marker.
        """
        return (self.trail_path.parent / "teardown-start.marker").is_file()  # Read the durable marker.

    def teardown_finished(self) -> bool:
        """Report whether the synthetic session teardown ran to its end.

        Why:
            Pytest discards the captured teardown output of a run that ends
            well, so a marker file is the one durable record of that end.

        Returns:
            True when the synthetic fixture wrote its end marker.
        """
        return (self.trail_path.parent / "teardown-end.marker").is_file()  # Read the durable marker.

    def teardown_offset_seconds(self) -> float:
        """Measure when the session teardown began, counted from the execution start.

        Why:
            A bound counted from the execution start includes the earlier items,
            which run before the timer of the last item starts. Their cost grows
            under machine load. A bound counted from the teardown start measures
            the teardown alone.

        Returns:
            The seconds from the execution start to the start of the session teardown.
        """
        project = self.trail_path.parent  # The temporary project holds both markers.
        loop_start = float((project / "execution-start.marker").read_text(encoding="ascii"))  # Read the loop start.
        teardown_at = float((project / "teardown-start.marker").read_text(encoding="ascii"))  # Read teardown start.
        return teardown_at - loop_start  # Both values share one monotonic clock, so the difference is valid.

    def budget_offset_seconds(self) -> float:
        """Measure when the last item's teardown budget began, counted from the execution start.

        Why:
            The repair arms the teardown budget at the start of the last item's
            teardown. The guard writes its marker before the repair runs, so the
            marker is never later than the arm. The measured budget is therefore
            never shorter than the real budget.

        Returns:
            The seconds from the execution start to the start of the teardown budget.
        """
        project = self.trail_path.parent  # The temporary project holds both markers.
        loop_start = float((project / "execution-start.marker").read_text(encoding="ascii"))  # Read the loop start.
        budget_at = float((project / "budget-start.marker").read_text(encoding="ascii"))  # Read the budget start.
        return budget_at - loop_start  # Both values share one monotonic clock, so the difference is valid.

    def trail_records(self) -> list[dict[str, object]]:
        """Read the phase trail that this run wrote.

        Returns:
            One dictionary for each JSON line.

        Raises:
            AssertionError: The run wrote no trail file.
        """
        assert self.trail_path.is_file(), f"The run {self.label} wrote no trail at {self.trail_path}."
        lines = self.trail_path.read_text(encoding="ascii").splitlines()  # Read every written record.
        return [json.loads(line) for line in lines if line.strip()]  # Parse one record for each line.


@dataclass
class PytestRunRecorder:
    """Collect the measured cost of every run, so the guard reports what it measured."""

    results: list[PytestRunResult] = field(default_factory=list)  # One entry for each run.

    def add(self, result: PytestRunResult) -> PytestRunResult:
        """Record one run.

        Args:
            result: The measured result of one synthetic pytest run.

        Returns:
            The same result, so a caller can chain the call.
        """
        self.results.append(result)  # Keep the run for the measured summary.
        return result  # Hand the result back to the fixture.

    def summary_lines(self) -> list[str]:
        """Build the measured summary.

        Returns:
            One header line with the run count and the total seconds, and one
            line for each run.
        """
        total = sum(result.elapsed_seconds for result in self.results)  # Add the cost of every run.
        header = f"e2e_timeout_budget guard: measured {len(self.results)} pytest runs in {total:.2f} seconds"
        details = [
            f"  run {result.label}: exit {result.return_code}, {result.elapsed_seconds:.2f} seconds, "
            f"execution: {result.execution_seconds:.2f} seconds, "
            f"summary printed: {result.has_summary()}"
            for result in self.results  # Report the measured cost of each scenario.
        ]
        return [header, *details]  # Give the header first, then each run.


def load_required_hook_names() -> tuple[str, ...]:
    """Confirm that the real E2E conftest defines the two repair hooks.

    Returns:
        The hook names that this guard found.

    Raises:
        AssertionError: The conftest is absent or it defines no such hook.
    """
    assert E2E_CONFTEST_PATH.is_file(), f"The guard cannot read its input at {E2E_CONFTEST_PATH}."
    source = E2E_CONFTEST_PATH.read_text(encoding="utf-8")  # Read the file under test one time.
    found = tuple(name for name in REQUIRED_HOOK_NAMES if f"def {name}(" in source)  # Look for each hook.
    assert found == REQUIRED_HOOK_NAMES, f"{E2E_CONFTEST_PATH} defines {found}, not {REQUIRED_HOOK_NAMES}."
    return found  # Report the hook names that the guard checked.


def build_project(root: Path, with_repair: bool) -> Path:
    """Write one synthetic pytest project.

    Args:
        root: The directory that receives the project.
        with_repair: Load the teardown repair hook when True.

    Returns:
        The project directory.
    """
    root.mkdir(parents=True, exist_ok=True)  # Create the project directory one time.
    repair_call = (  # Call the shipped repair only in the repaired scenarios.
        "    _MODULE.pytest_runtest_teardown(item, nextitem)  # Run the shipped repair after the marker."
        if with_repair
        else "    pass  # The shared budget keeps the item timer, so no repair runs."
    )
    conftest = CONFTEST_TEMPLATE.format(  # Build the synthetic conftest for this scenario.
        conftest_path=str(E2E_CONFTEST_PATH),  # Load the real hooks from the file under test.
        repair_call=repair_call,  # Include the repair only in the repaired scenarios.
        test_budget=TEST_BUDGET_SECONDS,  # Stand in for the real per-item budget.
        teardown_sleep=TEARDOWN_SLEEP_SECONDS,  # Stand in for the real session teardown cost.
        report_stall=REPORT_STALL_SECONDS,  # Model the loaded host before the last report.
    )
    (root / "conftest.py").write_text(conftest, encoding="ascii")  # Write the synthetic conftest.
    module = TEST_MODULE_TEMPLATE.format(last_test_sleep=LAST_TEST_SLEEP_SECONDS)  # Build the tests.
    (root / "test_synthetic_suite.py").write_text(module, encoding="ascii")  # Write the synthetic tests.
    (root / "pytest.ini").write_text("[pytest]\n", encoding="ascii")  # Pin the rootdir of the project.
    return root  # Hand the project directory to the caller.


def run_project(root: Path, label: str, teardown_budget: float | None) -> PytestRunResult:
    """Run one synthetic project in a subprocess and measure it.

    Args:
        root: The project directory.
        label: The scenario name for the measured summary.
        teardown_budget: The teardown budget override, or None for no override.

    Returns:
        The measured result of the run.
    """
    trail_path = root / "phase-trail.jsonl"  # Keep the trail inside the temporary project.
    environment = {  # Build a small, explicit environment for the subprocess.
        **_base_environment(),  # Keep the interpreter and the path settings of this machine.
        "MISTHELPER_E2E_PHASE_TRAIL": str(trail_path),  # Point the trail at the temporary file.
    }
    if teardown_budget is not None:  # Only the repaired scenarios set a teardown budget.
        environment["MISTHELPER_E2E_TEARDOWN_BUDGET_SECONDS"] = str(teardown_budget)  # Apply the override.
    command = [  # Run the current interpreter with a fixed argument list.
        sys.executable,
        "-m",
        "pytest",
        "-p",
        "no:randomly",  # Keep the item order stable, so the last item is the slow test.
        "-p",
        "no:cacheprovider",  # Write no cache directory into the temporary project.
        "--timeout-method=thread",  # Pin the method that the #3517 evidence used.
        str(root),
    ]
    logger.info("Running the synthetic scenario %s", label)  # Log before the subprocess.
    started = time.monotonic()  # Measure the wall clock cost of the run.
    completed = subprocess.run(  # nosec B603 - Fixed argument list, no shell, no external input.
        command,
        cwd=str(root),
        env=environment,
        capture_output=True,
        text=True,
        timeout=RUN_LIMIT_SECONDS,
        check=False,
    )
    finished = time.monotonic()  # Include process termination in both measured intervals.
    elapsed = finished - started  # Keep the complete wall clock cost in the measured summary.
    execution_start = root / "execution-start.marker"  # The loop hook records time before item timers and setup.
    assert execution_start.is_file(), f"The run {label} wrote no execution start at {execution_start}."
    child_started = float(execution_start.read_text(encoding="ascii"))  # Read the shared monotonic clock.
    assert started <= child_started <= finished, f"The run {label} wrote an invalid execution start."
    execution = finished - child_started  # Exclude imports, but retain all tests, teardown, and process exit.
    logger.debug("Scenario %s ended with code %d in %.2f seconds", label, completed.returncode, elapsed)
    output = completed.stdout + completed.stderr  # Keep both streams, because the dump uses stderr.
    return PytestRunResult(label, completed.returncode, output, elapsed, trail_path, execution)


def _base_environment() -> dict[str, str]:
    """Build the inherited environment without the two guard overrides.

    Returns:
        A copy of the current environment with the overrides removed, so one
        scenario cannot inherit the settings of another.
    """
    environment = dict(os.environ)  # Copy the environment of this process.
    environment.pop("MISTHELPER_E2E_TEARDOWN_BUDGET_SECONDS", None)  # Drop a stale budget override.
    environment.pop("MISTHELPER_E2E_PHASE_TRAIL", None)  # Drop a stale trail override.
    return environment  # Hand the clean environment to the caller.


@pytest.fixture(scope="session")
def run_recorder(request: pytest.FixtureRequest):
    """Collect every measured run and print the measured summary at the end.

    Args:
        request: The pytest request, which gives access to the terminal reporter.

    Yields:
        The recorder that each scenario fixture fills.
    """
    recorder = PytestRunRecorder()  # Start one recorder for the whole guard session.
    yield recorder  # Hand the recorder to each scenario fixture.
    reporter = request.config.pluginmanager.get_plugin("terminalreporter")  # Write past the capture.
    for line in recorder.summary_lines():  # Report the run count and the seconds of each run.
        if reporter is None:  # A run without the terminal plugin still must print the summary.
            print(line, flush=True)  # Fall back to the captured stream.
        else:  # The usual path writes the line straight to the terminal.
            reporter.write_line(line)  # Report what this guard measured.


@pytest.fixture(scope="session")
def shared_budget_run(tmp_path_factory: pytest.TempPathFactory, run_recorder: PytestRunRecorder):
    """Run the red case, which keeps the shared budget of today.

    Args:
        tmp_path_factory: The session temporary directory factory.
        run_recorder: The recorder of the measured runs.

    Returns:
        The measured result of the red case.
    """
    root = build_project(tmp_path_factory.mktemp("shared_budget"), with_repair=False)  # No repair hook.
    return run_recorder.add(run_project(root, "shared_budget", None))  # Measure and record the run.


@pytest.fixture(scope="session")
def separate_budget_run(tmp_path_factory: pytest.TempPathFactory, run_recorder: PytestRunRecorder):
    """Run the repaired case with a budget that the teardown cannot exceed.

    Args:
        tmp_path_factory: The session temporary directory factory.
        run_recorder: The recorder of the measured runs.

    Returns:
        The measured result of the repaired case.
    """
    root = build_project(tmp_path_factory.mktemp("separate_budget"), with_repair=True)  # Load the repair.
    return run_recorder.add(run_project(root, "separate_budget", GENEROUS_TEARDOWN_BUDGET_SECONDS))


@pytest.fixture(scope="session")
def tight_budget_run(tmp_path_factory: pytest.TempPathFactory, run_recorder: PytestRunRecorder):
    """Run the repaired case with a budget that the teardown must exceed.

    Args:
        tmp_path_factory: The session temporary directory factory.
        run_recorder: The recorder of the measured runs.

    Returns:
        The measured result of the overrun case.
    """
    root = build_project(tmp_path_factory.mktemp("tight_budget"), with_repair=True)  # Load the repair.
    return run_recorder.add(run_project(root, "tight_budget", TIGHT_TEARDOWN_BUDGET_SECONDS))


def test_guard_reports_what_it_measured(shared_budget_run: PytestRunResult, run_recorder: PytestRunRecorder) -> None:
    """The guard reads its input and reports the runs and the seconds that it measured."""
    names = load_required_hook_names()  # Fail at once when the guard cannot read the file under test.
    lines = run_recorder.summary_lines()  # Build the measured summary of the runs so far.
    print(f"e2e_timeout_budget guard: checked {len(names)} hook names in {E2E_CONFTEST_PATH}", flush=True)
    print("\n".join(lines), flush=True)  # Report the measured run count and the measured seconds.
    assert names == REQUIRED_HOOK_NAMES, f"The guard checked {names}, not {REQUIRED_HOOK_NAMES}."
    assert len(run_recorder.results) >= 1, "The guard measured no pytest run, so it proved nothing."
    assert "measured" in lines[0] and "seconds" in lines[0], f"The summary line is wrong: {lines[0]!r}."
    assert shared_budget_run.elapsed_seconds > 0.0, "The guard measured no seconds for the red case."
    assert 0.0 < shared_budget_run.execution_seconds <= shared_budget_run.elapsed_seconds, "Invalid execution duration."


def test_shared_budget_loses_the_report(shared_budget_run: PytestRunResult) -> None:
    """The shared budget of today ends the process before pytest writes its report."""
    print(f"shared_budget: exit {shared_budget_run.return_code} in {shared_budget_run.elapsed_seconds:.2f}s")
    assert shared_budget_run.return_code == 1, f"The red case exited {shared_budget_run.return_code}, not 1."
    assert not shared_budget_run.has_summary(), "The red case printed a summary, so it did not reproduce #3517."
    assert shared_budget_run.teardown_started(), "The red case never reached the session teardown."
    assert not shared_budget_run.teardown_finished(), "The red case completed the session teardown."
    cutoff = shared_budget_run.teardown_offset_seconds() + TEARDOWN_SLEEP_SECONDS  # Full teardown end, in seconds.
    assert shared_budget_run.execution_seconds < cutoff, "The red case outlived the teardown."  # Stop before it ends.


def test_separate_budget_keeps_the_report(separate_budget_run: PytestRunResult) -> None:
    """The separate teardown budget lets the session teardown finish and the report print."""
    print(f"separate_budget: exit {separate_budget_run.return_code} in {separate_budget_run.elapsed_seconds:.2f}s")
    assert separate_budget_run.return_code == 1, "The repaired case must still report the deliberate failure."
    assert separate_budget_run.has_summary(), "The repaired case printed no summary, so the repair failed."
    assert "test_two_fails" in separate_budget_run.output, "The report does not name the failed test."
    assert separate_budget_run.teardown_finished(), "The session teardown did not run to its end."
    assert separate_budget_run.execution_seconds > TEARDOWN_SLEEP_SECONDS, "The teardown did not run in full."


def test_teardown_budget_still_ends_an_overrun(tight_budget_run: PytestRunResult) -> None:
    """A teardown that exceeds its own budget still ends after that budget, not at the item timer."""
    print(f"tight_budget: exit {tight_budget_run.return_code} in {tight_budget_run.elapsed_seconds:.2f}s")
    assert tight_budget_run.return_code == 1, f"The overrun exited {tight_budget_run.return_code}, not 1."
    assert tight_budget_run.teardown_started(), "The overrun never reached the session teardown."
    assert not tight_budget_run.teardown_finished(), "The overrun completed the session teardown."
    # Count from the budget start, which the marker records before the repair arms its timer.
    budget_seconds = tight_budget_run.execution_seconds - tight_budget_run.budget_offset_seconds()
    assert (
        budget_seconds >= TIGHT_TEARDOWN_BUDGET_SECONDS * 0.9
    ), f"The overrun ended {budget_seconds:.2f} seconds after its budget began, before its own budget."
    assert budget_seconds < TEARDOWN_SLEEP_SECONDS, "The overrun ran the full teardown, so no bound fired."


def assert_stop_point_matches_control(run: PytestRunResult, control: PytestRunResult) -> None:
    """Compare the stop points after teardown starts, not the total process times."""
    run_stop = run.execution_seconds - run.teardown_offset_seconds()
    control_stop = control.execution_seconds - control.teardown_offset_seconds()
    difference = run_stop - control_stop
    assert abs(difference) < TEST_BUDGET_SECONDS / 2, f"The stop point moved by {difference:.2f} seconds."


def test_stop_point_check_rejects_startup_counted_in_execution(tmp_path: Path) -> None:
    """The stop-point comparison rejects an execution clock that includes startup."""
    (tmp_path / "execution-start.marker").write_text("100.0", encoding="ascii")
    (tmp_path / "teardown-start.marker").write_text("103.5", encoding="ascii")
    trail = tmp_path / "phase-trail.jsonl"
    control = PytestRunResult("control", 1, "", 9.0, trail, 5.0)
    clean = PytestRunResult("clean", 1, "", 9.1, trail, 5.1)
    counted = PytestRunResult("counted", 1, "", 13.0, trail, 5.0 + TEST_BUDGET_SECONDS)
    assert_stop_point_matches_control(clean, control)
    with pytest.raises(AssertionError, match="stop point moved"):
        assert_stop_point_matches_control(counted, control)


def test_phase_trail_survives_the_stop(shared_budget_run: PytestRunResult) -> None:
    """The durable phase records of the red case survive the process stop."""
    records = shared_budget_run.trail_records()  # Read the trail that the stopped run wrote.
    print(f"shared_budget trail: {len(records)} durable phase records")
    assert len(records) >= 1, "The stopped run wrote no durable phase record."
    failed = [record for record in records if record["phase"] == "call" and record["outcome"] == "failed"]
    assert len(failed) == 1, f"The trail holds {len(failed)} failed call records, not 1."
    assert "test_two_fails" in str(failed[0]["node_id"]), f"The failed record names {failed[0]['node_id']!r}."
    assert set(records[0]) == {"node_id", "phase", "outcome", "duration_seconds", "timestamp_utc"}
    assert str(failed[0]["timestamp_utc"]).endswith("+00:00"), "The timestamp is not UTC ISO 8601."


def test_startup_does_not_consume_execution_budget(
    tmp_path: Path, run_recorder: PytestRunRecorder, shared_budget_run: PytestRunResult
) -> None:
    """A slow session start must not consume the bound for test execution."""
    root = build_project(tmp_path, with_repair=False)  # Keep the original shared-budget failure.
    conftest = root / "conftest.py"  # Delay a phase before pytest arms any item timer.
    source = conftest.read_text(encoding="ascii")  # Retain the real hooks and the synthetic fixtures.
    source += f"\ndef pytest_sessionstart(session):\n    time.sleep({TEST_BUDGET_SECONDS})\n"
    conftest.write_text(source, encoding="ascii")  # Add startup cost without changing protected work.
    result = run_recorder.add(run_project(root, "slow_startup", None))  # Record both measured intervals.
    assert result.return_code == 1, "The delayed startup must still reproduce the shared-budget failure."
    assert not result.has_summary(), "The shared budget must stop the process before its report."
    assert result.teardown_started(), "The delayed startup prevented the session teardown."
    assert not result.teardown_finished(), "The shared budget did not stop the session teardown."
    assert result.elapsed_seconds > TEARDOWN_SLEEP_SECONDS, "The control did not exceed the old wall-clock bound."
    assert (
        result.elapsed_seconds - result.execution_seconds >= TEST_BUDGET_SECONDS
    ), "The execution interval included the delayed startup."
    assert_stop_point_matches_control(result, shared_budget_run)


def test_setup_still_consumes_execution_budget(tmp_path: Path, run_recorder: PytestRunRecorder) -> None:
    """Slow fixture setup must remain inside both the item timer and the measured interval."""
    root = build_project(tmp_path, with_repair=False)  # Keep the per-item timeout active during setup.
    conftest = root / "conftest.py"  # Delay setup before the session fixture executes its first statement.
    source = conftest.read_text(encoding="ascii")  # Retain all other synthetic phases.
    source = source.replace(  # Make setup exceed the item budget before the fixture can yield.
        "def slow_session_teardown(request):\n",
        f"def slow_session_teardown(request):\n    time.sleep({TEARDOWN_SLEEP_SECONDS})\n",
    )
    conftest.write_text(source, encoding="ascii")  # Keep the delay in this control project only.
    result = run_recorder.add(run_project(root, "slow_setup", None))  # A misplaced marker makes this run fail.
    assert result.return_code == 1, "The item timer did not stop the slow fixture setup."
    assert not result.has_summary(), "The setup timeout did not stop the process before its report."
    assert not result.teardown_started(), "The setup control reached teardown before its timeout."
    assert not result.teardown_finished(), "The setup control completed the session teardown."
    assert TEST_BUDGET_SECONDS <= result.execution_seconds < TEARDOWN_SLEEP_SECONDS, "Setup escaped the measured bound."
