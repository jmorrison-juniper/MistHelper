"""Prepare an incomplete network preview without authorizing destination writes."""

from __future__ import annotations

import ipaddress
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Literal

from src.interfaces.campus_clone.planning.routing.schema import NetworkAccessFields, NetworkReferenceNames

LOGGER = logging.getLogger(__name__)


class NetworkPreviewError(ValueError):
    """Report an invalid or unsupported network preview."""


@dataclass(frozen=True)
class NetworkPreview:
    """Hold a partial network preview that cannot authorize a write."""

    network: dict[str, object] = field(repr=False)
    complete: Literal[False] = field(default=False, init=False)
    write_authorized: Literal[False] = field(default=False, init=False)


class NetworkFields:
    """Validate the supported network fields before any address translation."""

    @classmethod
    def validate(cls, source: object) -> dict[str, object]:
        """Reject unknown fields and address relationships that cannot be translated."""
        allowed = {
            "name",
            "vlan_id",
            "subnet",
            "gateway",
            "subnet6",
            "gateway6",
            "isolation",
            "disallow_mist_services",
            "routed_for_networks",
            "internal_access",
            "internet_access",
        }
        if not isinstance(source, dict) or set(source) - allowed:
            raise NetworkPreviewError("The network contains unsupported fields")
        cls._identity(source)
        cls._booleans(source)
        result = dict(source)
        for key in ("internal_access", "internet_access"):
            if key in source:
                result[key] = source[key].copy()
        if "routed_for_networks" in source:
            references = source["routed_for_networks"]
            if not isinstance(references, list) or not NetworkReferenceNames.network_labels(references):
                raise NetworkPreviewError("The network routing references are invalid")
            result["routed_for_networks"] = references.copy()
        for subnet, gateway, version in (("subnet", "gateway", 4), ("subnet6", "gateway6", 6)):
            cls._family(source, (subnet, gateway, version))
        return result

    @staticmethod
    def _identity(source: dict[str, object]) -> None:
        """Require a printable name and an explicit numeric VLAN when supplied."""
        name = source.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > 256 or not name.isprintable():
            raise NetworkPreviewError("The network name is invalid")
        if "{{" in name or "}}" in name:
            raise NetworkPreviewError("The network name is invalid")
        if "vlan_id" in source:
            NetworkFields._require_vlan(source["vlan_id"])

    @staticmethod
    def _require_vlan(vlan: object) -> None:
        """Reject Boolean values because Python treats True as the integer one."""
        if not isinstance(vlan, int) or isinstance(vlan, bool) or not 1 <= vlan <= 4094:
            raise NetworkPreviewError("The network VLAN is invalid or unresolved")

    @staticmethod
    def _booleans(source: dict[str, object]) -> None:
        """Require explicit Boolean network settings without adding defaults."""
        for key in ("isolation", "disallow_mist_services"):
            if key in source and not isinstance(source[key], bool):
                raise NetworkPreviewError("The network Boolean setting is invalid")
        if not NetworkAccessFields.valid(source):
            raise NetworkPreviewError("The network access settings are invalid or unsupported")

    @classmethod
    def _family(cls, source: dict[str, object], family: tuple[str, str, int]) -> None:
        """Require each gateway to have a matching explicit source subnet."""
        subnet, gateway, version = family
        if gateway in source and subnet not in source:
            raise NetworkPreviewError("The network gateway has no explicit subnet")
        if subnet in source:
            prefix = cls.network(source[subnet], version)
            if gateway in source and cls.address(source[gateway], version) not in prefix:
                raise NetworkPreviewError("The network gateway is outside its subnet")

    @staticmethod
    def network(value: object, version: int) -> ipaddress.IPv4Network | ipaddress.IPv6Network:
        """Require a canonical prefix of the expected address family."""
        parsed = None
        if isinstance(value, str) and "%" not in value:
            try:
                parsed = ipaddress.ip_network(value, strict=True)
            except ValueError:
                parsed = None
        if parsed is None or parsed.version != version or str(parsed) != value:
            raise NetworkPreviewError("The network subnet is invalid")
        return parsed

    @staticmethod
    def address(value: object, version: int) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
        """Require a canonical gateway of the expected address family."""
        parsed = None
        if isinstance(value, str) and "%" not in value:
            try:
                parsed = ipaddress.ip_address(value)
            except ValueError:
                parsed = None
        if parsed is None or parsed.version != version or str(parsed) != value:
            raise NetworkPreviewError("The network gateway is invalid")
        return parsed


