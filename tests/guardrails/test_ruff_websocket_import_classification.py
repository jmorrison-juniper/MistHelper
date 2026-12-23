"""Guard the ruff import classification of websocket-client (issue #5610).

Commit 025ef82ee moved the old ``websocket`` package out of the ``src`` folder. An
old checkout can keep that folder with ignored ``__pycache__`` folders. Ruff then reads the
third-party ``websocket`` module as first-party and reports I001 in each module
that imports it. The ``known-third-party`` setting in ``pyproject.toml`` keeps
the classification the same in each checkout.
"""

from __future__ import annotations  # Keep annotations lazy for Python 3.13.

import logging  # Record each ruff run so a failed CI log shows the measured counts.
import shutil  # Copy the committed modules into a private tree.
import subprocess  # nosec B404 - the guard starts ruff with a fixed argument list.
import sys  # Run ruff with the interpreter that runs the tests.
from pathlib import Path  # Build paths without platform-specific separators.

LOGGER = logging.getLogger(__name__)  # Use the module logger so pytest captures the records.
PIN_LINE = 'known-third-party = ["websocket"]'  # The setting that issue #5610 adds to pyproject.toml.
WEBSOCKET_IMPORTERS = (  # The seven modules that issue #5610 reported, in the issue order.
    "src/mist/realtime/websocket_streams/live/transport/endpoint.py",
    "src/mist/realtime/websocket_streams/live/transport/runtime/reader/frame_reader.py",
    "src/mist/realtime/websocket_streams/live/transport/runtime/reader/socket_runtime.py",
    "src/mist/realtime/websocket_streams/live/transport/shell_client.py",
    "src/mist/realtime/websocket_streams/live/transport/stream_client.py",
    "src/mist/resources/device/arp_command_manager.py",
    "src/operations/execution/ssh/cli_shell_manager.py",
)


class StaleWebSocketTree:
    """Build a private tree that holds a stale websocket folder in the src folder and run ruff on it."""

    def __init__(self, repository_root: Path, tree_root: Path) -> None:
        """Store the source repository and the private tree root."""
        self.repository_root = repository_root  # Read the real settings and modules from the checkout.
        self.tree_root = tree_root  # Write the copies here so the checkout stays unchanged.

    def build(self, settings_text: str) -> int:
        """Write the settings, the seven modules, and the stale directory, then return the module count."""
        (self.tree_root / "pyproject.toml").write_text(settings_text, encoding="utf-8")  # Use the settings under test.
        for relative_path in WEBSOCKET_IMPORTERS:  # Copy each module that imports websocket-client.
            source = self.repository_root / relative_path  # Name the committed module.
            assert source.is_file(), f"The guard cannot read {relative_path}."  # Fail when an input is absent.
            target = self.tree_root / relative_path  # Keep the relative path so ruff reads the same package.
            target.parent.mkdir(parents=True, exist_ok=True)  # Create the package folders in the private tree.
            shutil.copyfile(source, target)  # Copy the committed import block without a change.
        (self.tree_root / "src" / "websocket" / "__pycache__").mkdir(parents=True)  # Recreate the stale folder.
        return len(WEBSOCKET_IMPORTERS)  # Report the examined module count.

    def findings(self) -> list[str]:
        """Run the ruff import-order rule on the copies and return each I001 finding line."""
        options = ["check", "--no-cache", "--select", "I001", "--output-format", "concise"]  # Skip stale cache data.
        command = [sys.executable, "-m", "ruff", *options, *WEBSOCKET_IMPORTERS]  # Use the locked ruff version.
        LOGGER.info("Running ruff I001 on %s copied modules.", len(WEBSOCKET_IMPORTERS))  # Trace before the run.
        result = subprocess.run(  # nosec B603 - the command holds fixed arguments and repository paths only.
            command, cwd=self.tree_root, capture_output=True, text=True, check=False
        )
        assert result.returncode in (0, 1), f"ruff did not run: {result.stderr}"  # Code 2 means a ruff error.
        lines = [line for line in result.stdout.splitlines() if "unsorted-imports" in line]  # Keep I001 lines.
        LOGGER.debug("ruff returned code %s with %s I001 findings.", result.returncode, len(lines))  # Trace result.
        return lines


class TestWebSocketImportClassification:
    """Prove that a stale websocket folder in the src folder cannot change the import order."""

    @staticmethod
    def settings_text() -> str:
        """Return the repository ruff settings and require the websocket pin."""
        repository_root = Path(__file__).resolve().parents[2]  # Find the repository from tests/guardrails.
        text = (repository_root / "pyproject.toml").read_text(encoding="utf-8")  # Read the live settings.
        assert PIN_LINE in text, f"pyproject.toml does not hold {PIN_LINE}."  # Fail when the pin is removed.
        return text

    def test_pinned_settings_accept_the_committed_order(self, tmp_path: Path) -> None:
        """Require zero I001 findings in a stale tree with the repository settings."""
        tree = StaleWebSocketTree(Path(__file__).resolve().parents[2], tmp_path)  # Build the stale tree privately.
        examined = tree.build(self.settings_text())  # Copy the seven committed modules.
        findings = tree.findings()  # Run ruff with the pinned classification.
        assert examined == 7 and findings == [], f"Examined {examined} modules: {findings}"

    def test_unpinned_settings_reproduce_issue_5610(self, tmp_path: Path) -> None:
        """Prove the stale tree reproduces the seven I001 findings without the pin."""
        unpinned = self.settings_text().replace(PIN_LINE, "")  # Remove only the issue #5610 setting.
        tree = StaleWebSocketTree(Path(__file__).resolve().parents[2], tmp_path)  # Build the stale tree privately.
        examined = tree.build(unpinned)  # Copy the seven committed modules.
        findings = tree.findings()  # Run ruff with the stale first-party classification.
        assert examined == 7 and len(findings) == 7, f"Examined {examined} modules: {findings}"
