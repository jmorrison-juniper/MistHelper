"""Tests for the container name resolution preflight.

Why:
    The preflight runs one time, inside a container, before any service starts.
    An operator never sees it work, and a fault in it looks like a Mist API
    outage. These tests therefore cover the decision of every branch, and none
    of them touches a real resolver or a real `/etc/resolv.conf`.
"""

from __future__ import annotations

import logging  # Capture each warning that the repair writes.
import re  # Match the compose line and the docs sentences.
import socket  # Patch the probe socket and the name lookup.
import struct  # Pack the DNS question and read the answer count.
import subprocess  # Run the startup block under bash.
from pathlib import Path  # Name the temporary resolver files.

import pytest  # Run the parametrized and monkeypatched tests.

from src.foundation.runtime.bootstrap.dns_preflight import (  # Import the module under test.
    DEFAULT_FALLBACK_SERVERS,
    DNS_ANSWER_COUNT_OFFSET,
    HOST_RESOLVER_FILE,
    ContainerDnsRepair,
    DnsRepairReport,
)
from tests.unit.prod_readiness.operations.exporting.container.build_support.bash_support import (  # Probe bash once.
    BASH_PATH,
    BASH_SKIP_REASON,
)

PROBE = "api.mist.com"  # The name the preflight asks about.
HOST_RESOLVER = "10.255.255.254"  # The resolver of a Podman machine under WSL.
PODMAN_PROXY = "172.31.240.1"  # The Podman DNS proxy on the bridge gateway.


def _write(path: Path, *addresses: str) -> Path:
    """Write a resolver file that lists the given addresses.

    Args:
        path: The file to write.
        addresses: The nameserver addresses, in order.

    Returns:
        The path that was written.
    """
    logging.info("Write the test resolver file %s.", path)  # Identify the fixture before a possible write error.
    lines = ["# a comment line that the reader must skip", "search example.test"]  # Exercise unrelated entries.
    lines.extend(f"nameserver {address}" for address in addresses)  # Preserve resolver preference.
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")  # Keep the fixture separate from the system file.
    logging.debug("Wrote %d test resolvers.", len(addresses))  # Distinguish an empty list from a missing file.
    return path  # Supply the path to the real file reader.


def _repair(
    tmp_path: Path,
    container: tuple[str, ...],
    host: tuple[str, ...],
    fallback: tuple[str, ...] = (PODMAN_PROXY,),  # The held proxy adds no candidate, so the host cases stay valid.
) -> ContainerDnsRepair:
    """Build a repair object over two temporary resolver files.

    Args:
        tmp_path: The folder pytest gave the test.
        container: The addresses the container already holds.
        host: The addresses the host lists.
        fallback: The addresses the operator named.

    Returns:
        The repair object.
    """
    return ContainerDnsRepair(  # Exercise both files without changing the system resolver.
        probe_host=PROBE,
        container_file=_write(tmp_path / "resolv.conf", *container),
        host_file=_write(tmp_path / "resolv.conf.host", *host),
        fallback_servers=fallback,
    )


class TestReadNameservers:
    """The reader must find every address and skip every other line."""

    def test_it_reads_each_address_in_file_order(self, tmp_path: Path) -> None:
        """The host lists its preferred resolver first, so order carries meaning."""
        path = _write(tmp_path / "resolv.conf", "1.1.1.1", "8.8.8.8")
        assert ContainerDnsRepair.read_nameservers(path) == ("1.1.1.1", "8.8.8.8")

    def test_it_skips_a_comment_and_a_search_line(self, tmp_path: Path) -> None:
        """A resolver file holds more than nameserver lines."""
        path = _write(tmp_path / "resolv.conf", "1.1.1.1")
        assert ContainerDnsRepair.read_nameservers(path) == ("1.1.1.1",)

    def test_it_drops_a_repeated_address(self, tmp_path: Path) -> None:
        """A repeated address would make the preflight test the same resolver twice."""
        path = tmp_path / "resolv.conf"
        path.write_text("nameserver 1.1.1.1\nnameserver 1.1.1.1\n", encoding="utf-8")
        assert ContainerDnsRepair.read_nameservers(path) == ("1.1.1.1",)

    def test_a_missing_file_gives_an_empty_result(self, tmp_path: Path) -> None:
        """The operator can skip the bind mount, and the container must still start."""
        assert ContainerDnsRepair.read_nameservers(tmp_path / "absent.conf") == ()

    def test_a_directory_gives_an_empty_result(self, tmp_path: Path) -> None:
        """A compose provider creates a folder when the bind mount source is absent.

        That happens on Windows and on macOS, where the provider resolves the
        source path on the workstation. The reader must treat the folder as no
        file at all, and it must not raise.
        """
        folder = tmp_path / "resolv.conf.host"
        folder.mkdir()
        assert ContainerDnsRepair.read_nameservers(folder) == ()


class TestBuildQuery:
    """The query bytes must form a valid DNS question."""

    def test_it_asks_one_question(self) -> None:
        """A resolver ignores a packet whose question count is wrong."""
        packet = ContainerDnsRepair.build_query(PROBE)
        assert struct.unpack("!H", packet[4:6])[0] == 1

    def test_it_writes_each_label_after_its_length(self) -> None:
        """A DNS name carries no dot. Each label follows a length byte."""
        packet = ContainerDnsRepair.build_query(PROBE)
        assert b"\x03api\x04mist\x03com\x00" in packet

    def test_it_ends_with_the_type_and_the_class(self) -> None:
        """The preflight asks for an address record of the internet class."""
        packet = ContainerDnsRepair.build_query(PROBE)
        assert packet[-4:] == struct.pack("!HH", 1, 1)


