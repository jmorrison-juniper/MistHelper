"""Prepare an incomplete network preview without authorizing destination writes."""

from __future__ import annotations

import ipaddress
import logging
from collections.abc import Callable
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
        destination = NetworkFields.network(cls._translate(translators[0], str(source)), version)
        if source.prefixlen != destination.prefixlen or source.overlaps(destination):
            raise NetworkPreviewError("The network subnet translation is not disjoint or changes size")
        if gateway_key in network:
            original = NetworkFields.address(network[gateway_key], version)
            translated = NetworkFields.address(cls._translate(translators[1], str(original)), version)
            cls._gateway_relationship(source, destination, original, translated)
            network[gateway_key] = str(translated)
        network[subnet_key] = str(destination)

    @staticmethod
    def _translate(translator: Callable[[str], str], value: str) -> str:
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
