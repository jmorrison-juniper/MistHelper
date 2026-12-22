"""Derive configured management ranges without retaining device identifiers or host settings."""

import re
from collections.abc import Mapping
from ipaddress import IPv4Network, IPv6Network

from src.interfaces.campus_clone.planning.routing.network import NetworkFields


class ManagementRanges:
    """Accept only management interfaces that the device schema identifies."""

    @classmethod
    def collect(cls, device: Mapping[str, object]) -> set[str]:
        """Keep in-band, out-of-band, and second-node assignments separate."""
        kind = device.get("type")
        prefixes: set[str] = set()
        for field in ("ip_config", "oob_ip_config"):
            if field not in device:
                continue
            allowed = ("ap", "switch") if field == "ip_config" else ("switch", "gateway")
            settings = device[field]
            if kind not in allowed or not isinstance(settings, dict):
                raise ValueError("Check the device management interface.")
            prefixes.update(cls._interface(settings, ipv6=kind == "ap"))
            if "node1" in settings:
                node = settings["node1"]
                if kind != "gateway" or not isinstance(node, dict) or "node1" in node:
                    raise ValueError("Check the second gateway management interface.")
                prefixes.update(cls._interface(node, ipv6=False))
        return prefixes

    @classmethod
    def _interface(cls, settings: dict[str, object], *, ipv6: bool) -> set[str]:
        """Reject IPv6 evidence on a family without a documented management IPv6 field."""
        prefixes = cls._family(settings, "")
        if ipv6:
            prefixes.update(cls._family(settings, "6"))
        elif settings.keys() & {"type6", "ip6", "netmask6", "gateway6"}:
            raise ValueError("Unsupported management address family.")
        return prefixes

    @staticmethod
    def _static(settings: dict[str, object], suffix: str) -> bool:
        """An omitted mode can accompany an explicit address, but never accept conflicting DHCP evidence."""
        mode = settings.get("type" + suffix)
        fields = {"ip" + suffix, "netmask" + suffix, "gateway" + suffix}
        automatic = ("dhcp", "autoconf", "disabled") if suffix else ("dhcp",)
        implicit = "type" + suffix not in settings
        if (implicit or mode in automatic) and not fields.intersection(settings):
            return False
        if not implicit and mode != "static":
            raise ValueError("Check the management address mode.")
        if "network" in settings:  # A named Junos network can override the interface mask.
            raise ValueError("Cannot verify the named management subnet.")
        return True

    @classmethod
    def _family(cls, settings: dict[str, object], suffix: str) -> set[str]:
        """Never infer a subnet from a host address or an automatic assignment."""
        if not cls._static(settings, suffix):
            return set()
        version = 6 if suffix else 4
        address = NetworkFields.address(settings.get("ip" + suffix), version)
        network = cls.network(str(address), settings.get("netmask" + suffix), version)
        if "gateway" + suffix in settings:
            gateway = NetworkFields.address(settings["gateway" + suffix], version)
            if gateway not in network:
                raise ValueError("The management gateway is outside the configured subnet.")
        return {str(network)}

    @staticmethod
    def network(address: str, mask: object, version: int) -> IPv4Network | IPv6Network:
        """Reject wildcard masks and ambiguous prefix lengths before allocation."""
        if not isinstance(mask, str) or not 1 <= len(mask) <= 15:
            raise ValueError("Check the management netmask.")
        try:
            if version == 4 and "." in mask:
                network = IPv4Network((address, mask), strict=False)
                if str(network.netmask) == mask:
                    return network
            elif re.fullmatch(r"/?(0|[1-9][0-9]{0,2})", mask):
                family = IPv6Network if version == 6 else IPv4Network
                return family((address, int(mask.removeprefix("/"))), strict=False)
        except ValueError:
            raise ValueError("Invalid management subnet.") from None
        raise ValueError("Check the management prefix length.")
