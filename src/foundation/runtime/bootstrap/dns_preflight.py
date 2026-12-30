"""Repairs container name resolution before the services start.

Why:
    The container must resolve `api.mist.com`. Under Podman the container
    receives one nameserver, the address of the Podman DNS proxy on the bridge
    gateway. That proxy answers a container name such as `misthelper-app`, and
    it forwards every other name to an upstream resolver. When the network holds
    no upstream resolver, the proxy forwards nothing, and every Mist API call
    fails with `Temporary failure in name resolution`.

    An operator can repair that from the command line:

        podman network update misthelper-network --dns-add <address>

    That command is manual, and `compose down` discards the network, so the
    repair does not survive a restart. This module removes the manual step. The
    container reads the resolver list of the host, tests each address, and adds
    the first address that answers to its own resolver list.

    The compose file names the candidate resolvers in `DNS_FALLBACK_SERVERS`.
    The default holds two public resolvers. An operator whose network blocks a
    public resolver names an internal resolver there instead, and an operator
    who wants no repair at all sets the variable to an empty value. That empty
    value turns the whole repair off, and the host resolver list is not tried
    either.

    The probe host, `MIST_HOST`, must be a bare host name, such as `api.mist.com`.
    A value with a scheme, a path, or a port sends no DNS query and changes no
    file.

    On a Linux host the container can also read the host resolver list, when the
    operator mounts it at `/etc/resolv.conf.host`. That mount is optional. It
    does not work on macOS or on Windows, because the compose provider resolves
    the source path on the workstation, where the file does not exist.

Warning:
    This module edits `/etc/resolv.conf` inside the container. It never edits a
    file on the host. It appends a nameserver line and removes none, so the
    Podman proxy stays first and every container name still resolves.

Warning:
    The repair runs only after the container already failed to resolve the name.
    It therefore cannot take a working lookup away from an internal resolver.
"""

from __future__ import annotations

import ipaddress  # Validate each fallback entry as an IPv4 address.
import logging  # Log each action and each warning for the container log.
import os  # Read the probe host and the fallback list from the environment.
import re  # Match one DNS label in the probe host rule.
import socket  # Send the DNS probe and run the name lookup.
import struct  # Pack and read the DNS header fields.
from dataclasses import dataclass  # Describe each report as a frozen value.
from pathlib import Path  # Name the two resolver files.

logger = logging.getLogger(__name__)

CONTAINER_RESOLVER_FILE = Path("/etc/resolv.conf")  # The list the container reads.
HOST_RESOLVER_FILE = Path("/etc/resolv.conf.host")  # The optional host list, on a Linux host only.

FALLBACK_VARIABLE = "DNS_FALLBACK_SERVERS"  # A comma list of resolver addresses.
PROBE_HOST_VARIABLE = "MIST_HOST"  # The Mist Cloud host, which the rest of MistHelper already sets.

DEFAULT_PROBE_HOST = "api.mist.com"  # The name that must resolve for the Mist API to answer.
PROBE_TIMEOUT_SECONDS = 3.0  # A resolver that is slower than this cannot serve an interactive tool.
DNS_PORT = 53  # The port every DNS resolver listens on.
DNS_RESPONSE_HEADER_BYTES = 12  # A DNS reply carries a fixed header of this size.
DNS_ANSWER_COUNT_OFFSET = 6  # The answer count sits at this offset of the header.
DNS_QUERY_IDENTIFIER = 0x4D48  # Any value works. This one spells "MH" for MistHelper.
DEFAULT_FALLBACK_SERVERS = ("1.1.1.1", "8.8.8.8")  # The list when the variable is unset.
BARE_HOST_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")  # One DNS label.
BARE_HOST_MAX_LENGTH = 253  # The longest name that the DNS protocol allows.

# WHY: A loopback address inside the container reaches the container itself, not
# the host. A host that runs systemd-resolved lists 127.0.0.53, and that address
# answers nothing here. Skip every address in these two ranges.
UNREACHABLE_PREFIXES = ("127.", "0.")


