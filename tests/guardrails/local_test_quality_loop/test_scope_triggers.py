"""Prove every explicit and automatic trigger selects the full scope, offline and in isolated processes."""

from __future__ import annotations  # Keep test annotations safe during collection.

import logging  # Record controlled history and content changes.
from pathlib import Path  # Keep every fixture inside pytest temporary directories.

import pytest  # Name each required group and assert exact behavioral observations.

from .fixtures import AnalyzerFixture  # Use genuine isolated processes rather than substitute analyzer output.
from .guard import CiGateContract  # Pair semantic drift with direct guard failures.


class TestTriggerPaths:  # Require unchanged witness inclusion for every effective trigger.
    """Cover every live explicit trigger and both automatic input triggers."""

    @staticmethod
    def explicit_cases() -> tuple[str, ...]:  # Derive parametrized controls from actual current CI.
        path = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "ci.yml"  # Stay in this worktree.
        logging.info("Reading live CI for explicit trigger case collection")  # Announce read-only authority.
        text = path.read_text(encoding="utf-8")  # Do not import another guard's cached constants.
        logging.debug("Read %s live CI characters for trigger case collection", len(text))  # Measure the read.
        return tuple(sorted(CiGateContract.from_text(text).explicit_paths))  # Cover every decoded live explicit value.

    class Mutation:  # Keep trigger histories and comparator acceptance independently controlled.
        """Build trigger histories with explicit comparator and rename controls."""

        @staticmethod
        def accepted(fixture: AnalyzerFixture, accepted: bool) -> str:  # Establish identities before comparison.
            if not accepted:  # Ordinary trigger cases accept no finding.
                return "[]\n"  # Keep an explicit independent comparator.
            repository = fixture.repository  # Write only this fixture's local accepted identity.
            text = repository.Files.Sources.baseline("tests/test_witness.py")  # Define the known identity directly.
            repository.files.write(".github/test-quality-baseline.json", text)  # Keep production findings unchanged.
            revision = repository.commit("accepted trigger comparator")  # Commit acceptance before the trigger base.
            repository.git("update-ref", "refs/remotes/origin/intended", revision)  # Keep the baseline out of the diff.
            return text  # Preserve the same comparator for controlled restored-input observations.

        @staticmethod
        def incoming(  # Make a real recognized rename name the exact live trigger.
            fixture: AnalyzerFixture, path: str, text: str, form: str
        ) -> None:
            """Make additions and recognized incoming renames name the exact trigger."""
            repository = fixture.repository  # Keep all rename and reference settings local.
            if form == "addition":  # Remove the required path from the comparison base.
                repository.files.remove(path)  # The candidate restores a genuine added trigger.
            else:  # Preserve exact bytes for a recognized incoming rename.
                repository.git("config", "--local", "diff.renameEmpty", "true")  # Detect empty settings locally.
                repository.files.rename(path, path + ".previous")  # Place the source under another committed name.
            base = repository.commit("before incoming trigger")  # Record the actual comparison base.
            repository.git("update-ref", "refs/remotes/origin/intended", base)  # Use the intended local reference.
            if form == "addition":  # Restore valid required content as an actual addition.
                repository.files.write(path, text)  # Keep settings and comparator syntax valid.
            else:  # Rename back into the exact live trigger path.
                repository.files.rename(path + ".previous", path)  # Let real rename detection name the destination.

        @classmethod
        def apply(cls, fixture: AnalyzerFixture, path: str, form: str) -> None:  # Put the trigger in the endpoint diff.
            repository = fixture.repository  # Restrict history operations to the fixture.
            logging.info("Reading trigger input %s for %s", path, form)  # Announce the source read.
            text = (repository.root / path).read_text(encoding="utf-8")  # Preserve usable required input content.
            logging.debug("Read %s trigger source characters", len(text))  # Measure the completed read.
            if form in {"addition", "rename_in"}:  # Both forms name a genuine candidate destination.
                cls.incoming(fixture, path, text, form)  # Preserve real incoming rename semantics.
            elif form == "modification":  # A whitespace-only change still names this path.
                repository.files.write(path, text + "\n")  # Keep required syntax valid.
            elif form == "deletion":  # The old endpoint must name the deleted trigger.
                repository.files.remove(path)  # Missing settings default, while missing baselines fail.
            else:  # Expose both paths for the controlled outgoing rename-removal case.
                assert form == "rename"  # Do not silently accept an unsupported history form.
                repository.git("config", "--local", "diff.renames", "false")  # Make old-path visibility explicit.
                repository.files.rename(path, path + ".moved")  # Keep the filesystem rename genuine.
            repository.commit("trigger " + form)  # Use the unchanged analyzer's committed endpoint comparison.

        @staticmethod
        def full(accepted: bool) -> AnalyzerFixture.Expectation.Record:  # Define independent full-scan expectations.
            new = 0 if accepted else 1  # Comparator acceptance changes new findings, not scope.
            return AnalyzerFixture.Expectation.scan(  # Require both named paths and the unchanged weak identity.
                new,
                frozenset({"tests/test_changed.py", "tests/test_witness.py"}),
                frozenset({"tests/test_witness.py"}),
                (2, 1, 2, 2, new),
            )

    @pytest.mark.parametrize(
        "path", explicit_cases(), ids=lambda path: f"T05-{path}" if path.endswith("ci.yml") else f"T06-{path}"
    )
    @pytest.mark.parametrize(
        ("form", "accepted"),
        (
            ("addition", False),
            ("modification", False),
            ("deletion", False),
            ("rename", False),
            ("rename_in", False),
            ("modification", True),
        ),
    )
    def test_explicit_trigger(  # Prove full scope and real omission pairs for every live control.
        self, tmp_path: Path, path: str, form: str, accepted: bool
    ) -> None:  # Cover all applicable explicit forms.
        fixture = AnalyzerFixture(tmp_path)  # Read live trigger controls again for the actual invocation.
        self.Mutation.accepted(fixture, accepted)  # Commit accepted identities before the comparison base.
        self.Mutation.apply(fixture, path, form)  # Put the exact trigger in the committed endpoint difference.
        observed = fixture.observe(f"T05-T06-{path}-{form}")  # Execute the unchanged installed scope resolver.
        expected = self.Mutation.full(accepted)  # Keep analyzed paths independent of comparator acceptance.
        fixture.check(observed, expected)  # Require the real two-path report and weak finding.
        assert (  # Require actual trigger reason.
            path + " changed, so the run scans every test root" in observed.process.stderr
        )  # Require actual trigger reason.
        remaining = tuple(  # Omit only this explicit control.
            value for value in fixture.explicit_paths if value != path
        )  # Omit only this explicit control.
        fixture.check(  # Prove actual exclusion when the live trigger is omitted.
            fixture.observe("T16-omitted-explicit-" + path, triggers=remaining), fixture.Expectation.empty()
        )
        incorrect = (*remaining, "wrong-trigger.txt")  # Replace only the actual trigger value under the same history.
        fixture.check(  # Prove actual exclusion when the live trigger is wrong.
            fixture.observe("T16-incorrect-explicit-" + path, triggers=incorrect), fixture.Expectation.empty()
        )

    @pytest.mark.parametrize(
        ("form", "accepted"),
        (
            ("addition", False),
            ("modification", False),
            ("deletion", False),
            ("rename", False),
            ("rename_in", False),
            ("modification", True),
        ),
        ids=("T07-add", "T07-modify", "T07-delete", "T07-rename-out", "T07-rename-in", "T07-accepted"),
    )
    def test_settings_trigger(  # Prove automatic scope and installed missing-settings defaults.
        self, tmp_path: Path, form: str, accepted: bool
    ) -> None:  # Cover default behavior after deletion or rename.
        fixture = AnalyzerFixture(tmp_path)  # Keep a valid local baseline throughout this group.
        path = ".github/test-quality-config.toml"  # Name the independently required automatic settings trigger.
        self.Mutation.accepted(fixture, accepted)  # Keep accepted comparator changes before the intended base.
        self.Mutation.apply(fixture, path, form)  # Put this automatic trigger in the committed endpoint difference.
        observed = fixture.observe("T07-settings-" + form)  # Run unchanged automatic trigger behavior.
        expected = self.Mutation.full(accepted)  # No explicit config trigger is needed.
        fixture.check(observed, expected)  # Require both tests and the unchanged weak identity.
        assert (  # Require installed reason.
            path + " changed, so the run scans every test root" in observed.process.stderr
        )  # Require installed reason.
        if form in {"deletion", "rename"}:  # Missing settings intentionally retain installed defaults.
            assert "missing; using built-in defaults" in observed.process.stderr  # Do not claim a config error.

    @pytest.mark.parametrize(
        ("form", "accepted"),
        (
            ("addition", False),
            ("modification", False),
            ("deletion", False),
            ("rename", False),
            ("rename_in", False),
            ("modification", True),
        ),
        ids=("T08-add", "T08-modify", "T08-delete", "T08-rename-out", "T08-rename-in", "T08-accepted"),
    )
    def test_baseline_trigger(self, tmp_path: Path, form: str, accepted: bool) -> None:  # Preserve real error evidence.
        fixture = AnalyzerFixture(tmp_path)  # Start with valid local inputs and an unchanged weak witness.
        path = ".github/test-quality-baseline.json"  # Name the independently required automatic comparator trigger.
        baseline = self.Mutation.accepted(  # Preserve the intended local comparator before comparison.
            fixture, accepted
        )  # Preserve the intended local comparator before comparison.
        self.Mutation.apply(fixture, path, form)  # Use genuine committed baseline path changes.
        observed = fixture.observe("T08-baseline-" + form)  # Keep the installed selection and baseline ordering.
        paths = frozenset({"tests/test_changed.py", "tests/test_witness.py"})  # Name both full-scope paths explicitly.
        if form in {"deletion", "rename"}:  # The baseline error occurs after real discovery and detection.
            expected_error = fixture.Expectation.error(  # Keep unavailable gate fields honest.
                (None, None, 2, 2, None), paths
            )  # Keep unavailable gate fields honest.
            fixture.check(observed, expected_error)  # Require completed detector traces and missing reports.
            assert "baseline error" in observed.process.stderr  # Require the actual input failure.
            fixture.repository.files.write(path, baseline)  # Restore only this fixture's current required comparator.
            observed = fixture.observe(  # Keep the same committed deletion history.
                "T08-dirty-restored-baseline-" + form
            )  # Keep the same committed deletion history.
        expected = self.Mutation.full(accepted)  # Keep findings and scope independent of new-finding acceptance.
        fixture.check(observed, expected)  # Controlled dirty evidence does not claim a clean pre-push candidate.
        assert (  # Require installed trigger.
            path + " changed, so the run scans every test root" in observed.process.stderr
        )  # Require installed trigger.