@dataclass(frozen=True, slots=True, repr=False)
class StaticRoutes:
    """Retain only explicit destination prefixes and one next hop per route."""

    FAMILIES = {"extra_routes": 4, "extra_routes6": 6}
    tables: tuple[tuple[str, tuple[tuple[str, str], ...]], ...]

    @classmethod
    def read(cls, record: Mapping[str, object]) -> StaticRoutes:
        """Preserve the difference between an absent route map and an explicit empty map."""
        tables = []
        for key, version in cls.FAMILIES.items():
            if key not in record:
                continue
            routes = record[key]
            if not isinstance(routes, dict) or len(routes) > 256:
                raise ValueError("Check the static route map and its size.")
            entries = []
            for prefix, options in routes.items():
                if not isinstance(options, dict) or set(options) != {"via"}:
                    raise ValueError("Each static route requires only one explicit next hop.")
                destination = NetworkFields.network(prefix, version)
                via = NetworkFields.address(options["via"], version)
                entries.append((str(destination), str(via)))
            tables.append((key, tuple(entries)))
        return cls(tuple(tables))

    def exclusions(self) -> set[str]:
        """Protect specific lab destinations and every next hop, including the default gateway."""
        prefixes = set()
        for key, routes in self.tables:
            length = 32 if self.FAMILIES[key] == 4 else 128
            for destination, via in routes:
                if ipaddress.ip_network(destination).prefixlen:
                    prefixes.add(destination)
                prefixes.add(f"{via}/{length}")
        return prefixes

    def translate(self, subnet: Callable[[str], str], host: Callable[[str], str]) -> dict[str, object]:
        """Keep a default selector but never copy its production next hop."""
        LOGGER.info("Translating %d static route maps.", len(self.tables))
        result: dict[str, object] = {}
        for key, routes in self.tables:
            translated: dict[str, dict[str, str]] = {}
            for destination, via in routes:
                target = self._destination(destination, subnet)
                next_hop = NetworkPreviewPlanner.translate_value(host, via)
                if target in translated or next_hop == via:
                    raise ValueError("Check the static route destination and next hop mapping.")
                translated[target] = {"via": str(NetworkFields.address(next_hop, self.FAMILIES[key]))}
            result[key] = translated
        LOGGER.debug("Translated %d static route maps.", len(result))
        return result

    @staticmethod
    def _destination(prefix: str, subnet: Callable[[str], str]) -> str:
        """A default route selects all destinations and does not claim the entire address family."""
        source = ipaddress.ip_network(prefix)
        if not source.prefixlen:
            return prefix
        value = NetworkPreviewPlanner.translate_value(subnet, prefix)
        target = NetworkFields.network(value, source.version)
        if target.prefixlen != source.prefixlen or source.overlaps(target):
            raise ValueError("Check the static route destination mapping.")
        return value


class NetworkPreviewPlanner:
    """Translate the explicitly supported network and gateway fields."""

    def preview(
        self, source: object, translate_subnet: Callable[[str], str], translate_address: Callable[[str], str]
    ) -> NetworkPreview:
        """Validate all source fields before preparing a partial network preview."""
        if not callable(translate_subnet) or not callable(translate_address):
            raise NetworkPreviewError("The network translators are invalid")
        LOGGER.info("Validating a network for a read-only preview")
        network = NetworkFields.validate(source)
        LOGGER.debug("Validated the supported network fields")
        LOGGER.info("Translating the network for a read-only preview")
        for subnet, gateway, version in (("subnet", "gateway", 4), ("subnet6", "gateway6", 6)):
            self._convert_family(network, (subnet, gateway, version), (translate_subnet, translate_address))
        LOGGER.debug("Prepared an incomplete network preview")
        return NetworkPreview(network)

    @classmethod
    def _convert_family(
        cls,
        network: dict[str, object],
        family: tuple[str, str, int],
        translators: tuple[Callable[[str], str], Callable[[str], str]],
    ) -> None:
        """Translate one family and preserve the gateway offset in its subnet."""
        subnet_key, gateway_key, version = family
        if subnet_key not in network:
            return
        source = NetworkFields.network(network[subnet_key], version)
        destination = NetworkFields.network(cls.translate_value(translators[0], str(source)), version)
        if source.prefixlen != destination.prefixlen or source.overlaps(destination):
            raise NetworkPreviewError("The network subnet translation is not disjoint or changes size")
        if gateway_key in network:
            original = NetworkFields.address(network[gateway_key], version)
            translated = NetworkFields.address(cls.translate_value(translators[1], str(original)), version)
            cls._gateway_relationship(source, destination, original, translated)
            network[gateway_key] = str(translated)
        network[subnet_key] = str(destination)

    @staticmethod
    def translate_value(translator: Callable[[str], str], value: str) -> str:
        """Discard private translator error details before reporting a failure."""
        result = None
        try:
            result = translator(value)
        except ValueError:
            result = None
        if result is None:
            LOGGER.error("The network address translation failed")
            raise NetworkPreviewError("The network address translation failed")
        return result

    @staticmethod
    def _gateway_relationship(
        source: ipaddress.IPv4Network | ipaddress.IPv6Network,
        destination: ipaddress.IPv4Network | ipaddress.IPv6Network,
        original: ipaddress.IPv4Address | ipaddress.IPv6Address,
        translated: ipaddress.IPv4Address | ipaddress.IPv6Address,
    ) -> None:
        """Require the translated gateway to keep its offset inside the translated subnet."""
        if translated not in destination or int(original) - int(source.network_address) != (
            int(translated) - int(destination.network_address)
        ):
            raise NetworkPreviewError("The network gateway translation changes its subnet relationship")
