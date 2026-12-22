"""Keep explicit IPv4 interface prefixes separate from inferred host routes."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from ipaddress import IPv4Interface, IPv4Network

from src.interfaces.campus_clone.domain.addressing.address_translation import AddressTranslation

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class SecondaryAddresses:
    """Preserve host order while allocating each distinct interface subnet once."""

    hosts: tuple[IPv4Interface, ...]

    @classmethod
    def read(cls, values: object) -> SecondaryAddresses:
        """Require explicit CIDRs so a bare address cannot become an implicit host route."""
        if not isinstance(values, list) or len(values) > 256:
            raise ValueError("Check the secondary gateway addresses.")
        hosts = tuple(cls._host(value) for value in values)
        if len({host.ip for host in hosts}) != len(hosts):
            raise ValueError("A gateway interface address occurs twice.")
        return cls(hosts)

    @staticmethod
    def _host(value: object) -> IPv4Interface:
        """Do not expose an invalid source value through the parser exception."""
        host = None
        if isinstance(value, str) and 3 <= len(value) <= 18:
            try:
                host = IPv4Interface(value)
            except ValueError:
                host = None
        if host is None or str(host) != value:
            raise ValueError("Use a canonical IPv4 address and prefix length.")
        return host

    def networks(self) -> set[IPv4Network]:
        """Keep every explicit subnet for lab exclusion or source allocation."""
        return {host.network for host in self.hosts}

    @classmethod
    def optional(cls, settings: dict[str, object], primary: str) -> SecondaryAddresses | None:
        """Keep an empty list distinct from an absent field and reject primary host reuse."""
        if "secondary_ips" not in settings:
            return None
        addresses = cls.read(settings["secondary_ips"])
        if any(str(host.ip) == primary for host in addresses.hosts):
            raise ValueError("A gateway interface address occurs twice.")
        return addresses

    def translate(self, subnet: Callable[[str], str]) -> list[str]:
        """Map the entire subnet before applying each host offset, including on reverse review."""
        LOGGER.info("Checking secondary gateway address mappings.")
        mappings = {block: AddressTranslation(str(block), subnet(str(block))) for block in self.networks()}
        result = [
            f"{mappings[host.network].translate_address(str(host.ip))}/{host.network.prefixlen}" for host in self.hosts
        ]
        LOGGER.debug("Translated %d secondary addresses in %d subnets.", len(result), len(mappings))
        return result
