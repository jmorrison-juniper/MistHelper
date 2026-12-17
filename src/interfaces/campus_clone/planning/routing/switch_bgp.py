"""Prepare an incomplete switch BGP preview without performing a Mist write."""

from __future__ import annotations

import ipaddress
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

LOGGER = logging.getLogger(__name__)


class SwitchBgpError(ValueError):
    """Report an unsupported BGP preview without disclosing configuration values."""


@dataclass(frozen=True)
class SwitchBgpPreview:
    """Hold an incomplete preview that cannot authorize a destination write."""

    configuration: dict[str, object] = field(repr=False)
    complete: Literal[False] = field(default=False, init=False)
    write_authorized: Literal[False] = field(default=False, init=False)


class SwitchBgpValue:
    """Validate the supported scalar and list values without adding defaults."""

    @classmethod
    def valid(cls, value: object, kind: str) -> bool:
        """Check one supported value against its documented limits."""
        if kind == "labels":
            return cls.labels(value)
        if kind == "label":
            return cls.label(value)
        if kind == "type":
            return value in ("internal", "external")
        if not isinstance(value, int) or isinstance(value, bool):
            return False
        if kind == "hold":
            return value == 0 or 3 <= value <= 65535
        minimum, maximum = {"asn": (1, 4294967294), "bfd": (1, 255000), "ttl": (1, 255)}[kind]
        return minimum <= value <= maximum

    @staticmethod
    def label(value: object) -> bool:
        """Accept only a bounded, printable, unpadded reference name."""
        return (
            isinstance(value, str)
            and 0 < len(value) <= 256
            and value == value.strip()
            and value.isprintable()
            and "{{" not in value
            and "}}" not in value
        )

    @classmethod
    def labels(cls, value: object) -> bool:
        """Accept only a bounded list of valid network names."""
        if not isinstance(value, list) or len(value) > 10000:
            return False
        return all(cls.valid(label, "label") for label in value)


class SwitchBgpSchema:
    """Validate a secret-free subset of the documented Mist switch BGP schema."""

    CONFIG_FIELDS = {
        "type": "type",
        "local_as": "asn",
        "bfd_minimum_interval": "bfd",
        "hold_time": "hold",
        "import_policy": "label",
        "export_policy": "label",
        "networks": "labels",
    }
    NEIGHBOR_FIELDS = {
        "neighbor_as": "asn",
        "hold_time": "hold",
        "import_policy": "label",
        "export_policy": "label",
        "multihop_ttl": "ttl",
    }

    @staticmethod
    def address(value: object) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
        """Accept only canonical, unscoped address text."""
        if not isinstance(value, str) or "%" in value:
            raise SwitchBgpError("Invalid BGP neighbor address.")
        address: ipaddress.IPv4Address | ipaddress.IPv6Address | None
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            address = None
        if address is None or str(address) != value:
            raise SwitchBgpError("Invalid BGP neighbor address.")
        return address

    @classmethod
    def fields(cls, data: object, allowed: dict[str, str], required: set[str]) -> dict[str, object]:
        """Copy validated scalar fields and explicitly supported lists."""
        if not isinstance(data, dict) or not all(isinstance(key, str) for key in data):
            raise SwitchBgpError("Invalid BGP configuration.")
        if set(data) - allowed.keys() or not required.issubset(data):
            raise SwitchBgpError("Unsupported or missing BGP field.")
        result: dict[str, object] = {}
        for key, value in data.items():
            kind = allowed[key]
            if not SwitchBgpValue.valid(value, kind):
                raise SwitchBgpError("Invalid BGP field.")
            if isinstance(value, list):
                result[key] = value.copy()
            else:
                result[key] = value
        return result

    @classmethod
    def validate(cls, raw: object) -> tuple[dict[str, object], dict[str, dict[str, object]] | None]:
        """Validate all source fields before any address translation begins."""
        if not isinstance(raw, dict):
            raise SwitchBgpError("Invalid BGP configuration.")
        config = cls.fields(
            {key: value for key, value in raw.items() if key != "neighbors"}, cls.CONFIG_FIELDS, {"type", "local_as"}
        )
        neighbors = cls.neighbors(raw["neighbors"], config) if "neighbors" in raw else None
        return config, neighbors

    @classmethod
    def neighbors(cls, raw: object, config: dict[str, object]) -> dict[str, dict[str, object]]:
        """Validate addresses, neighbor settings, and the session AS relationship."""
        if not isinstance(raw, dict) or len(raw) > 10000:
            raise SwitchBgpError("Invalid BGP neighbors.")
        result: dict[str, dict[str, object]] = {}
        for address, settings in raw.items():
            cls.address(address)
            neighbor = cls.fields(settings, cls.NEIGHBOR_FIELDS, {"neighbor_as"})
            if (config["type"] == "internal") != (config["local_as"] == neighbor["neighbor_as"]):
                raise SwitchBgpError("BGP neighbor AS does not match the session type.")
            result[address] = neighbor
        return result


class SwitchBgpPlanner:
    """Translate validated BGP neighbor addresses in an incomplete preview."""

    @staticmethod
    def translate(neighbors: dict[str, dict[str, object]], translate: Callable[[str], str]) -> dict[str, object]:
        """Reject failed, colliding, unchanged, and cross-family translations."""
        result: dict[str, object] = {}
        for source, settings in neighbors.items():
            destination: str | None
            try:
                destination = translate(source)
            except ValueError:
                destination = None
            if destination is None:
                LOGGER.error("A BGP neighbor address translation failed.")
                raise SwitchBgpError("A BGP neighbor address translation failed.")
            if SwitchBgpSchema.address(destination).version != SwitchBgpSchema.address(source).version:
                raise SwitchBgpError("A BGP neighbor address translation changes the address family.")
            if destination in neighbors or destination in result:
                raise SwitchBgpError("A BGP neighbor address translation conflicts with another address.")
            result[destination] = settings
        return result

    def preview(self, source: object, translate: Callable[[str], str]) -> SwitchBgpPreview:
        """Return a preview without asserting evidence, permissions, or destination safety."""
        LOGGER.info("Validating switch BGP settings for a read-only preview.")
        config, neighbors = SwitchBgpSchema.validate(source)
        LOGGER.debug("Validated the supported switch BGP settings.")
        LOGGER.info("Preparing the switch BGP preview.")
        if neighbors is not None:
            config["neighbors"] = self.translate(neighbors, translate)
        LOGGER.debug("Prepared an incomplete switch BGP preview.")
        return SwitchBgpPreview(config)
