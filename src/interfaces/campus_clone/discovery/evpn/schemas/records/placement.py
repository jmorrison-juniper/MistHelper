"""Project read-only EVPN member addresses relative to explicit infrastructure pools."""

from dataclasses import dataclass
from ipaddress import IPv4Network, IPv6Network, ip_interface, ip_network

from src.interfaces.campus_clone.domain.plan.source import SourceEvidence

from ..checks.switch import SwitchFieldRules
from ..foundation.limits import MAX_SWITCHES
from .topology import EvpnSwitchMember

type Network = IPv4Network | IPv6Network


@dataclass(frozen=True, slots=True)
class MemberPools:
    """Keep router IDs separate from underlay links and unrelated endpoint subnets."""

    router: Network | None
    underlay: Network | None

    @classmethod
    def read(cls, options: dict[str, object], mapping: dict[str, str] | None = None) -> MemberPools:
        """Resolve the same validated topology fields on either side of the map."""
        underlay = options.get("underlay", {})
        if not isinstance(underlay, dict):
            raise ValueError("Invalid EVPN underlay.")

        def pool(value: object) -> Network | None:
            """An absent pool cannot establish a member address."""
            if value is None:
                return None
            if not isinstance(value, str) or (mapping is not None and value not in mapping):
                raise ValueError("Missing EVPN address map.")
            return ip_network(value if mapping is None else mapping[value])

        return cls(pool(options.get("auto_router_id_subnet")), pool(underlay.get("subnet")))

    @staticmethod
    def _offset(value: str, pool: Network | None) -> list[int | None] | str:
        """Do not infer a mapping when only part of a downlink subnet fits."""
        interface = ip_interface(value)
        if pool is None or interface.ip not in pool or interface.network.prefixlen < pool.prefixlen:
            return "unmapped"
        return [int(interface.ip) - int(pool.network_address), interface.network.prefixlen if "/" in value else None]

    def project(self, member: EvpnSwitchMember.Addresses) -> dict[str, object]:
        """Bind unmapped hosts to the review without exposing their values."""
        if member.router_id is None and member.downlink_ips is None:
            return {}
        evidence: dict[str, object] = {"ok": True, "router": member.router_id, "downlinks": member.downlink_ips}
        fields: dict[str, object] = {"fingerprint": SourceEvidence.fingerprint(evidence)}
        if member.router_id is not None:
            fields["router"] = self._offset(member.router_id, self.router)
        if member.downlink_ips is not None:
            fields["downlinks"] = [self._offset(value, self.underlay) for value in member.downlink_ips]
        return {"placement": fields}


@dataclass(frozen=True, slots=True)
class MemberOffset:
    """Represent one position in a reported address list, including an unmapped position."""

    offset: int | None
    mask: int | None

    @classmethod
    def parse(cls, value: object, *, router: bool = False) -> MemberOffset:
        """Reject Boolean offsets, out-of-range values, and masks on router IDs."""
        if value == "unmapped":
            return cls(None, None)
        if not isinstance(value, list) or len(value) != 2:
            raise ValueError("Invalid EVPN member position.")
        maximum = (1 << (32 if router else 128)) - 1
        offset = SwitchFieldRules.optional_int("EVPN host offset", value[0], 0, maximum)
        if offset is None:
            raise ValueError("Invalid EVPN host offset.")
        mask = SwitchFieldRules.optional_int("EVPN mask", value[1], 0, 128)
        if router and mask is not None:
            raise ValueError("Invalid EVPN downlink mask.")
        return cls(offset, mask)

    def validate(self, pool: Network | None) -> None:
        """Reject invalid positions even for members outside the selection."""
        if self.offset is None:
            return
        if pool is None or self.offset >= pool.num_addresses:
            raise ValueError("The EVPN host offset exceeds the pool.")
        if self.mask is not None and not pool.prefixlen <= self.mask <= pool.max_prefixlen:
            raise ValueError("The EVPN downlink exceeds the pool.")

    def translate(self, pool: Network | None) -> str:
        """Preserve the host offset and the presence of a mask in the lab."""
        self.validate(pool)
        if self.offset is None or pool is None:
            return "unmapped"
        address = pool[self.offset]
        return str(address) if self.mask is None else f"{address}/{self.mask}"


@dataclass(frozen=True, slots=True, repr=False)
class MemberPlacement:
    """Keep reported address order separate from peer order."""

    router: MemberOffset | None
    downlinks: tuple[MemberOffset, ...] | None

    @classmethod
    def parse(cls, value: object, pools: MemberPools) -> MemberPlacement:
        """Require at least one explicit address field and the original comparison evidence."""
        if not isinstance(value, dict) or set(value) - {"fingerprint", "router", "downlinks"}:
            raise ValueError("Invalid EVPN placement fields.")
        SourceEvidence.validate(value.get("fingerprint"))
        router = MemberOffset.parse(value["router"], router=True) if "router" in value else None
        if router is not None:
            router.validate(pools.router)
            if "downlinks" not in value:
                return cls(router, None)
        rows = value.get("downlinks")
        if not isinstance(rows, list) or len(rows) > MAX_SWITCHES:
            raise ValueError("Invalid EVPN downlink positions.")
        downlinks = tuple(MemberOffset.parse(row) for row in rows)
        for item in downlinks:
            item.validate(pools.underlay)
        return cls(router, downlinks)

    def line(self, number: int, pools: MemberPools) -> str:
        """Show the translated observations without implying that Mist will assign them."""
        router = self.router.translate(pools.router) if self.router else "unavailable"
        addresses = "unavailable"
        if self.downlinks is not None:
            addresses = ", ".join(item.translate(pools.underlay) for item in self.downlinks) or "none"
        return f"Member {number} lab router ID: {router}. Downlink addresses: {addresses}."