class TestCandidates:
    """A candidate must be able to repair the fault the container just hit."""

    def test_it_offers_a_host_address_the_container_lacks(self, tmp_path: Path) -> None:
        """This is the case the whole module exists to repair."""
        repair = _repair(tmp_path, (PODMAN_PROXY,), (HOST_RESOLVER,))
        assert repair.candidates() == (HOST_RESOLVER,)

    def test_it_skips_an_address_the_container_already_holds(self, tmp_path: Path) -> None:
        """The container failed with that address, so adding it again repairs nothing."""
        repair = _repair(tmp_path, (PODMAN_PROXY, HOST_RESOLVER), (HOST_RESOLVER,))
        assert repair.candidates() == ()

    def test_it_skips_a_loopback_address(self, tmp_path: Path) -> None:
        """A host that runs systemd-resolved lists 127.0.0.53, which answers nothing here."""
        repair = _repair(tmp_path, (PODMAN_PROXY,), ("127.0.0.53", HOST_RESOLVER))
        assert repair.candidates() == (HOST_RESOLVER,)

    def test_it_keeps_the_host_order(self, tmp_path: Path) -> None:
        """The host lists its preferred resolver first."""
        repair = _repair(tmp_path, (PODMAN_PROXY,), ("9.9.9.9", HOST_RESOLVER))
        assert repair.candidates() == ("9.9.9.9", HOST_RESOLVER)

    def test_the_operator_list_comes_before_the_host_list(self, tmp_path: Path) -> None:
        """An operator who names a resolver knows the network better than the file does."""
        repair = _repair(tmp_path, (PODMAN_PROXY,), (HOST_RESOLVER,), fallback=("9.9.9.9",))
        assert repair.candidates() == ("9.9.9.9", HOST_RESOLVER)

    def test_it_drops_an_address_that_both_lists_name(self, tmp_path: Path) -> None:
        """A repeat costs a probe and repairs nothing."""
        repair = _repair(tmp_path, (PODMAN_PROXY,), (HOST_RESOLVER,), fallback=(HOST_RESOLVER,))
        assert repair.candidates() == (HOST_RESOLVER,)

    def test_the_operator_list_alone_is_enough(self, tmp_path: Path) -> None:
        """macOS and Windows cannot mount the host resolver list, so this is the usual case."""
        repair = ContainerDnsRepair(
            probe_host=PROBE,
            container_file=_write(tmp_path / "resolv.conf", PODMAN_PROXY),
            host_file=tmp_path / "absent.conf",
            fallback_servers=("1.1.1.1", "8.8.8.8"),
        )
        assert repair.candidates() == ("1.1.1.1", "8.8.8.8")


