"""Describe reported EVPN links by local member number without exposing switch addresses."""

from dataclasses import dataclass

from ..checks.switch import SwitchFieldRules
from ..foundation.limits import MAX_POD, MAX_SWITCHES
from .placement import MemberPlacement, MemberPools
from .topology import EvpnSwitchMember


@dataclass(frozen=True, slots=True, repr=False)
class MemberLinks:
    """Keep omitted peer lists distinct from explicit empty lists."""

    device: str | None
    role: str
    pod: int | None
    evpn_id: int | None
    peers: tuple[tuple[int, ...] | None, ...]
    pods: tuple[int, ...] | None = None
    placement: MemberPlacement | None = None

    @staticmethod
    def project(
        members: tuple[EvpnSwitchMember, ...], devices: dict[str, str], pools: MemberPools
    ) -> list[dict[str, object]]:
        """Resolve only reported links inside this topology, never suggested or inferred links."""
        numbers = {member.mac: number for number, member in enumerate(members, 1)}
        rows: list[dict[str, object]] = []
        for number, member in enumerate(members, 1):
            rows.append(
                {
                    "device": devices.get(member.mac),
                    "role": member.role,
                    "pod": member.pod,
                    "evpn_id": member.evpn_id,
                    "peers": [MemberLinks._resolve(links, numbers, number) for links in member.links],
                    **({"pods": list(member.pods)} if member.pods is not None else {}),
                    **pools.project(member.addresses),
                }
            )
        return rows

    @staticmethod
    def _resolve(links: tuple[str, ...] | None, numbers: dict[str, int], number: int) -> list[int] | None:
        """Use zero for unknown peers so the same check rejects them on both boundaries."""
        if links is None:
            return None
        if len(links) >= len(numbers):
            raise ValueError("Too many EVPN peers for this topology.")
        values = [numbers.get(mac, 0) for mac in links]
        MemberLinks._checked(values, number, len(numbers))
        return values

    @staticmethod
    def _checked(values: object, number: int, count: int) -> tuple[int, ...] | None:
        """A peer must identify another member exactly once in this link list."""
        if values is None:
            return None
        if not isinstance(values, list) or len(values) >= count:
            raise ValueError("Invalid EVPN peer list.")
        for value in values:
            if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= count or value == number:
                raise ValueError("Invalid EVPN peer number.")
        if len(set(values)) != len(values):
            raise ValueError("Repeated EVPN peer.")
        return tuple(values)

    @classmethod
    def parse(cls, row: object, number: int, count: int, pools: MemberPools) -> MemberLinks:
        """Verify each relationship again at the receiving boundary."""
        required = {"device", "role", "pod", "evpn_id", "peers"}
        if not isinstance(row, dict) or set(row) - {"pods", "placement"} != required:
            raise ValueError("Invalid EVPN member fields.")
        peers = row["peers"]
        if not isinstance(peers, list) or len(peers) != 3:
            raise ValueError("Expected three EVPN link categories.")
        if row["device"] is not None and not isinstance(row["device"], str):
            raise ValueError("Invalid EVPN device reference.")
        return cls(
            row["device"],
            SwitchFieldRules.require_role("member", row["role"]),
            SwitchFieldRules.optional_int("pod", row["pod"], 1, MAX_POD),
            SwitchFieldRules.optional_int("EVPN ID", row["evpn_id"], 1, None),
            tuple(cls._checked(values, number, count) for values in peers),
            SwitchFieldRules.pods(row),
            MemberPlacement.parse(row["placement"], pools) if "placement" in row else None,
        )

    def line(self, number: int, selected: set[str]) -> str:
        """Show dependent members without silently adding them to the selection."""
        status = "unmatched"
        if self.device is not None:
            status = f"selected {self.device}" if self.device in selected else f"not selected {self.device}"
        return f"Member {number}: {status}, {self.details()}."

    def details(self, lab_ids: tuple[str, ...] | None = None) -> str:
        """Use the original member numbers or their explicitly mapped lab IDs in the same link order."""
        labels = ("uplinks", "downlinks", "ESI-LAG")
        details = []
        for label, peers in zip(labels, self.peers, strict=True):
            values = "unavailable"
            if peers is not None:
                names = (str(peer) if lab_ids is None else lab_ids[peer - 1] for peer in peers)
                values = ", ".join(names) or "none"
            details.append(f"{label} {values}")
        if self.pods is not None:
            details.append("pods " + (", ".join(map(str, self.pods)) or "none"))
        return (
            f"role {self.role}, pod {self.pod or 'unavailable'}, "
            f"EVPN ID {self.evpn_id or 'unavailable'}, {', '.join(details)}"
        )


@dataclass(frozen=True, slots=True, repr=False)
class FabricDependencies:
    """Require exact agreement between topology members and the independent role inventory."""

    groups: tuple[tuple[str, tuple[MemberLinks, ...]], ...]

    @staticmethod
    def _members(rows: object, pools: MemberPools) -> tuple[MemberLinks, ...]:
        """Number peers within their own bounded topology."""
        if not isinstance(rows, list) or len(rows) > MAX_SWITCHES:
            raise ValueError("Invalid EVPN member list.")
        return tuple(MemberLinks.parse(row, index, len(rows), pools) for index, row in enumerate(rows, 1))

    @classmethod
    def parse(
        cls, raw: object, pools: dict[str, MemberPools], expected: dict[str, tuple[str, str]], unmatched: int
    ) -> FabricDependencies:
        """Reject omitted, extra, duplicated, or incorrectly assigned switches."""
        if not isinstance(raw, dict) or raw.keys() != pools.keys():
            raise ValueError("The link evidence does not match the listed topologies.")
        result = cls(tuple((key, cls._members(raw[key], pools[key])) for key in sorted(pools)))
        result._verify(expected.copy(), unmatched)
        return result

    def _verify(self, remaining: dict[str, tuple[str, str]], unmatched: int) -> None:
        """Consume each expected role exactly once across all topologies."""
        for key, members in self.groups:
            for member in members:
                if member.device is None:
                    unmatched -= 1
                elif remaining.pop(member.device, None) != (key, member.role):
                    raise ValueError("EVPN link evidence conflicts with the switch inventory.")
        if remaining or unmatched:
            raise ValueError("Incomplete EVPN membership evidence.")

    def lines(self, topology: str, selected: set[str], pools: MemberPools) -> tuple[str, ...]:
        """Limit the detailed report to the one topology that supplies the address map."""
        members = dict(self.groups)[topology]
        positions = tuple(
            member.placement.line(number, pools)
            for number, member in enumerate(members, 1)
            if member.placement is not None
        )
        return (
            "EVPN links use member numbers in this topology. Other members stay outside the selection.",
            *(member.line(number, selected) for number, member in enumerate(members, 1)),
            *positions,
            *(("Mist controls member addresses. These estimates do not assign them.",) if positions else ()),
            "Reported links do not verify cabling or available ports. The worker does not attach switches.",
        )
