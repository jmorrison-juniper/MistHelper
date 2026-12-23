"""Derive lab interface ranges without retaining device identifiers, network names, or host settings."""

import re
from collections.abc import Mapping
from ipaddress import IPv4Network, IPv6Network

from src.interfaces.campus_clone.domain.addressing.secondary import SecondaryAddresses
from src.interfaces.campus_clone.planning.composition.services import TemplateServers
from src.interfaces.campus_clone.planning.evpn_options import VrfLoopbacks
from src.interfaces.campus_clone.planning.routing.network import NetworkFields, StaticRoutes
from src.interfaces.campus_clone.planning.routing.network_source import AggregateRoutes
from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames


class DeviceRoutes:
    """Collect switch routes without requiring local copies of inherited network definitions."""

    @classmethod
    def collect(cls, device: Mapping[str, object]) -> set[str]:
        """Keep nested routes distinct from device management settings."""
        prefixes = StaticRoutes.read(device).exclusions()
        if device.get("type") != "switch":
            if AggregateRoutes.FAMILIES.keys() & device.keys():
                raise ValueError("Aggregate route settings require a switch.")
            return prefixes
        prefixes.update(AggregateRoutes.read(device).exclusions())
        instances = device.get("vrf_instances", {})
        if not isinstance(instances, dict) or len(instances) > 256:
            raise ValueError("Check the lab switch routing instances.")
        for instance in instances.values():
            prefixes.update(cls.instance(instance))
        return prefixes

    @staticmethod
    def instance(settings: object) -> set[str]:
        """Reserve explicit lab loopback ranges without requiring local network membership."""
        allowed = {"networks", *StaticRoutes.FAMILIES, *AggregateRoutes.FAMILIES, *VrfLoopbacks.FIELDS}
        if not isinstance(settings, dict) or set(settings) - allowed:
            raise ValueError("Check the lab switch routing instance settings.")
        prefixes = StaticRoutes.read(settings).exclusions() | AggregateRoutes.read(settings).exclusions()
        prefixes.update(prefix for _, prefix in VrfLoopbacks.read(settings).entries)
        return prefixes


class ServerRanges:
    """Project only literal DNS and NTP hosts from private lab settings."""

    @staticmethod
    def collect(record: Mapping[str, object]) -> set[str]:
        """Do not interpret unrelated site settings as template fields."""
        servers = {key: record[key] for key in TemplateServers.SERVERS if key in record}
        return TemplateServers.read(servers).exclusions()

    @staticmethod
    def interface(settings: Mapping[str, object]) -> set[str]:
        """Reserve management DNS hosts even when they override the global list."""
        if "dns" not in settings:
            return set()
        return TemplateServers.read({"dns_servers": settings["dns"]}).exclusions()


class ManagementRanges:
    """Protect management and named network interfaces from reuse in the lab."""

    @classmethod
    def collect(cls, device: Mapping[str, object]) -> set[str]:
        """Keep in-band, out-of-band, and second-node assignments separate."""
        kind = device.get("type")
        prefixes = NamedInterfaces.collect(device) | ServerRanges.collect(device)
        if kind == "gateway" and "dhcpd_config" in device:
            relays = TemplateServers.relay_settings(device["dhcpd_config"])
            prefixes.update(relays.exclusions())
        for field in ("ip_config", "oob_ip_config"):
            if field not in device:
                continue
            allowed = ("ap", "switch") if field == "ip_config" else ("switch", "gateway")
            settings = device[field]
            if kind not in allowed or not isinstance(settings, dict):
                raise ValueError("Check the device management interface.")
            prefixes.update(InterfaceRanges.collect(settings, ipv6=kind == "ap"))
            if "node1" in settings:
                prefixes.update(cls.second_node(kind, settings["node1"]))
        return prefixes

    @staticmethod
    def second_node(kind: object, node: object) -> set[str]:
        """Only a gateway can supply a second out-of-band management interface."""
        if kind != "gateway" or not isinstance(node, dict) or "node1" in node:
            raise ValueError("Check the second gateway management interface.")
        return InterfaceRanges.collect(node, ipv6=False)


class NamedInterfaces:
    """Check additional switch and gateway networks before releasing any lab ranges."""

    FIELDS = {"ip", "ip6", "type", "type6", "netmask", "netmask6"}

    @classmethod
    def collect(cls, device: Mapping[str, object]) -> set[str]:
        """Reject a misplaced map even if it contains no entries."""
        prefixes: set[str] = set()
        for field, kind in (("other_ip_configs", "switch"), ("ip_configs", "gateway")):
            if field not in device:
                continue
            interfaces = device[field]
            if device.get("type") != kind or not isinstance(interfaces, dict) or len(interfaces) > 256:
                raise ValueError("Check the lab network interface map.")
            for name, settings in interfaces.items():
                if not NetworkReferenceNames.label(name) or not isinstance(settings, dict):
                    raise ValueError("Check the lab network interface.")
                prefixes.update(cls.ranges(settings, kind))
        return prefixes

    @classmethod
    def ranges(cls, settings: dict[str, object], kind: str) -> set[str]:
        """Never invent a missing static mask from an interface name."""
        option = "evpn_anycast" if kind == "switch" else "secondary_ips"
        if settings.keys() - cls.FIELDS - {option}:
            raise ValueError("Unsupported lab network interface settings.")
        if not isinstance(settings.get("evpn_anycast", False), bool):
            raise ValueError("Check the switch anycast setting.")
        prefixes = InterfaceRanges.collect(settings, ipv6=True)
        if "secondary_ips" in settings:
            secondary = SecondaryAddresses.read(settings["secondary_ips"])
            prefixes.update(map(str, secondary.networks()))
        return prefixes


class InterfaceRanges:
    """Validate both address families consistently for each documented interface."""

    @classmethod
    def collect(cls, settings: dict[str, object], *, ipv6: bool) -> set[str]:
        """Reject IPv6 evidence on an interface without a documented IPv6 field."""
        prefixes = cls._family(settings, "") | ServerRanges.interface(settings)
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
