"""Prepare an incomplete, read-only preview of supported EVPN options."""

from __future__ import annotations

import ipaddress
import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Literal

from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames

LOGGER = logging.getLogger(__name__)


class EvpnOptionsError(ValueError):
    """Report an unsupported or unsafe EVPN options preview."""


@dataclass(frozen=True)
class EvpnOptionsPreview:
    """Hold preview data that cannot authorize a destination write."""

    options: dict[str, object] = field(repr=False)
    complete: Literal[False] = field(default=False, init=False)


class EvpnOptionsSchema:
    """Validate the supported subset of the local Mist EVPN schema."""

    FIELDS = {
        "options": {
            "auto_loopback_subnet": "ipv4",
            "auto_loopback_subnet6": "ipv6",
            "auto_router_id_subnet": "ipv4",
            "auto_router_id_subnet6": "ipv6",
            "core_as_border": "bool",
            "enable_inband_mgmt": "bool",
            "enable_inband_ztp": "bool",
            "overlay": "overlay",
            "per_vlan_vga_v4_mac": "bool",
            "per_vlan_vga_v6_mac": "bool",
            "routed_at": "tier",
            "underlay": "underlay",
            "vs_instances": "vs_instances",
        },
        "underlay": {"as_base": "asn", "routed_id_prefix": "length", "subnet": "network", "use_ipv6": "bool"},
        "overlay": {"as": "asn"},
    }

    @staticmethod
    def protected_prefixes(options: dict[str, object]) -> set[str]:
        """Reserve both documented underlay defaults. A missing family flag does not prove either range is free."""
        prefixes = {"172.16.192.0/24", "fd33:ab00:2::/64", "172.16.254.0/23", "10.255.240.0/20", "fd31:5700::/64"}
        return prefixes.union(EvpnOptionsSchema.explicit_prefixes(options))

    @staticmethod
    def explicit_prefixes(options: dict[str, object]) -> tuple[str, ...]:
        """Preserve repeated source claims so the allocator can reject ambiguous mappings."""
        prefixes = []
        underlay = options.get("underlay", {})
        if not isinstance(underlay, dict):
            raise EvpnOptionsError("Invalid underlay address settings.")
        for scope, fields in (("options", options), ("underlay", underlay)):
            for key, value in fields.items():
                kind = EvpnOptionsSchema.FIELDS[scope][key]
                if kind in ("network", "ipv4", "ipv6"):
                    prefixes.append(str(EvpnOptionsSchema.network(value, kind)))
        return tuple(prefixes)

    @staticmethod
    def network(value: object, kind: str) -> ipaddress.IPv4Network | ipaddress.IPv6Network:
        """Reject malformed, noncanonical, or wrong-family subnet text."""
        if not isinstance(value, str) or "%" in value:
            raise EvpnOptionsError("Invalid EVPN subnet.")
        network: ipaddress.IPv4Network | ipaddress.IPv6Network | None
        try:
            network = ipaddress.ip_network(value, strict=True)
        except ValueError:
            network = None
        if network is None:
            raise EvpnOptionsError("Invalid EVPN subnet.")
        if str(network) != value or (kind == "ipv4" and network.version != 4):
            raise EvpnOptionsError("Invalid EVPN subnet.")
        if kind == "ipv6" and network.version != 6:
            raise EvpnOptionsError("Invalid EVPN subnet.")
        return network

    @staticmethod
    def scalar(value: object, kind: str) -> bool:
        """Check each scalar without adding a missing schema default."""
        if kind == "bool":
            return isinstance(value, bool)
        if kind == "asn":
            return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 65535
        if kind == "tier":
            return value in ("core", "distribution", "edge")
        if kind == "length":
            return isinstance(value, str) and re.fullmatch(r"/(?:[0-9]|[12][0-9]|3[0-2])", value) is not None
        raise EvpnOptionsError("Unsupported EVPN options field.")

    @classmethod
    def _underlay(cls, result: dict[str, object]) -> None:
        """Reject an explicit underlay family that conflicts with its subnet."""
        if "subnet" in result and "use_ipv6" in result:
            network = cls.network(result["subnet"], "network")
            if (network.version == 6) != result["use_ipv6"]:
                raise EvpnOptionsError("EVPN underlay address family does not match its setting.")

    @staticmethod
    def _instances(raw: object) -> dict[str, object]:
        """Copy bounded EX9200 virtual-switch references without resolving them."""
        if not isinstance(raw, dict) or len(raw) > 10000:
            raise EvpnOptionsError("Invalid EVPN virtual-switch instances.")
        result: dict[str, object] = {}
        for name, settings in raw.items():
            if not NetworkReferenceNames.network_labels([name]) or not isinstance(settings, dict):
                raise EvpnOptionsError("Invalid EVPN virtual-switch instance.")
            if set(settings) - {"networks"}:
                raise EvpnOptionsError("Unsupported EVPN virtual-switch field.")
            copied: dict[str, object] = {}
            if "networks" in settings:
                networks = settings["networks"]
                if not NetworkReferenceNames.network_labels(networks) or len(networks) != len(set(networks)):
                    raise EvpnOptionsError("Invalid EVPN virtual-switch networks.")
                copied["networks"] = list(networks)
            result[name] = copied
        return result

    @classmethod
    def validate(cls, raw: object, scope: str) -> dict[str, object]:
        """Validate all fields before any address translation begins."""
        if not isinstance(raw, dict) or not all(isinstance(key, str) for key in raw):
            raise EvpnOptionsError("Invalid EVPN options object.")
        fields = cls.FIELDS[scope]
        if set(raw) - fields.keys():
            raise EvpnOptionsError("Unsupported EVPN options field.")
        result: dict[str, object] = {}
        for key, value in raw.items():
            kind = fields[key]
            if kind in ("underlay", "overlay"):
                result[key] = cls.validate(value, kind)
            elif kind == "vs_instances":
                result[key] = cls._instances(value)
            elif kind in ("ipv4", "ipv6", "network"):
                cls.network(value, kind)
                result[key] = value
            else:
                if not cls.scalar(value, kind):
                    raise EvpnOptionsError("Invalid EVPN options field.")
                result[key] = value
        cls._underlay(result)
        return result


