"""Unit tests for the data folder sharing block of the startup script, issue 5473.

Why:
    A custom SSH account used to receive the whole data folder. The services run as
    the service account, so the metrics gateway could not create its log file and it
    stopped with "Permission denied". The startup script now shares the folder through
    one group, and it sets a group-write mask for each SSH session.

Scope:
    The block between the BEGIN and END markers in `container/scripts/start.sh`. Each
    test runs that block in bash, with recording stubs for the commands that need root.
    No test needs root, starts a container, or reaches the network.
"""

from __future__ import annotations  # Postponed annotations keep every hint a plain string.

import os  # The tests copy the environment and read the platform name.
import stat  # The tests compare the permission bits of the data folder.
import subprocess  # The tests run bash on the extracted block.
from pathlib import Path  # Every path in this module is a Path.

import pytest  # The test framework of the project.

from tests.unit.prod_readiness.operations.exporting.container.build_support import (  # Shared shell test support.
    bash_support,  # The module that finds a bash that reads Windows paths.
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[7]  # Resolve the repository root from this test depth.
START_SCRIPT = REPOSITORY_ROOT / "container" / "scripts" / "start.sh"  # The startup script that holds the block.
BLOCK_BEGIN = "# BEGIN data folder sharing (issue #5473)"  # The marker that opens the block under test.
BLOCK_END = "# END data folder sharing"  # The marker that closes the block under test.
FIXTURE_ACCOUNT = "fixture-operator"  # A neutral stand-in for a configured SSH account. No test prints it.
SHARED_GROUP = "misthelper-shared"  # The group name that the block creates.
RUN_TIMEOUT_SECONDS = 30  # A hard limit, so a hung bash fails the test and not the suite.
ABSENT_SESSION_DIRECTORY = "/absent-misthelper-sessions"  # A path that no test creates, so the session step stays idle.

pytestmark = pytest.mark.skipif(  # Apply the skip to every test in this module.
    bash_support.BASH_SKIP_REASON is not None,  # Skip when no bash can open the Windows paths.
    reason=bash_support.BASH_SKIP_REASON or "",  # Name the reason in the skip message.
)

# Recording stubs. Each command that needs root writes its call to a log, and a test can
# make one fail. The log function prints each line, as the real startup logger does.
STUB_FUNCTIONS = r"""
log_container_event() { printf '%s\n' "$1"; }
record_call() {
    printf '%s\n' "$*" >> "$STUB_CALL_LOG"
    if [ "${STUB_FAIL_COMMAND:-}" = "$1" ]; then
        if [ -n "${STUB_ERROR_TEXT:-}" ]; then printf '%s\n' "$STUB_ERROR_TEXT" >&2; fi
        return 1
    fi
    return 0
}
getent() { record_call getent "$@"; [ "${STUB_GROUP_EXISTS:-0}" = 1 ]; }
groupadd() { record_call groupadd "$@"; }
usermod() { record_call usermod "$@"; }
chown() { record_call chown "$@"; }
chgrp() { record_call chgrp "$@"; }
chmod() { printf '%s\n' "chmod $*" >> "$STUB_CALL_LOG"; command chmod "$@"; }
"""


def _block_text() -> str:
    """Return the sharing block with both markers, so a missing marker fails the test."""
    text = START_SCRIPT.read_text(encoding="utf-8")  # Read the startup script as the image ships it.
    begin = text.index(BLOCK_BEGIN)  # Raise ValueError when the opening marker is missing.
    end = text.index(BLOCK_END) + len(BLOCK_END)  # Include the closing marker in the block.
    return text[begin:end]  # Return the block without the rest of the script.


def _run_block(
    tmp_path: Path, body: str, overrides: dict[str, str]
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run the block and the body in bash, and return the process and the recorded root commands."""
    driver = tmp_path / "driver.sh"  # Keep the generated script inside the test folder.
    preamble = 'set -e\nset -o pipefail\nUSERNAME="$FIXTURE_ACCOUNT"\n'  # Mirror the startup flags and the account.
    script = "#!/bin/bash\n" + preamble + STUB_FUNCTIONS + _block_text() + "\n" + body + "\n"
    driver.write_text(script, encoding="utf-8", newline="\n")  # Write the driver with Unix line endings.
    call_log = tmp_path / "calls.log"  # Record each stubbed root command here.
    call_log.write_text("", encoding="utf-8", newline="\n")  # Start with an empty record.
    environment = {  # Build the child environment from the test process and the case values.
        **os.environ,
        **bash_support.windows_system_variables(),
        "FIXTURE_ACCOUNT": FIXTURE_ACCOUNT,
        "STUB_CALL_LOG": call_log.as_posix(),
        **overrides,
    }
    completed = subprocess.run(  # Run bash on the driver, and keep the status for each assertion.
        [bash_support.BASH_PATH, driver.as_posix()],
        capture_output=True,
        text=True,
        env=environment,
        timeout=RUN_TIMEOUT_SECONDS,
        check=False,
    )
    calls = call_log.read_text(encoding="utf-8").splitlines()  # Return each recorded root command.
    return completed, calls


def _make_data_root(tmp_path: Path) -> Path:
    """Create a data folder with top-level files, a name with a space, and a file in a subfolder."""
    data_root = tmp_path / "data"  # The folder that stands in for the data folder of the container.
    (data_root / "per-host-logs").mkdir(parents=True)  # The per-host log folder that a run creates.
    (data_root / "script.log").write_text("log\n", encoding="utf-8", newline="\n")  # A top-level file.
    (data_root / "ssh.log").write_text("ssh\n", encoding="utf-8", newline="\n")  # A second top-level file.
    (data_root / "with space.log").write_text("space\n", encoding="utf-8", newline="\n")  # A name with a space.
    nested = data_root / "per-host-logs" / "nested.log"  # A file below a subfolder, which the walk must skip.
    nested.write_text("nested\n", encoding="utf-8", newline="\n")  # Create the nested file.
    return data_root  # Return the folder for the case.


def _share_call(data_root: Path, session_directory: str = ABSENT_SESSION_DIRECTORY) -> str:
    """Return the bash call that runs the sharing for one data folder and one session folder."""
    return f'share_data_folder "{data_root.as_posix()}" "{session_directory}"'  # Quote both paths.


def _entry_snapshot(data_root: Path) -> dict[str, tuple[int, bytes]]:
    """Return the mode and the content of each entry below the data root, keyed by path."""
    snapshot: dict[str, tuple[int, bytes]] = {}  # Hold one record for each entry below the root.
    for entry in data_root.rglob("*"):  # Visit each entry below the root, at every depth.
        content = entry.read_bytes() if entry.is_file() else b""  # Read a file, and keep a folder empty.
        snapshot[entry.as_posix()] = (stat.S_IMODE(entry.stat().st_mode), content)  # Record the mode and the content.
    return snapshot  # Return the record for the comparison.


class TestDataFolderSharing:
    """Run the real block, and check each root command, each message, and each outcome."""

    def test_the_default_account_repairs_only_the_data_root_owner(self, tmp_path: Path) -> None:
        """A data root that another UID owns needs one owner repair, and no group or child change."""
        data_root = _make_data_root(tmp_path)  # Build the folder that holds entries below the root.
        completed, calls = _run_block(tmp_path, _share_call(data_root), {"FIXTURE_ACCOUNT": "misthelper"})
        assert completed.returncode == 0, completed.stderr  # The repair must never stop the startup.
        assert calls == [
            f"chown misthelper {data_root.as_posix()}",
            f"chmod u+rwx {data_root.as_posix()}",
        ], f"the default account must repair only the data root: {calls}"  # Exactly two root commands, in order.
        assert "Only the data folder owner and owner bits change." in completed.stdout  # The operator sees the scope.

    @pytest.mark.skipif(os.name == "nt", reason="Windows does not keep POSIX permission bits")
    def test_the_default_repair_gives_the_owner_write_and_keeps_every_entry(self, tmp_path: Path) -> None:
        """A data root that denies its owner write gets the owner bits only, and the metrics log then opens."""
        data_root = _make_data_root(tmp_path)  # Build the folder with entries below the root.
        data_root.chmod(0o555)  # Deny the owner write, which blocks the service account from creating a log.
        mode_before = stat.S_IMODE(data_root.stat().st_mode)  # Keep the mode of the data root before the repair.
        before = _entry_snapshot(data_root)  # Keep the mode and the content of each entry below the root.
        completed, _ = _run_block(tmp_path, _share_call(data_root), {"FIXTURE_ACCOUNT": "misthelper"})
        assert completed.returncode == 0, completed.stderr  # The repair must complete.
        mode_after = stat.S_IMODE(data_root.stat().st_mode)  # Read the mode of the data root after the repair.
        expected_mode = mode_before | 0o700  # Only the owner bits may change, so compute the one allowed result.
        assert mode_after == expected_mode, f"unexpected mode: {oct(mode_after)}"  # Fail on any other bit change.
        assert _entry_snapshot(data_root) == before  # No entry below the root changes its mode or its content.
        log_path = data_root / "metrics_gateway.log"  # The file that the gateway opens by redirection.
        with log_path.open("a", encoding="utf-8") as log:  # Open the log in append mode, as the redirection does.
            log.write("gateway-start\n")  # Append one line, as the gateway does at start.
        assert log_path.read_text(encoding="utf-8") == "gateway-start\n"  # The appended line reaches the file.

    def test_an_invalid_account_name_is_refused_without_echoing_it(self, tmp_path: Path) -> None:
        """An unsafe name must stop before any command, and the refusal must not repeat the name."""
        data_root = _make_data_root(tmp_path)  # Build a valid folder, so only the name is at fault.
        invalid_name = "Bad Name"  # A name with a space and capitals breaks the account rule.
        completed, calls = _run_block(tmp_path, _share_call(data_root), {"FIXTURE_ACCOUNT": invalid_name})
        assert calls == [], f"an invalid name must record no root command: {calls}"  # Refusal happens first.
        assert "not valid" in completed.stdout  # The operator sees the refusal.
        assert invalid_name not in completed.stdout + completed.stderr  # The refusal never repeats the value.

    def test_a_missing_data_folder_is_refused_before_any_change(self, tmp_path: Path) -> None:
        """Every later step needs the folder, so a missing folder stops the sharing at once."""
        missing = tmp_path / "absent-data"  # A path that no test created.
        completed, calls = _run_block(tmp_path, _share_call(missing), {})
        assert completed.returncode == 0, completed.stderr  # The startup continues without the sharing.
        assert calls == [], f"a missing folder must record no root command: {calls}"  # Nothing may change.
        assert "data folder is missing" in completed.stdout  # The operator sees the missing folder.

    def test_each_step_runs_once_and_only_top_level_files_change_group(self, tmp_path: Path) -> None:
        """Both accounts join the group, the folder changes owner, and the walk stays one level deep."""
        data_root = _make_data_root(tmp_path)  # Build the folder with files at two depths.
        sessions = tmp_path / "sessions"  # The session folder that each SSH connection uses.
        sessions.mkdir()  # Create the folder, so the session owner step has a target.
        completed, calls = _run_block(
            tmp_path,
            _share_call(data_root, sessions.as_posix()),
            {"STUB_GROUP_EXISTS": "0"},
        )
        assert completed.returncode == 0, completed.stderr  # Every step passes in this case.
        assert f"groupadd --gid 1500 {SHARED_GROUP}" in calls  # The group gets its fixed number.
        assert f"usermod -aG {SHARED_GROUP} {FIXTURE_ACCOUNT}" in calls  # The configured account joins the group.
        assert f"usermod -aG {SHARED_GROUP} misthelper" in calls  # The service account joins the group.
        assert (
            f"chown misthelper:{SHARED_GROUP} {data_root.as_posix()}" in calls
        )  # The service account keeps the owner.
        chgrp_calls = [
            call for call in calls if call.startswith(f"chgrp {SHARED_GROUP} ")
        ]  # One call covers the files.
        assert len(chgrp_calls) == 1, f"expected one group call for the top-level files: {calls}"
        for name in ("script.log", "ssh.log", "with space.log"):  # Each top-level file must appear in that call.
            assert f"{data_root.as_posix()}/{name}" in chgrp_calls[0], name
        nested_path = f"{data_root.as_posix()}/per-host-logs/nested.log"  # The file below the subfolder.
        assert nested_path not in chgrp_calls[0], "the top-level sharing walked into a subfolder"
        assert f"chown {FIXTURE_ACCOUNT} {data_root.as_posix()}/per-host-logs" in calls  # The per-host folder moves.
        assert f"chown {FIXTURE_ACCOUNT} {sessions.as_posix()}" in calls  # The session folder moves.
        assert "The data folder sharing finished." in completed.stdout  # The final line reports success.

    @pytest.mark.skipif(os.name == "nt", reason="Windows does not keep POSIX permission bits")
    def test_the_folder_gets_the_set_group_bit_and_files_get_group_write(self, tmp_path: Path) -> None:
        """The folder keeps mode 2775, and each top-level file gains group write and no other write."""
        data_root = _make_data_root(tmp_path)  # Build the folder whose modes the block changes.
        completed, _ = _run_block(tmp_path, _share_call(data_root), {})
        assert completed.returncode == 0, completed.stderr  # The steps must pass before the modes count.
        assert stat.S_IMODE(data_root.stat().st_mode) == 0o2775  # Group write and the set-group bit, nothing wider.
        log_mode = stat.S_IMODE((data_root / "ssh.log").stat().st_mode)  # Read the mode of one top-level file.
        assert log_mode & 0o020, f"the group write bit is missing: {oct(log_mode)}"  # The group may write the file.
        assert not log_mode & 0o002, f"other accounts gained write access: {oct(log_mode)}"  # No other write bit.

    @pytest.mark.skipif(os.name == "nt", reason="Windows does not keep POSIX permission bits")
    def test_an_earlier_failed_start_is_repaired_without_losing_content(self, tmp_path: Path) -> None:
        """A folder that an earlier failed start left with mode 755 gets shared access, and its files keep content."""
        data_root = _make_data_root(tmp_path)  # Build the folder with the content that must survive.
        data_root.chmod(0o755)  # Restore the mode that the earlier failed start left behind.
        before = (data_root / "script.log").read_text(encoding="utf-8")  # Remember the content before the repair.
        completed, calls = _run_block(tmp_path, _share_call(data_root), {})
        assert completed.returncode == 0, completed.stderr  # The repair must complete.
        assert f"chown misthelper:{SHARED_GROUP} {data_root.as_posix()}" in calls  # The service account takes it back.
        assert stat.S_IMODE(data_root.stat().st_mode) == 0o2775  # The repair restores the shared mode.
        assert (data_root / "script.log").read_text(encoding="utf-8") == before  # No existing content may change.

    def test_an_existing_group_is_reused_and_not_created_again(self, tmp_path: Path) -> None:
        """A restarted service finds the group in the same container, so no create call may run."""
        data_root = _make_data_root(tmp_path)  # Build the folder for the sharing.
        completed, calls = _run_block(tmp_path, _share_call(data_root), {"STUB_GROUP_EXISTS": "1"})
        assert completed.returncode == 0, completed.stderr  # The sharing still completes.
        assert not any(call.startswith("groupadd ") for call in calls), f"the group was created twice: {calls}"
        assert "The shared group already exists." in completed.stdout  # The operator sees the reuse.

    def test_a_failed_step_is_counted_and_never_names_the_account(self, tmp_path: Path) -> None:
        """A tool message that names the account must show a placeholder, and later steps must still run."""
        data_root = _make_data_root(tmp_path)  # Build the folder for the failing sharing.
        completed, calls = _run_block(
            tmp_path,
            _share_call(data_root),
            {
                "STUB_FAIL_COMMAND": "usermod",
                "STUB_ERROR_TEXT": f"usermod: user '{FIXTURE_ACCOUNT}' does not exist",
            },
        )
        output = completed.stdout + completed.stderr  # Read every line that the block printed.
        assert completed.returncode == 0, completed.stderr  # A failed step must not stop the startup.
        assert FIXTURE_ACCOUNT not in output, "the configured account name reached the log"  # Keep the name out.
        assert "<configured-account>" in completed.stdout  # The tool message keeps its shape with a placeholder.
        assert "2 data folder step(s) failed" in completed.stdout  # Both joins failed, and the count says so.
        assert any(call.startswith(f"chown misthelper:{SHARED_GROUP} ") for call in calls), calls  # Later steps ran.


class TestSessionUmask:
    """The forced session command must set the group-write mask exactly once."""

    def test_the_forced_command_gets_the_mask_once_and_keeps_its_other_lines(self, tmp_path: Path) -> None:
        """A restarted container applies the mask again, and the wrapper must not nest."""
        config = tmp_path / "misthelper.conf"  # The drop-in file that stands in for the sshd configuration.
        config.write_text(
            "AllowUsers fixture-operator\nForceCommand /usr/local/bin/misthelper-session\n",
            encoding="utf-8",
            newline="\n",
        )  # Write the two lines that the image provides.
        call = f'apply_session_umask "{config.as_posix()}"'  # The call that the startup makes.
        completed, _ = _run_block(tmp_path, call + "\n" + call, {})  # Apply the mask twice, as a restart does.
        assert completed.returncode == 0, completed.stderr  # The mask step must never stop the startup.
        assert config.read_text(encoding="utf-8").splitlines() == [
            "AllowUsers fixture-operator",
            "ForceCommand umask 0002 && exec /usr/local/bin/misthelper-session",
        ]  # One wrapper, and the other line stays as written.

    def test_a_missing_forced_command_is_reported_and_the_file_stays_unchanged(self, tmp_path: Path) -> None:
        """Without a forced command the startup must not guess one, and it must say so."""
        config = tmp_path / "misthelper.conf"  # A drop-in that lacks the forced command.
        config.write_text("AllowUsers fixture-operator\n", encoding="utf-8", newline="\n")  # Keep only one line.
        completed, _ = _run_block(tmp_path, f'apply_session_umask "{config.as_posix()}"', {})
        assert completed.returncode == 0, completed.stderr  # The startup continues.
        assert "forced session command is missing" in completed.stdout  # The operator sees the gap.
        assert config.read_text(encoding="utf-8") == "AllowUsers fixture-operator\n"  # The file must not change.
