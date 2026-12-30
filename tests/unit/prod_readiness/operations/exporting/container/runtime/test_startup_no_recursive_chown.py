"""Guard the container startup against a recursive walk of the data mount.

Issue #3138 measured a seven minute start on a 19.9 GB data directory. The whole delay
sat in one `chown -R` over `/app/data`. The startup script must name the paths that a
session writes instead of walking the mount.

Issue #5473 moved the data folder sharing into one marked function block of the startup
script. The block gives the data folder to a shared group. It gives each session folder
to the configured account without a walk, and it sets the group-write mask for the
services and for each SSH session.

These checks read the shipped startup script, so they need no container and no network.
"""

from __future__ import annotations  # Postponed annotations keep every hint a plain string.

import re  # The guards search the script text for a command shape.
from pathlib import Path  # The guards name the shipped script by path.

REPOSITORY_ROOT = Path(__file__).resolve().parents[7]  # Resolve the repository root from this test depth.
START_SCRIPT = REPOSITORY_ROOT / "container" / "scripts" / "start.sh"  # The startup script under guard.
# The block gives the configured account each of these session paths, and it never walks them.
SESSION_PATHS = ("per-host-logs",)  # The path that the block names. The startup passes the session folder.


def _script_text() -> str:
    """Return the startup script, so every check reads the same source."""
    return START_SCRIPT.read_text(encoding="utf-8")  # Read the file that the image ships.


class TestStartupNeverWalksTheDataMount:
    """A recursive ownership change over the mount costs minutes."""

    BLOCK_BEGIN = "# BEGIN data folder sharing (issue #5473)"  # The marker that opens the sharing block.
    BLOCK_END = "# END data folder sharing"  # The marker that closes the sharing block.
    # The functions that the block defines, so a guard that reads an empty block cannot pass.
    BLOCK_FUNCTIONS = (
        "share_step",
        "data_sharing_applies",
        "ensure_shared_group",
        "join_shared_group",
        "share_data_root",
        "share_top_level_files",
        "share_session_folders",
        "repair_service_data_root",
        "share_data_folder",
        "apply_session_umask",
    )

    @classmethod
    def _block_text(cls) -> str:
        """Return the sharing block with both markers, or fail when a marker is missing."""
        text = _script_text()  # Read the whole startup script once.
        begin = text.index(cls.BLOCK_BEGIN)  # Raise ValueError when the opening marker is missing.
        end = text.index(cls.BLOCK_END) + len(cls.BLOCK_END)  # Include the closing marker in the block.
        return text[begin:end]  # Return the block, so the block checks read only its own lines.

    def test_the_script_exists(self):
        """A missing script would make every check below pass for the wrong reason."""
        assert START_SCRIPT.is_file(), f"no startup script at {START_SCRIPT}"

    def test_the_sharing_block_is_present_and_defines_each_function(self):
        """The block holds the sharing logic, so a missing function must fail the guard."""
        block = self._block_text()  # Read the block between its markers.
        missing = [name for name in self.BLOCK_FUNCTIONS if f"{name}() {{" not in block]  # Find each absent function.
        assert missing == [], f"the sharing block no longer defines these functions: {missing}"

    def test_the_share_call_reaches_the_default_account_repair(self):
        """The default account reaches the owner repair from the share call, so a removed call fails here."""
        block = self._block_text()  # Read the block between its markers.
        assert 'repair_service_data_root "$data_root"' in block, "the share call no longer reaches the owner repair"

    def test_no_recursive_chown_over_the_data_root(self):
        """The script must not walk /app/data, whatever owner it sets."""
        offenders = re.findall(r"chown\s+-R\s+\S+\s+/app/data\s*(?:$|\s|2>)", _script_text(), re.M)
        assert offenders == [], f"startup runs a recursive ownership change over the whole data mount: {offenders}"

    def test_the_sharing_block_never_runs_a_recursive_command(self):
        """The block may change named folders only, so no recursive flag may appear in it."""
        offenders = re.findall(r"chown\s+-R|chgrp\s+-R|chmod\s+-R", self._block_text())
        assert offenders == [], f"the sharing block runs a recursive command: {offenders}"

    def test_the_sharing_block_names_each_session_path(self):
        """The block must name each session path, so the configured account keeps those folders."""
        block = self._block_text()  # Read the block that handles the session folders.
        missing = [path for path in SESSION_PATHS if path not in block]  # Find each path the block omits.
        assert missing == [], f"the sharing block no longer names these session paths: {missing}"

    def test_the_startup_no_longer_gives_the_data_root_to_the_ssh_account(self):
        """The services lose write access when the configured account owns the data root."""
        assert not re.search(
            r'chown\s+"\$USERNAME"\s+/app/data\b', _script_text()
        ), "startup still assigns the data root to the configured account"

    def test_the_startup_shares_the_data_root_after_the_account_exists(self):
        """The share call must follow the account step, so the configured account exists first."""
        text = _script_text()  # Read the startup script once.
        account_step = text.index('if ! id "$USERNAME"')  # Find the step that creates the configured account.
        share_call = text.index("share_data_folder /app/data /app/sessions")  # Find the call with both folders.
        assert account_step < share_call, "the data folder sharing runs before the configured account exists"

    def test_the_session_mask_is_applied_before_sshd_starts(self):
        """Each SSH session takes its mask from the forced command, which the startup must set first."""
        text = _script_text()  # Read the startup script once.
        mask_call = text.index("apply_session_umask /etc/ssh/sshd_config.d/misthelper.conf")  # Find the mask call.
        sshd_start = text.index("/usr/sbin/sshd -D &")  # Find the line that starts the SSH daemon.
        assert mask_call < sshd_start, "the SSH session mask is applied after the SSH daemon starts"

    def test_the_service_mask_is_applied_before_the_services_start(self):
        """The services must inherit the group-write mask, so their new files stay shareable."""
        text = _script_text()  # Read the startup script once.
        mask_count = len(re.findall(r"^umask 0002\b", text, re.M))  # Count each top-level service mask statement.
        assert mask_count == 1, f"expected exactly one service mask statement, found {mask_count}"
        mask_position = re.search(r"^umask 0002\b", text, re.M).start()  # Locate the single mask statement.
        first_service = text.index('su misthelper -c "cd /app && gunicorn wsgi:app')  # Find the first service launch.
        assert mask_position < first_service, "the service mask is set after the first service starts"

    def test_the_removed_helper_is_not_referenced(self):
        """A stale reference to the deleted helper would fail at startup."""
        text = _script_text()  # Read the startup script once.
        stale = [name for name in ("share-data-group", "SHARE_DATA_SCRIPT", "DATA_GROUP=") if name in text]
        assert stale == [], f"the startup script still names the removed helper: {stale}"

    def test_the_guard_reports_the_scope_it_read(self):
        """A guard that reads a short block must not pass, so it reports the size it read."""
        block = self._block_text()  # Read the block between its markers.
        functions_found = len(re.findall(r"^[a-z_]+\(\) \{", block, re.M))  # Count each function header.
        assert functions_found == len(
            self.BLOCK_FUNCTIONS
        ), f"expected {len(self.BLOCK_FUNCTIONS)} functions, found {functions_found}"