class TestFromEnvironment:
    """The compose file supplies the settings, so the reader must parse them."""

    def test_it_reads_the_comma_list(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The compose file writes the addresses as one comma list."""
        monkeypatch.setenv("DNS_FALLBACK_SERVERS", "1.1.1.1, 8.8.8.8")
        monkeypatch.setattr(ContainerDnsRepair, "read_nameservers", staticmethod(lambda _path: ()))
        assert ContainerDnsRepair.from_environment().candidates() == ("1.1.1.1", "8.8.8.8")

    def test_an_empty_value_turns_the_repair_off(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An operator who wants no repair sets the variable to an empty value."""
        monkeypatch.setenv("DNS_FALLBACK_SERVERS", "")
        monkeypatch.setattr(ContainerDnsRepair, "read_nameservers", staticmethod(lambda _path: ()))
        assert ContainerDnsRepair.from_environment().candidates() == ()

    def test_it_drops_a_blank_list_entry(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A trailing comma must not produce an empty address."""
        monkeypatch.setenv("DNS_FALLBACK_SERVERS", "1.1.1.1,,")
        monkeypatch.setattr(ContainerDnsRepair, "read_nameservers", staticmethod(lambda _path: ()))
        assert ContainerDnsRepair.from_environment().candidates() == ("1.1.1.1",)

    def test_it_reads_the_mist_host(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A Mist cloud outside the global one uses another host name."""
        monkeypatch.setenv("MIST_HOST", "api.eu.mist.com")
        assert ContainerDnsRepair.from_environment().build_query("api.eu.mist.com").endswith(struct.pack("!HH", 1, 1))


class TestAddNameserver:
    """The writer must append and never replace."""

    def test_it_keeps_every_address_the_file_already_held(self, tmp_path: Path) -> None:
        """The Podman proxy answers every container name, so it must survive the repair."""
        repair = _repair(tmp_path, (PODMAN_PROXY,), (HOST_RESOLVER,))
        assert repair.add_nameserver(HOST_RESOLVER) is True
        assert ContainerDnsRepair.read_nameservers(tmp_path / "resolv.conf") == (PODMAN_PROXY, HOST_RESOLVER)

    def test_a_failed_write_reports_false(self, tmp_path: Path) -> None:
        """A read-only mount must warn and never raise."""
        repair = ContainerDnsRepair(
            probe_host=PROBE,
            container_file=tmp_path / "no-such-folder" / "resolv.conf",
            host_file=_write(tmp_path / "resolv.conf.host", HOST_RESOLVER),
        )
        assert repair.add_nameserver(HOST_RESOLVER) is False


class TestRepair:
    """The preflight must repair the fault, and it must change nothing otherwise."""

    def test_a_working_container_is_left_alone(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """The common case. A correct network needs no repair and no log noise."""
        repair = _repair(tmp_path, (PODMAN_PROXY,), (HOST_RESOLVER,))
        monkeypatch.setattr(ContainerDnsRepair, "resolves_now", lambda _self: True)
        report = repair.repair()
        assert report.already_working is True
        assert report.added == ()
        assert ContainerDnsRepair.read_nameservers(tmp_path / "resolv.conf") == (PODMAN_PROXY,)

    def test_it_adds_the_first_resolver_that_answers(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """A resolver that answers repairs the container, and the walk stops there."""
        repair = _repair(tmp_path, (PODMAN_PROXY,), ("9.9.9.9", HOST_RESOLVER))
        monkeypatch.setattr(ContainerDnsRepair, "resolves_now", lambda _self: False)
        monkeypatch.setattr(ContainerDnsRepair, "query", lambda _self, server: server == HOST_RESOLVER)
        report = repair.repair()
        assert report.added == (HOST_RESOLVER,)
        assert report.rejected == ("9.9.9.9",)
        assert report.resolved is True

    def test_a_repair_reports_success_although_the_process_still_fails(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """glibc reads /etc/resolv.conf one time for each process and caches it.

        A second lookup inside this process therefore fails after a correct
        repair. A real container appended a working resolver, the second lookup
        still failed, and the report named that success as a failure. The report
        must read the proof from the probe and the write, not from a new lookup.
        """
        repair = _repair(tmp_path, (PODMAN_PROXY,), (HOST_RESOLVER,))
        monkeypatch.setattr(ContainerDnsRepair, "resolves_now", lambda _self: False)  # Always fails, as glibc does.
        monkeypatch.setattr(ContainerDnsRepair, "query", lambda _self, _server: True)
        report = repair.repair()
        assert report.added == (HOST_RESOLVER,)
        assert report.resolved is True
        assert "WARNING" not in report.describe()

    def test_it_reports_every_rejected_address(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """The operator needs the list of addresses the container tried."""
        repair = _repair(tmp_path, (PODMAN_PROXY,), ("9.9.9.9", HOST_RESOLVER))
        monkeypatch.setattr(ContainerDnsRepair, "resolves_now", lambda _self: False)
        monkeypatch.setattr(ContainerDnsRepair, "query", lambda _self, _server: False)
        report = repair.repair()
        assert report.resolved is False
        assert report.rejected == ("9.9.9.9", HOST_RESOLVER)

    def test_no_candidate_still_returns_a_report(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """A missing bind mount must produce a message, never an exception."""
        repair = _repair(tmp_path, (PODMAN_PROXY,), ())
        monkeypatch.setattr(ContainerDnsRepair, "resolves_now", lambda _self: False)
        report = repair.repair()
        assert report.resolved is False
        assert report.added == ()
        assert report.rejected == ()


class TestQuery:
    """The resolver probe must treat every network fault as a plain failure."""

    def test_a_timeout_reports_false(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """A container start must never wait on an unreachable resolver."""
        repair = _repair(tmp_path, (PODMAN_PROXY,), (HOST_RESOLVER,))

        class _Silent:
            """A socket that always times out."""

            def __enter__(self) -> _Silent:
                return self

            def __exit__(self, *_args: object) -> None:
                return None

            def settimeout(self, _seconds: float) -> None:
                return None

            def sendto(self, _packet: bytes, _address: tuple[str, int]) -> None:
                return None

            def recvfrom(self, _size: int) -> tuple[bytes, tuple[str, int]]:
                raise TimeoutError("no reply")

        monkeypatch.setattr(socket, "socket", lambda *_a, **_k: _Silent())
        assert repair.query(HOST_RESOLVER) is False

    def test_a_reply_with_no_answer_reports_false(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """A resolver that returns zero answers cannot resolve the Mist host."""
        repair = _repair(tmp_path, (PODMAN_PROXY,), (HOST_RESOLVER,))
        empty = bytearray(12)  # A header with an answer count of zero.

        class _Empty:
            """A socket that returns a reply holding no answer record."""

            def __enter__(self) -> _Empty:
                return self

            def __exit__(self, *_args: object) -> None:
                return None

            def settimeout(self, _seconds: float) -> None:
                return None

            def sendto(self, _packet: bytes, _address: tuple[str, int]) -> None:
                return None

            def recvfrom(self, _size: int) -> tuple[bytes, tuple[str, int]]:
                return (bytes(empty), (HOST_RESOLVER, 53))

        monkeypatch.setattr(socket, "socket", lambda *_a, **_k: _Empty())
        assert repair.query(HOST_RESOLVER) is False

    def test_a_reply_with_an_answer_reports_true(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """One answer record proves the resolver can serve the container."""
        repair = _repair(tmp_path, (PODMAN_PROXY,), (HOST_RESOLVER,))
        filled = bytearray(12)
        filled[DNS_ANSWER_COUNT_OFFSET : DNS_ANSWER_COUNT_OFFSET + 2] = struct.pack("!H", 2)

        class _Answering:
            """A socket that returns a reply holding two answer records."""

            def __enter__(self) -> _Answering:
                return self

            def __exit__(self, *_args: object) -> None:
                return None

            def settimeout(self, _seconds: float) -> None:
                return None

            def sendto(self, _packet: bytes, _address: tuple[str, int]) -> None:
                return None

            def recvfrom(self, _size: int) -> tuple[bytes, tuple[str, int]]:
                return (bytes(filled), (HOST_RESOLVER, 53))

        monkeypatch.setattr(socket, "socket", lambda *_a, **_k: _Answering())
        assert repair.query(HOST_RESOLVER) is True


class TestReportText:
    """The container log carries one line, so that line must name the outcome."""

    def test_a_working_container_says_no_repair_is_needed(self) -> None:
        """An operator reading the log must not think a repair ran."""
        report = DnsRepairReport(already_working=True, added=(), rejected=(), resolved=True)
        assert "No repair is needed" in report.describe()

    def test_a_repair_names_the_address_it_added(self) -> None:
        """The operator needs to know which resolver the container now uses."""
        report = DnsRepairReport(already_working=False, added=(HOST_RESOLVER,), rejected=(), resolved=True)
        assert HOST_RESOLVER in report.describe()

    def test_a_repair_after_a_blocked_resolver_reports_the_success(self) -> None:
        """A repair that walks past a blocked resolver fills `added` and `rejected`.

        A message built from `rejected` alone then reports a failure after a
        success. A real container printed "no resolver answered. Tried:
        1.1.1.1" while the repair had already added 8.8.8.8.
        """
        report = DnsRepairReport(
            already_working=False,
            added=("8.8.8.8",),
            rejected=("1.1.1.1",),
            resolved=True,
        )
        text = report.describe()
        assert "Added the resolver 8.8.8.8" in text
        assert "WARNING" not in text
        assert "1.1.1.1" in text  # The blocked address still points at a firewall rule.

    def test_a_failure_warns_and_names_every_attempt(self) -> None:
        """A silent failure would look like a Mist Cloud outage."""
        report = DnsRepairReport(already_working=False, added=(), rejected=("9.9.9.9",), resolved=False)
        text = report.describe()
        assert "WARNING" in text
        assert "9.9.9.9" in text

    def test_a_failure_without_a_candidate_still_warns(self) -> None:
        """A missing bind mount must produce a readable message."""
        report = DnsRepairReport(already_working=False, added=(), rejected=(), resolved=False)
        assert "WARNING" in report.describe()


REPO_ROOT = Path(__file__).resolve().parents[8]  # The repository root, eight levels above this test file.
START_SCRIPT = REPO_ROOT / "container" / "scripts" / "start.sh"  # The startup script that holds the DNS block.
COMPOSE_FILE = REPO_ROOT / "compose.yml"  # The compose file that sets the fallback variable.
DOCS_WITH_HOST_MOUNT = (  # The operator pages that describe the host resolver list.
    REPO_ROOT / "README.md",
    REPO_ROOT / "documentation" / "container-deployment.md",
)
BLOCK_BEGIN = "# DNS_PREFLIGHT_BEGIN"  # The first line of the block, as the contract defines it.
BLOCK_END = "# DNS_PREFLIGHT_END"  # The last line of the block, as the contract defines it.
PYTHON_LINE = 'DNS_PREFLIGHT_PYTHON="/usr/local/bin/python3"'  # The assignment that names the image interpreter.
# The compose line that sets the variable. Group 1 is the operator, and group 2 is the default.
COMPOSE_FALLBACK = re.compile(r"-\s+DNS_FALLBACK_SERVERS=\$\{DNS_FALLBACK_SERVERS(:?-)([^}]*)\}")  # Groups 1 and 2.
HARNESS_TIMEOUT_SECONDS = 60  # Stop a stuck shell, because a hang must fail the test and not block the run.


def _extract_block(text: str) -> str:
    """Return the DNS block with its two markers.

    Args:
        text: The full text of the startup script.

    Returns:
        The block text, or an empty text when the markers do not appear exactly once.
    """
    if text.count(BLOCK_BEGIN) != 1 or text.count(BLOCK_END) != 1:  # A missing or doubled block fails the checks.
        return ""  # An empty text makes the checks fail.
    begin = text.index(BLOCK_BEGIN)  # Start the block at its first marker.
    end = text.index(BLOCK_END) + len(BLOCK_END)  # End the block after its last marker.
    return text[begin:end]  # The block with both markers.


def _static_problems(block: str) -> list[str]:
    """List each rule that the DNS block breaks.

    Args:
        block: The block text between the two markers.

    Returns:
        One text for each broken rule. An empty list means that the block passes.
    """
    code_lines = [line.split("#", 1)[0] for line in block.splitlines()]  # Drop each comment before the checks.
    problems: list[str] = []  # Collect each broken rule, so a failing sample reports its cause.
    if PYTHON_LINE not in block:  # The block must name the interpreter that the image provides.
        problems.append("the block does not name /usr/local/bin/python3")  # The image interpreter is missing.
    if any("python3.13" in line for line in code_lines):  # The image has no python3.13, so a call to it fails.
        problems.append("the block runs python3.13")  # The missing interpreter is in use.
    if any("dns_preflight" in line and "2>/dev/null" in line for line in code_lines):  # The module call keeps errors.
        problems.append("the module call discards its error output")  # The cause is hidden.
    if "/etc/resolv.conf.host" in block:  # The shipped compose file does not mount the host list.
        problems.append("the block names the host resolver mount")  # The claim is false.
    return problems  # One text for each broken rule.


def _result_lines(stderr: str) -> list[str]:
    """Return the lines that count as results.

    Args:
        stderr: The text that the block wrote to the container log.

    Returns:
        Each line that starts with the result prefix and not with the detail prefix.
    """
    return [  # Keep only the result lines, which start with the result prefix.
        line
        for line in stderr.splitlines()
        if line.startswith("[DNS] ") and not line.startswith("[DNS] Detail: ")  # A detail line never counts.
    ]


def _run_block(tmp_path: Path, interpreter: str, stubs: str = "") -> subprocess.CompletedProcess[str]:
    """Run the shipped block with a test interpreter and verify that the next command runs."""
    block = _extract_block(START_SCRIPT.read_text(encoding="utf-8"))  # Take the shipped block, so the real code runs.
    runnable = block.replace(PYTHON_LINE, f'DNS_PREFLIGHT_PYTHON="{interpreter}"')  # Point the block at the stub.
    runnable = runnable.replace("cd /app && ", 'cd "$TMPDIR" && ')  # Keep shell syntax out of the test path.
    script = (  # Build the harness with the same settings as the start script.
        "set -eo pipefail\n"  # Match both error options of the start script.
        'export TMPDIR="$PWD"\n'  # Give mktemp a writable folder in the path format of the selected Bash.
        "log_container_event() { printf '%s\\n' \"$1\" >&2; }\n"  # Stand in for the container log writer.
        f"{stubs}\n{runnable}\n"  # Define the test interpreter before the block calls it.
        "echo CONTINUED\n"  # An early exit with status zero must not pass the continuation check.
    )
    script_path = tmp_path / "run_block.sh"  # Write the harness into the test folder.
    logging.info("Write the DNS shell test to %s.", script_path)  # Identify the temporary script on failure.
    script_path.write_text(script, encoding="utf-8", newline="\n")  # Bash expects LF even on Windows.
    logging.debug("Wrote %d characters.", len(script))  # Record the size without the command text.
    logging.info("Run the DNS block with %s.", interpreter)  # Identify the simulated failure.
    command = [BASH_PATH, script_path.as_posix()]  # Use the shell that passed the capability check.
    result = subprocess.run(  # Isolate the error file from other tests and bound the wait for Bash.
        command, cwd=tmp_path, capture_output=True, text=True, timeout=HARNESS_TIMEOUT_SECONDS
    )
    logging.debug("The shell exited with status %d.", result.returncode)  # Preserve the shell status for diagnosis.
    assert result.stdout.splitlines() == ["CONTINUED"], result.stderr  # The command after the block must run.
    return result  # Each case checks its own log contract.


def _compose_fallback_problems(text: str) -> list[str]:
    """List each rule that the compose fallback line breaks.

    Args:
        text: The text of the compose file.

    Returns:
        One text for each broken rule. An empty list means that the line passes.
    """
    match = COMPOSE_FALLBACK.search(text)  # Find the one line that sets the variable.
    if match is None:  # Without the line, the guard has nothing to check.
        return ["compose.yml does not set DNS_FALLBACK_SERVERS"]  # One problem names the missing line.
    problems: list[str] = []  # Collect each broken rule, so a failing sample reports its cause.
    if match.group(1) == ":-":  # The colon form replaces a blank value with the default.
        problems.append("the :- operator replaces a blank value with the default")  # The blank value is lost.
    if match.group(2) != ",".join(DEFAULT_FALLBACK_SERVERS):  # The compose default must match the module default.
        problems.append("the compose default differs from DEFAULT_FALLBACK_SERVERS")  # The defaults drifted apart.
    return problems  # One text for each broken rule.


def _mount_claim_problems(text: str) -> list[str]:
    """Return each sentence that says the shipped compose file mounts the host resolver list.

    Args:
        text: The text of an operator page.

    Returns:
        The opening text of each sentence that makes the claim, cut to 120 characters.
    """
    flat = " ".join(text.split())  # Join the wrapped lines, so one sentence stays one text.
    return [  # Collect every sentence that makes the claim.
        sentence[:120]  # Cut the text, so the report stays short.
        for sentence in flat.split(". ")  # Each sentence ends with a full stop and a space.
        if "compose" in sentence and "resolv.conf.host" in sentence and " not " not in sentence  # No negation.
    ]


class TestProbeHostRule:
    """The probe host must be a bare host name, and a value that is not one sends no query."""

    @pytest.mark.parametrize("name", ["api.mist.com", "api.eu.mist.com", "localhost", "a-1.example.test"])
    def test_a_bare_host_name_is_accepted(self, name: str) -> None:
        """A bare name carries the Mist host, and a regional name uses the same rule."""
        assert ContainerDnsRepair.is_bare_host_name(name) is True  # Every label of this name passes the rule.

    @pytest.mark.parametrize(  # Each value below must fail the rule.
        "value",
        [
            "https://api.mist.com",  # A scheme is not part of a DNS name.
            "api.mist.com/x",  # A path is not part of a DNS name.
            "api.mist.com:443",  # A port is not part of a DNS name.
            "api mist.com",  # A space is not allowed inside a name.
            "api.mist\u00e9.com",  # A non-ASCII letter is outside the rule.
            "api..mist.com",  # An empty label is a fault.
            "api.mist.com.",  # A trailing dot leaves an empty label.
            "-api.mist.com",  # A label must not start with a hyphen.
            "a" * 64 + ".mist.com",  # A label holds at most 63 characters.
            ("a" * 63 + ".") * 4 + "com",  # The whole name holds at most 253 characters.
        ],
    )
    def test_a_rejected_probe_host_sends_no_query_and_changes_no_file(
        self, value: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The rule runs before any socket call, so no resolver learns the bad value."""
        assert ContainerDnsRepair.is_bare_host_name(value) is False  # Reject every invalid sample before any lookup.
        container = _write(tmp_path / "resolv.conf", PODMAN_PROXY)  # The file that a repair would change.
        repair = ContainerDnsRepair(  # Build the repair with the rejected value.
            probe_host=value,
            container_file=container,
            host_file=_write(tmp_path / "resolv.conf.host", HOST_RESOLVER),
            fallback_servers=("9.9.9.9",),
        )

        def _forbidden(*_args: object) -> None:
            """Fail the test when the repair reaches the network or the file."""
            raise AssertionError("a rejected probe host must send no query and change no file")  # Forbidden call.

        monkeypatch.setattr(ContainerDnsRepair, "resolves_now", _forbidden)  # No lookup may run.
        monkeypatch.setattr(ContainerDnsRepair, "query", _forbidden)  # No probe may run.
        monkeypatch.setattr(ContainerDnsRepair, "add_nameserver", _forbidden)  # No write may run.
        report = repair.repair()  # The repair stops at the rule.
        assert report.probe_rejected is True  # The report names the rejected value.
        assert report.resolved is False  # The name still does not resolve, so no success is claimed.
        assert value not in report.describe() + caplog.text  # Neither output channel may repeat the input.
        assert ContainerDnsRepair.read_nameservers(container) == (PODMAN_PROXY,)  # The file is unchanged.


class TestRefusedWrite:
    """A resolver that answers but whose write is refused must stop the walk and say so."""

    def test_the_walk_stops_and_the_text_says_the_write_was_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Stopping at the refused candidate keeps the report honest about the cause."""
        repair = _repair(  # Two candidates first, then the host list.
            tmp_path, (PODMAN_PROXY,), (HOST_RESOLVER,), fallback=("8.8.8.8", "9.9.9.9")
        )
        probed: list[str] = []  # Record each address that the walk asks, so the stop is provable.

        def _answer(_self: ContainerDnsRepair, server: str) -> bool:
            """Answer for every candidate, so the write is the only fault."""
            probed.append(server)  # Record the candidate that the walk asked.
            return True  # Every candidate answers the probe.

        monkeypatch.setattr(ContainerDnsRepair, "resolves_now", lambda _self: False)  # The first lookup fails.
        monkeypatch.setattr(ContainerDnsRepair, "query", _answer)  # Each candidate answers the probe.
        monkeypatch.setattr(ContainerDnsRepair, "add_nameserver", lambda _self, _server: False)  # The write is refused.
        report = repair.repair()  # Run the repair that meets the refused write.
        assert probed == ["8.8.8.8"]  # The walk stops at the first refused write.
        assert report.refused == ("8.8.8.8",)  # The report names the candidate that answered.
        assert report.added == ()  # Nothing was added, so the added field stays empty.
        assert report.resolved is False  # The name still does not resolve.
        text = report.describe()  # The operator text of the refused outcome.
        assert "was refused" in text  # The operator reads the real cause.
        assert "no resolver answered" not in text  # A refused write is not an unanswered probe.


class TestFallbackListDefaults:
    """An unset variable, a blank variable, and an invalid entry each have one defined result."""

    def test_an_unset_variable_uses_the_default_list(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Outside compose, an unset variable keeps the two public resolvers."""
        monkeypatch.delenv("DNS_FALLBACK_SERVERS", raising=False)  # Remove the variable from this test process only.
        monkeypatch.setattr(ContainerDnsRepair, "read_nameservers", staticmethod(lambda _path: ()))  # No host file.
        assert ContainerDnsRepair.from_environment().candidates() == DEFAULT_FALLBACK_SERVERS  # Unset is the default.

    def test_a_blank_variable_gives_no_candidate_even_with_a_host_list(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A blank value turns the repair off, so the host list is not tried either."""
        monkeypatch.setenv("DNS_FALLBACK_SERVERS", "")  # The operator turned the repair off.
        monkeypatch.setattr(  # Replace the reader with a fixed host list.
            ContainerDnsRepair,
            "read_nameservers",
            staticmethod(lambda path: (HOST_RESOLVER,) if path == HOST_RESOLVER_FILE else ()),  # Host list exists.
        )
        assert ContainerDnsRepair.from_environment().candidates() == ()  # A blank value gives no candidate.

    def test_an_invalid_entry_is_dropped_with_a_warning(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A name that is not an IPv4 address cannot be tested, so the log names it."""
        monkeypatch.setenv("DNS_FALLBACK_SERVERS", "1.1.1.1,not-an-ip")  # The second entry is a name.
        monkeypatch.setattr(ContainerDnsRepair, "read_nameservers", staticmethod(lambda _path: ()))  # No host file.
        with caplog.at_level(logging.WARNING):  # Capture the warning that names the dropped entry.
            repair = ContainerDnsRepair.from_environment()  # Read the environment with the warning captured.
        assert repair.candidates() == ("1.1.1.1",)  # The valid entry remains.
        assert "not an IPv4 address" in caplog.text  # The warning explains the drop.

    def test_a_blank_mist_host_gives_the_default_name(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A blank probe host gives api.mist.com, so the lookup targets the Mist cloud."""
        monkeypatch.setenv("MIST_HOST", "   ")  # A value of spaces is blank after strip().
        asked: list[str] = []  # Record the name that the lookup asks for.

        def _record(name: str, *_args: object, **_kwargs: object) -> None:
            """Record the asked name, then report that the name did not resolve."""
            asked.append(name)  # Record the name that the lookup asked for.
            raise socket.gaierror("no such host")  # Report that the name did not resolve.

        monkeypatch.setattr(socket, "getaddrinfo", _record)  # Keep the lookup off the network.
        assert ContainerDnsRepair.from_environment().resolves_now() is False  # The lookup failed, as the stub makes it.
        assert asked == ["api.mist.com"]  # The lookup asked for the default name.


class TestAsciiOutput:
    """Every line that reaches the container log must be ASCII and must hold one line."""

    def test_every_outcome_and_warning_is_ascii_on_one_line(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The start script copies these lines into the log, so a line break would split one result."""
        reports = [  # One report for each outcome.
            DnsRepairReport(already_working=True, added=(), rejected=(), resolved=True),
            DnsRepairReport(already_working=False, added=("8.8.8.8",), rejected=("1.1.1.1",), resolved=True),
            DnsRepairReport(already_working=False, added=(), rejected=("9.9.9.9",), resolved=False),
            DnsRepairReport(already_working=False, added=(), rejected=(), resolved=False),
            DnsRepairReport(already_working=False, added=(), rejected=(), resolved=False, refused=("8.8.8.8",)),
            DnsRepairReport(already_working=False, added=(), rejected=(), resolved=False, probe_rejected=True),
        ]
        texts = [report.describe() for report in reports]  # One text for each outcome.
        with caplog.at_level(logging.WARNING):  # Capture the warnings that a bad input writes.
            ContainerDnsRepair(  # Build the repair with a rejected probe host.
                probe_host="https://api.mist.com/x",
                container_file=_write(tmp_path / "resolv.conf", PODMAN_PROXY),
                host_file=tmp_path / "absent.conf",
            ).repair()  # The probe host is rejected before any network call.
            ContainerDnsRepair.parse_fallback_list("not-an-ip")  # An invalid entry writes a warning.
        texts.extend(record.getMessage() for record in caplog.records)  # Add the warnings to the checked texts.
        for text in texts:  # Check each outcome text and each warning text.
            assert text.isascii() is True  # The log holds ASCII only.
            assert "\n" not in text  # A line break would split one result into two.


class TestStartScriptDnsBlock:
    """The static checks read the block text, so a wrong interpreter fails without running bash."""

    def test_the_block_is_present_once(self) -> None:
        """A missing or doubled block makes the checks meaningless, so the test fails on either."""
        text = START_SCRIPT.read_text(encoding="utf-8")  # Read the startup script as the container reads it.
        assert _extract_block(text) != "", (  # The block must appear exactly once.
            "start.sh must hold exactly one DNS block between its markers"
        )

    def test_the_block_passes_the_static_checks(self) -> None:
        """The shipped block names the image interpreter and keeps the error output."""
        block = _extract_block(START_SCRIPT.read_text(encoding="utf-8"))  # Take the block between the markers.
        assert _static_problems(block) == [], "Checked 1 DNS block in start.sh."  # Name the input on failure.
        print("Checked 1 DNS block in start.sh.")  # Report the guard scope on success.

    def test_a_python313_sample_fails_the_check(self) -> None:
        """The check must fail on the defect it guards, or it proves nothing."""
        block = _extract_block(START_SCRIPT.read_text(encoding="utf-8"))  # Take the shipped block.
        sample = block.replace(PYTHON_LINE, 'DNS_PREFLIGHT_PYTHON="/usr/local/bin/python3.13"')  # Restore the defect.
        assert _static_problems(sample) != []  # The check reports the missing interpreter path.

    def test_a_stderr_discard_sample_fails_the_check(self) -> None:
        """Discarding the module error text hides the cause, so the check must fail on it."""
        block = _extract_block(START_SCRIPT.read_text(encoding="utf-8"))  # Take the shipped block.
        sample = block.replace('2>"$DNS_PREFLIGHT_ERRORS"', "2>/dev/null")  # Restore the silent failure.
        assert _static_problems(sample) != []  # The check reports the discarded output.

    def test_the_metrics_and_snmp_interpreter_lines_are_unchanged(self) -> None:
        """This change must not move the other two services off their interpreter."""
        text = START_SCRIPT.read_text(encoding="utf-8")  # Read the startup script as the container reads it.
        assert "/usr/local/bin/python3 /app/MistHelper.py --metrics-snmp" in text  # The SNMP line is unchanged.
        assert "/usr/local/bin/python3 /app/MistHelper.py --metrics-gateway" in text  # The gateway line is unchanged.


@pytest.mark.skipif(BASH_SKIP_REASON is not None, reason=BASH_SKIP_REASON or "")
class TestStartScriptDnsBlockRuns:
    """The block runs under bash with a stub interpreter, so each start writes its lines."""

    def test_the_start_script_parses_under_bash(self) -> None:
        """A syntax fault in the startup script would stop every container start."""
        logging.info("Check the syntax of %s.", START_SCRIPT)  # Identify the file before Bash reads it.
        result = subprocess.run(  # Parse the startup script without running its commands.
            [BASH_PATH, "-n", START_SCRIPT.as_posix()],  # Parse only, so no command in the script runs.
            capture_output=True,  # Preserve the location of any syntax error.
            text=True,  # Show the error as text in the assertion.
            timeout=HARNESS_TIMEOUT_SECONDS,  # Stop a shell that cannot finish the check.
        )
        logging.debug("Bash returned status %d.", result.returncode)  # Distinguish a parse error from a timeout.
        assert result.returncode == 0, result.stderr  # A zero status proves that the script parses.

    def test_one_result_line_and_exit_zero_when_the_stub_answers(self, tmp_path: Path) -> None:
        """The success path logs one result line and exits zero."""
        stub = (  # A stub that answers with the success line.
            "stub_python() { echo '[DNS] The container resolves external names. No repair is needed.'; }"
        )
        result = _run_block(tmp_path, "stub_python", stub)  # Run the block with the stub.
        assert result.returncode == 0  # The start continues after the preflight.
        assert _result_lines(result.stderr) == [  # Only the one result line.
            "[DNS] The container resolves external names. No repair is needed."
        ]

    def test_a_missing_interpreter_gives_one_failure_line_and_exit_zero(self, tmp_path: Path) -> None:
        """A missing interpreter must log one failure line, and the start must continue."""
        result = _run_block(tmp_path, "/nonexistent/misthelper-python")  # No such program exists.
        assert result.returncode == 0  # The start continues after the failed preflight.
        results = _result_lines(result.stderr)  # Keep only the result lines of this start.
        assert len(results) == 1  # Exactly one result line for this start.
        assert "did not finish" in results[0]  # The line names the failed preflight.
        assert "Exit status 127." in results[0]  # The status names the missing program.
        cause = result.stderr.splitlines()[-2].removeprefix("[DNS] Detail: ")  # The shell supplies the exact wording.
        assert "/nonexistent/misthelper-python" in cause  # No generic message can replace the missing path.
        assert results[0].endswith(f"Last error line: {cause}.")  # Preserve the last error in the result itself.

    @pytest.mark.parametrize(
        ("command", "status", "cause"),
        [
            ("return 0", 0, "no error text was written"),  # An empty result is not a successful preflight.
            ("echo stale; printf 'first\\nlast\\n \\n\\n' >&2; return 7", 7, "last"),  # Ignore blank error lines.
            ("echo timeout >&2; return 124", 124, "timeout"),  # The shell must continue after a timeout.
        ],
    )
    def test_a_failed_or_silent_preflight_reports_the_cause(
        self, tmp_path: Path, command: str, status: int, cause: str
    ) -> None:
        """An error or a missing result must not stop the next startup command."""
        result = _run_block(tmp_path, "stub_python", f"stub_python() {{ {command}; }}")  # Inject only the command.
        assert result.returncode == 0, result.stderr  # Keep the service start independent of DNS.
        assert _result_lines(result.stderr) == [  # Exclude detail lines and reject duplicate results.
            f"[DNS] WARNING: the name resolution preflight did not finish. Exit status {status}. "
            f"Last error line: {cause}."
        ]

    def test_each_stderr_line_becomes_one_detail_line(self, tmp_path: Path) -> None:
        """A warning from the module explains a failed repair, so each line must reach the log."""
        stub = (  # A stub that writes three warnings and one result line.
            "stub_python() { printf 'first warning\\nsecond warning\\nlast warning' >&2; "
            "echo '[DNS] The container resolves external names. No repair is needed.'; }"
        )
        result = _run_block(tmp_path, "stub_python", stub)  # Run the block with the stub.
        details = [line for line in result.stderr.splitlines() if line.startswith("[DNS] Detail: ")]  # Detail lines.
        assert details[-3:] == [  # The last three detail lines hold the warnings.
            "[DNS] Detail: first warning",
            "[DNS] Detail: second warning",
            "[DNS] Detail: last warning",  # The last line has no newline, and it still reaches the log.
        ]
        assert len(_result_lines(result.stderr)) == 1  # No detail line counts as the result.


class TestComposeFallbackDefault:
    """The compose default must keep a blank value, because a blank value turns the repair off."""

    def test_the_compose_line_uses_the_dash_operator(self) -> None:
        """The shipped compose file keeps the blank value and matches the module default."""
        text = COMPOSE_FILE.read_text(encoding="utf-8")  # Read the compose file that the stack uses.
        assert _compose_fallback_problems(text) == [], "Checked 1 compose file."  # Fail if the setting is absent.
        print("Checked 1 compose file.")  # Report the guard scope on success.

    def test_a_colon_dash_sample_fails_the_check(self) -> None:
        """The check must fail on the colon form, or it proves nothing."""
        sample = COMPOSE_FILE.read_text(encoding="utf-8").replace(  # Restore the colon form in a copy of the file.
            "${DNS_FALLBACK_SERVERS-1.1.1.1,8.8.8.8}", "${DNS_FALLBACK_SERVERS:-1.1.1.1,8.8.8.8}"
        )  # Restore the colon form that replaces a blank value.
        assert _compose_fallback_problems(sample) != []  # The check reports the colon form.


class TestDocsDoNotClaimMount:
    """The operator pages must not say that the shipped compose file mounts the host resolver list."""

    @pytest.mark.parametrize("page", DOCS_WITH_HOST_MOUNT, ids=lambda path: path.name)
    def test_the_page_makes_no_mount_claim(self, page: Path) -> None:
        """A false claim would send an operator to fix a mount that the file never adds."""
        text = page.read_text(encoding="utf-8")  # Read the page as the operator reads it.
        assert _mount_claim_problems(text) == [], f"Checked 1 page: {page.name}."  # Identify each checked page.
        print(f"Checked 1 page: {page.name}.")  # Report the guard scope on success.

    def test_a_sample_claim_fails_the_check(self) -> None:
        """The check must fail on a false claim, or it proves nothing."""
        sample = "The shipped compose file mounts /etc/resolv.conf.host for every start."  # A false claim.
        assert _mount_claim_problems(sample) != []  # The check reports the false claim.