class EvpnOptionsPlanner:
    """Translate supported prefixes without authorizing any action."""

    @staticmethod
    def translate_prefix(value: object, kind: str, translate: Callable[[str], str]) -> str:
        """Require a disjoint destination subnet of the same family and size."""
        source = EvpnOptionsSchema.network(value, kind)
        LOGGER.info("Translating an EVPN subnet for the preview.")
        destination_text: str | None
        try:
            destination_text = translate(str(source))
        except ValueError:
            destination_text = None
        if destination_text is None:
            LOGGER.error("An EVPN subnet has no valid translation.")
            raise EvpnOptionsError("An EVPN subnet has no valid translation.")
        destination = EvpnOptionsSchema.network(destination_text, kind)
        if source.version != destination.version or source.prefixlen != destination.prefixlen:
            raise EvpnOptionsError("An EVPN subnet translation changes its family or size.")
        if source == destination:
            raise EvpnOptionsError("An EVPN subnet translation is not disjoint from its source.")
        LOGGER.debug("An EVPN subnet translation passed the local shape checks.")
        return str(destination)

    @classmethod
    def _convert(cls, data: dict[str, object], scope: str, translate: Callable[[str], str]) -> dict[str, object]:
        """Copy supported fields and translate each explicit subnet."""
        result: dict[str, object] = {}
        for key, value in data.items():
            kind = EvpnOptionsSchema.FIELDS[scope][key]
            if kind in ("ipv4", "ipv6", "network"):
                result[key] = cls.translate_prefix(value, kind, translate)
            elif kind in ("underlay", "overlay") and isinstance(value, dict):
                result[key] = cls._convert(value, kind, translate)
            else:
                result[key] = value
        return result

    def preview(self, options: object, translate: Callable[[str], str]) -> EvpnOptionsPreview:
        """Return supported options as an incomplete, non-authorizing preview."""
        LOGGER.info("Validating EVPN options for a read-only preview.")
        validated = EvpnOptionsSchema.validate(options, "options")
        LOGGER.debug("Validated the supported EVPN options.")
        LOGGER.info("Preparing the EVPN options preview.")
        converted = self._convert(validated, "options", translate)
        LOGGER.debug("Prepared an incomplete EVPN options preview.")
        return EvpnOptionsPreview(converted)


@dataclass(frozen=True, slots=True, repr=False)
class VrfLoopbacks:
    """Keep explicit VRF loopback pools distinct from the topology defaults."""

    FIELDS = {"evpn_auto_loopback_subnet": "ipv4", "evpn_auto_loopback_subnet6": "ipv6"}
    entries: tuple[tuple[str, str], ...]

    @classmethod
    def read(cls, settings: dict[str, object]) -> VrfLoopbacks:
        """Validate only supplied pools and never infer a missing family."""
        entries = []
        for key, kind in cls.FIELDS.items():
            if key in settings:
                network = EvpnOptionsSchema.network(settings[key], kind)
                if not network.prefixlen:
                    raise EvpnOptionsError("A VRF loopback pool must use a specific subnet.")
                entries.append((key, str(network)))
        return cls(tuple(entries))

    def translate(self, subnet: Callable[[str], str]) -> dict[str, str]:
        """Apply the same size and family checks as the topology address map."""
        return {
            key: EvpnOptionsPlanner.translate_prefix(value, self.FIELDS[key], subnet) for key, value in self.entries
        }

    @staticmethod
    def require_isolation(pools: list[str], reserved: Iterable[str]) -> None:
        """Merge only endpoint ranges so a duplicate pool still fails the adjacent interval check."""
        claimed = tuple(map(ipaddress.ip_network, reserved))
        blocks = list(map(ipaddress.ip_network, pools))
        blocks.extend(ipaddress.collapse_addresses(item for item in claimed if isinstance(item, ipaddress.IPv4Network)))
        blocks.extend(ipaddress.collapse_addresses(item for item in claimed if isinstance(item, ipaddress.IPv6Network)))
        ordered = sorted(blocks, key=lambda block: (block.version, int(block.network_address)))
        if any(left.overlaps(right) for left, right in pairwise(ordered) if left.version == right.version):
            raise EvpnOptionsError("A VRF loopback pool overlaps another address range.")