@dataclass(frozen=True, slots=True)
class DnsRepairReport:
    """The outcome of one preflight.

    Attributes:
        already_working: True when the container resolved the name with the
            resolver list it already had. No repair ran.
        added: The resolver addresses that the preflight added.
        rejected: The candidate addresses that answered nothing.
        resolved: True when the container can resolve the name now.
        refused: The candidate that answered when the container resolver file
            refused its write. The walk stops at this address.
        probe_rejected: True when the probe host is not a bare host name. No DNS
            query was sent, and no file was changed.
    """

    already_working: bool  # True when the probe resolved before any repair ran.
    added: tuple[str, ...]  # The address that the repair added, at most one.
    rejected: tuple[str, ...]  # The candidates that answered nothing, in walk order.
    resolved: bool  # True when the container resolves the probe name now.
    refused: tuple[str, ...] = ()  # The candidate that answered, when its write was refused.
    probe_rejected: bool = False  # True when the probe host is not a bare host name.

    def describe(self) -> str:
        """Return one result line for the container log.

        Test `added` and `refused` before `rejected`. Earlier probes can fail
        before a resolver answers. Those failures must not hide the answer.
        """
        if self.probe_rejected:  # A value that is not a host name never reached the network.
            return (  # Name the rule and the fix, without echoing the bad value.
                "[DNS] WARNING: the value of MIST_HOST is not a bare host name, so the DNS repair did not run. "
                "Set MIST_HOST to a host name such as api.mist.com, without https:// and without a path."
            )
        if self.already_working:  # The common case on a correctly configured network.
            return "[DNS] The container resolves external names. No repair is needed."  # Already resolves.
        if self.added:  # The repair worked, so name the address that fixed it.
            text = f"[DNS] Added the resolver {', '.join(self.added)}. External names resolve now."  # Success line.
            return text + self._answered_nothing()  # Name blocked addresses too, because they show a firewall rule.
        if self.refused:  # The resolver answered, but the container resolver file refused the write.
            text = (  # Build the refused-write line in two parts.
                f"[DNS] WARNING: the resolver {', '.join(self.refused)} answered, but the write to the container "
                "resolver file was refused. See the detail line for the cause."
            )
            return text + self._answered_nothing()  # Name blocked addresses after the cause.
        return self._failure_text()  # Every other case is a failure of the whole repair.

    def _failure_text(self) -> str:
        """Return the warning for a repair that added no resolver.

        Returns:
            The warning that names each tried address, or the warning that no candidate exists.
        """
        if self.rejected:  # Every candidate failed, so name them for the operator.
            return f"[DNS] WARNING: no resolver answered. Tried: {', '.join(self.rejected)}."  # Name each try.
        return (  # The warning for a host with no candidate at all.
            "[DNS] WARNING: the container cannot resolve external names, and it has no candidate resolver. "
            "Check DNS_FALLBACK_SERVERS."
        )

    def _answered_nothing(self) -> str:
        """Name the candidates that answered nothing, so the operator sees each blocked address.

        Returns:
            A sentence that names the blocked addresses, or an empty text when no address was blocked.
        """
        if not self.rejected:  # No blocked address, so the outcome line needs no suffix.
            return ""  # Nothing to append to the outcome line.
        return f" These answered nothing: {', '.join(self.rejected)}."  # The suffix that names each blocked address.


