"""Keep explicit gateway relay targets separate from DHCP leases and local server settings."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address

LOGGER = logging.getLogger(__name__)
type Host = IPv4Address | IPv6Address
type AddressReader = Callable[[object, int], Host]


@dataclass(frozen=True, slots=True, repr=False)
class RelayNetwork:
    """Preserve explicit relay modes and ordered hosts for one network."""

    name: str
    ipv4: tuple[Host, ...]
    ipv6: tuple[Host, ...]
    override: bool | None

    @staticmethod
    def _hosts(record: dict[str, object], version: int, parse: AddressReader) -> tuple[Host, ...]:
        """Reject missing modes because the Mist IPv4 default starts a local server."""
        mode, key = ("type", "servers") if version == 4 else ("type6", "serversv6")
        if record.get(mode) == "none" and key not in record:
            return ()
        values = record.get(key)
        if record.get(mode) != "relay" or not isinstance(values, list) or not 1 <= len(values) <= 32:
            raise ValueError("Specify the DHCP mode and its matching relay servers.")
        hosts = tuple(parse(value, version) for value in values)
        if len(set(hosts)) != len(hosts):
            raise ValueError("A DHCP relay server occurs twice.")
        return hosts

    @classmethod
    def read(cls, name: str, raw: object, parse: AddressReader) -> RelayNetwork:
        """Allow the option 54 override only on an explicit IPv4 relay."""
        allowed = {"type", "type6", "servers", "serversv6", "server_id_override"}
        if not isinstance(raw, dict) or raw.keys() - allowed:
            raise ValueError("Unsupported gateway DHCP settings.")
        ipv4 = cls._hosts(raw, 4, parse)
        ipv6 = cls._hosts(raw, 6, parse)
        if not ipv4 and not ipv6:
            raise ValueError("Specify at least one DHCP relay family.")
        override = None
        if "server_id_override" in raw:
            override = raw["server_id_override"]
            if not ipv4 or not isinstance(override, bool):
                raise ValueError("Check the IPv4 relay server identifier override.")
        return cls(name, ipv4, ipv6, override)

    def translate(self, translate: Callable[[Host], str]) -> dict[str, object]:
        """Build fresh lists without adding an omitted override or a disabled server list."""
        result: dict[str, object] = {
            "type": "relay" if self.ipv4 else "none",
            "type6": "relay" if self.ipv6 else "none",
        }
        if self.ipv4:
            result["servers"] = list(map(translate, self.ipv4))
        if self.ipv6:
            result["serversv6"] = list(map(translate, self.ipv6))
        if self.override is not None:
            result["server_id_override"] = self.override
        return result


@dataclass(frozen=True, slots=True, repr=False)
class GatewayRelays:
    """Protect every upstream host even if the gateway disables DHCP globally."""

    enabled: bool
    entries: tuple[RelayNetwork, ...]

    @classmethod
    def read(cls, raw: object, parse: AddressReader, valid_names: Callable[[object], bool]) -> GatewayRelays:
        """Reject unknown network keys and never insert the global enable default."""
        if not isinstance(raw, dict) or not 2 <= len(raw) <= 257 or not isinstance(raw.get("enabled"), bool):
            raise ValueError("Supply the DHCP enable flag and named relay networks.")
        names = [name for name in raw if name != "enabled"]
        if not valid_names(names):
            raise ValueError("Check the DHCP relay network names.")
        LOGGER.info("Checking %d gateway DHCP relay networks.", len(names))
        entries = tuple(RelayNetwork.read(name, raw[name], parse) for name in names)
        LOGGER.debug("Checked %d gateway DHCP relay networks.", len(entries))
        return cls(raw["enabled"], entries)

    def exclusions(self) -> set[str]:
        """Reserve only host routes, not an inferred upstream subnet."""
        return {f"{host}/{host.max_prefixlen}" for item in self.entries for host in (*item.ipv4, *item.ipv6)}

    def translate(self, translate: Callable[[Host], str]) -> dict[str, object]:
        """Require every upstream host to use the reviewed translation."""
        result: dict[str, object] = {"enabled": self.enabled}
        result.update((item.name, item.translate(translate)) for item in self.entries)
        return result