class ContainerDnsRepair:
    """Tests container name resolution and adds a working resolver when it fails."""

    def __init__(
        self,
        probe_host: str = DEFAULT_PROBE_HOST,
        container_file: Path = CONTAINER_RESOLVER_FILE,
        host_file: Path = HOST_RESOLVER_FILE,
        fallback_servers: tuple[str, ...] = (),
    ) -> None:
        """Store the name to test, the two resolver files, and the fallback list.

        Args:
            probe_host: The name that must resolve.
            container_file: The resolver list the container reads.
            host_file: The optional host resolver list, read only.
            fallback_servers: The addresses the operator named.
        """
        self._probe_host = probe_host  # The one name that decides whether a repair is needed.
        self._container_file = container_file  # The file this class may edit.
        self._host_file = host_file  # The file this class only reads.
        self._fallback_servers = fallback_servers  # The operator preference, tried before the host file.

    @classmethod
    def from_environment(cls) -> ContainerDnsRepair:
        """Build the repair object from the container environment.

        An unset fallback variable uses the default list. A blank fallback
        variable turns the repair off. A blank probe host uses the default name.

        Returns:
            The repair object, with the probe host and the fallback list that
            the compose file supplies.
        """
        logger.info("Read the DNS preflight settings.")  # Keep raw environment values out of the log.
        probe = (os.environ.get(PROBE_HOST_VARIABLE) or "").strip()  # A blank or unset host is empty text.
        probe = probe or DEFAULT_PROBE_HOST  # The default name stands in for an empty host.
        raw = os.environ.get(FALLBACK_VARIABLE)  # None when unset. Empty text turns the repair off.
        servers = DEFAULT_FALLBACK_SERVERS if raw is None else cls.parse_fallback_list(raw)  # Unset uses the default.
        logger.debug("The fallback list holds %d address(es)", len(servers))  # Log the parsed count.
        return cls(probe_host=probe, fallback_servers=servers)  # Defer validation until before the first lookup.

    @staticmethod
    def parse_fallback_list(raw: str) -> tuple[str, ...]:
        """Keep IPv4 addresses in the order that the operator specified.

        Ignore blank entries. Warn about each invalid entry.
        """
        logger.info("Check the fallback resolver addresses.")  # Identify input errors before the first probe.
        kept: list[str] = []  # Keep the written order, because the operator lists the preferred resolver first.
        for part in raw.split(","):  # Each comma separates one entry of the list.
            entry = part.strip()  # Remove the spaces at both ends of the entry.
            if not entry:  # A trailing comma leaves a blank entry, which names no resolver.
                continue  # Skip the blank entry.
            try:  # Reject a malformed address before a socket can use it.
                ipaddress.IPv4Address(entry)  # Accept dot notation only, so a name or an IPv6 address is refused.
            except ValueError:  # The text is not an IPv4 address.
                logger.warning(  # Name the entry through ascii(), so the log stays ASCII.
                    "Ignored the fallback resolver %s, because it is not an IPv4 address.", ascii(entry)
                )
                continue  # Skip the entry, because it names no usable resolver.
            kept.append(entry)  # Keep the valid address in its written position.
        logger.debug("Accepted %d fallback addresses.", len(kept))  # An empty list disables the repair.
        return tuple(kept)  # Return the addresses in the written order.

    @staticmethod
    def is_bare_host_name(name: str) -> bool:
        """Report whether the probe host is a bare DNS host name.

        Why:
            A value with a scheme, a path, or a port is not a DNS name. Sending it
            to a resolver makes a malformed question, and the operator then sees a
            fault that is hard to read. The rule accepts ASCII letters, digits, and
            hyphens, with a dot between labels.

        Args:
            name: The probe host, after a blank value received its default.

        Returns:
            True when each label holds 1 to 63 characters with no edge hyphen, and
            the whole name holds 253 characters or fewer.
        """
        if len(name) > BARE_HOST_MAX_LENGTH:  # A longer name breaks the DNS length limit.
            return False  # Refuse the name, because its length is outside the protocol limit.
        labels = name.split(".")  # Each dot separates one label, and an empty label is a fault.
        return all(BARE_HOST_LABEL.fullmatch(label) is not None for label in labels)  # Every label must match.

    @staticmethod
    def read_nameservers(path: Path) -> tuple[str, ...]:
        """Return every nameserver address of a resolver file.

        Args:
            path: The resolver file to read.

        Returns:
            The addresses, in the order the file lists them. A path that is not
            a readable file gives an empty result, because the mount is optional
            and a missing mount must not stop the container.
        """
        if not path.is_file():  # A compose provider creates a folder when the source path is absent.
            logger.debug("No resolver file exists at %s", path)  # Not a fault. The mount is optional.
            return ()
        try:  # A permission fault is possible, and it must warn and never raise.
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as fault:  # An unreadable file must warn and never raise.
            logger.warning("Could not read the resolver file %s: %s", path, fault)
            return ()
        found: list[str] = []  # Collect the addresses in file order, because order is preference.
        for line in text.splitlines():
            parts = line.split()  # A nameserver line holds the keyword and then the address.
            if len(parts) >= 2 and parts[0] == "nameserver" and parts[1] not in found:
                found.append(parts[1])
        return tuple(found)

    @staticmethod
    def build_query(name: str) -> bytes:
        """Build a DNS question that asks one resolver for an address.

        Why:
            The image installs no `dig` and no `nslookup`. The standard library
            has no way to ask one named resolver either, because `getaddrinfo`
            always reads `/etc/resolv.conf`. This method builds the question
            itself, which is 30 lines of bytes and no new dependency.

        Args:
            name: The name to ask about.

        Returns:
            The DNS query packet.
        """
        header = struct.pack(
            "!HHHHHH",
            DNS_QUERY_IDENTIFIER,  # The identifier, which the reply repeats.
            0x0100,  # The flags. This value asks the resolver to do the work.
            1,  # One question follows.
            0,  # No answer travels in a question.
            0,  # No authority record travels in a question.
            0,  # No additional record travels in a question.
        )
        body = b"".join(
            bytes([len(label)]) + label.encode("ascii")  # A DNS name writes each label after its length.
            for label in name.split(".")
            if label
        )
        return header + body + b"\x00" + struct.pack("!HH", 1, 1)  # The root label, then type A and class IN.

    def query(self, server: str) -> bool:
        """Ask one resolver for the probe name and report whether it answered.

        Args:
            server: The resolver address to ask.

        Returns:
            True when the resolver returned at least one answer record.
        """
        logger.info("Test the resolver %s with the name %s", server, self._probe_host)  # Log before the test.
        try:  # A resolver that refuses or times out is a normal outcome here, never a fault.
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:  # Isolate each candidate probe.
                probe.settimeout(PROBE_TIMEOUT_SECONDS)  # A slow resolver must not hold the container start.
                probe.sendto(self.build_query(self._probe_host), (server, DNS_PORT))  # Test this address directly.
                reply, _address = probe.recvfrom(512)  # A 512-byte buffer holds every reply to an A question.
        except OSError as fault:  # A timeout, a refusal, and an unreachable address all land here.
            logger.debug("The resolver %s did not answer: %s", server, fault)  # Log the failure detail.
            return False  # Try the next candidate.
        if len(reply) < DNS_RESPONSE_HEADER_BYTES:  # A short reply carries no answer count.
            logger.debug("The resolver %s returned a short reply.", server)  # Explain the failed probe.
            return False  # A short header cannot prove resolution.
        answers = int(struct.unpack("!H", reply[DNS_ANSWER_COUNT_OFFSET : DNS_ANSWER_COUNT_OFFSET + 2])[0])  # ANCOUNT.
        logger.debug("The resolver %s returned %d answer records", server, answers)  # Log the result count.
        return answers > 0  # A negative reply does not qualify the candidate.

    def resolves_now(self) -> bool:
        """Report whether the container resolves the probe name with its current settings.

        Returns:
            True when name resolution already works.
        """
        logger.info("Test whether the container resolves %s", self._probe_host)  # Log before the test.
        try:  # A failure is the case this whole module exists to repair.
            socket.getaddrinfo(self._probe_host, None, family=socket.AF_INET)  # Check the current IPv4 resolver.
        except OSError as fault:  # The name did not resolve, so a repair may be needed.
            logger.debug("The container could not resolve %s: %s", self._probe_host, fault)  # Record the lookup error.
            return False  # Permit the repair to test the candidates.
        logger.debug("The container resolved %s.", self._probe_host)  # Explain why the repair stops.
        return True  # Preserve a working configuration.

    def candidates(self) -> tuple[str, ...]:
        """Prefer the operator list to the optional host list.

        An empty operator list disables both lists. The current resolvers
        already failed. A loopback address reaches only the container.
        """
        logger.info("Select the DNS repair candidates.")  # Distinguish a disabled repair from failed probes.
        if not self._fallback_servers:  # An empty operator list turns the whole repair off, host list included.
            logger.debug("The fallback list is empty, so no resolver is tried")  # Log why no candidate exists.
            return ()  # The repair is off, so no address is tried.
        current = set(self.read_nameservers(self._container_file))  # The addresses that already failed.
        usable: list[str] = []  # Collect in preference order, because the first answer wins.
        for address in self._fallback_servers + self.read_nameservers(self._host_file):  # Prefer operator settings.
            if address in current or address in usable:  # A repeat costs a probe and repairs nothing.
                continue  # Test each new address only once.
            if address.startswith(UNREACHABLE_PREFIXES):  # A loopback address reaches the container itself.
                logger.debug("Skip the resolver %s, because a container cannot reach it", address)  # Explain the skip.
                continue  # A local address cannot reach a host resolver.
            usable.append(address)  # Preserve the order of the remaining candidates.
        logger.debug("Selected %d DNS repair candidates.", len(usable))  # Show how many probes can run.
        return tuple(usable)  # Keep the order fixed during the walk.

    def add_nameserver(self, server: str) -> bool:
        """Append one nameserver line to the container resolver list.

        Args:
            server: The resolver address to add.

        Returns:
            True when the write succeeded.
        """
        logger.info("Add the resolver %s to %s", server, self._container_file)  # Log before the write.
        try:  # A read-only mount is possible, so a failed write must warn and never raise.
            with self._container_file.open("a", encoding="utf-8") as target:
                target.write(f"nameserver {server}\n")
        except OSError as fault:  # The container cannot repair itself, and the caller reports that.
            logger.warning("Could not write %s: %s", self._container_file, fault)
            return False
        logger.debug("The resolver %s is now in the container resolver list", server)  # Log the result.
        return True

    def repair(self) -> DnsRepairReport:
        """Report the first resolver that answers and whether its write succeeds."""
        if not self.is_bare_host_name(self._probe_host):  # A value with a scheme or a path must send no query.
            logger.warning("The value of MIST_HOST is not a bare host name. The repair did not run.")  # Hide the input.
            return DnsRepairReport(  # Report the rejection, because no network call was made.
                already_working=False, added=(), rejected=(), resolved=False, probe_rejected=True
            )
        if self.resolves_now():  # The network is already correct, which is the common case.
            return DnsRepairReport(already_working=True, added=(), rejected=(), resolved=True)  # No write is needed.
        logger.warning("The container cannot resolve %s. Look for a working resolver.", self._probe_host)  # State why.
        rejected: list[str] = []  # Name every failed candidate, so the operator can see the attempt.
        for address in self.candidates():  # Stop at the first address that answers and that writes.
            if not self.query(address):  # Only an answer permits a write.
                rejected.append(address)  # Report failures in probe order.
                continue  # A later resolver can still answer.
            if not self.add_nameserver(address):  # The file refused the write, so the walk stops here.
                return DnsRepairReport(  # Report the candidate whose write was refused.
                    already_working=False,
                    added=(),
                    rejected=tuple(rejected),
                    refused=(address,),
                    resolved=False,
                )
            return self._added_report(address, tuple(rejected))  # Report the repair that worked.
        return DnsRepairReport(already_working=False, added=(), rejected=tuple(rejected), resolved=False)  # No repair.

    @staticmethod
    def _added_report(address: str, rejected: tuple[str, ...]) -> DnsRepairReport:
        """Build the success report after the write, without a second lookup.

        Args:
            address: The resolver address that the preflight added.
            rejected: The candidate addresses that answered nothing before it.

        Returns:
            The report of a repair that worked.
        """
        # WHY: this reports the proof, not a second lookup. The resolver already
        # answered the probe name in `query`, and the write put it in the file, so
        # every process that starts after this one resolves the name. A second
        # `resolves_now` call here returns a false negative, because glibc reads
        # `/etc/resolv.conf` one time for each process and caches the result. A
        # real container proved that: it appended a working resolver, the check
        # still failed, and the report then named a success as a failure.
        return DnsRepairReport(  # Build the success report from the probe and the write.
            already_working=False, added=(address,), rejected=rejected, resolved=True
        )


def main() -> int:
    """Run the preflight and print one line for the container log.

    Why:
        The container start script calls this. It prints a single line, and it
        always reports success, because a container that cannot resolve a name
        must still start. The portal then reports the fault to the operator, and
        that is a clearer message than a container that never starts.

    Returns:
        Always 0, so a failed repair never stops the container.
    """
    logging.basicConfig(level=logging.WARNING, format="%(message)s")  # One line only, because bash prints it.
    report = ContainerDnsRepair.from_environment().repair()  # The class holds every decision.
    print(report.describe())  # The start script sends this line to the container log.
    return 0


if __name__ == "__main__":  # The start script runs this module directly.
    raise SystemExit(main())
