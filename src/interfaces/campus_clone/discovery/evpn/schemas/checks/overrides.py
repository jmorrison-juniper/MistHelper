"""Keep address and port evidence separate for each private EVPN override."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Self

from src.interfaces.campus_clone.discovery.site.devices.rules.management import NamedInterfaces
from src.interfaces.campus_clone.domain.plan.source import SourceEvidence
from src.interfaces.campus_clone.planning.composition.templates import TemplateFields, TemplateSubnets
from src.interfaces.campus_clone.planning.routing.network import NetworkFields

from ..foundation.errors import EvpnDiscoveryError
from .mac import MacRules
from .switch import SwitchFieldRules

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class PortProjection:
    """Use the same literal port rules for device, member, and topology settings."""

    state: str
    records: tuple[tuple[str, str, int | None, bool | None], ...] = ()

    @classmethod
    def read(cls, device: dict[str, object]) -> Self:
        """Never treat an unverified selector as evidence that a switch has no fabric ports."""
        if "port_config" not in device:
            return cls("unavailable")
        ports = device["port_config"]
        LOGGER.info("Checking fabric port roles.")
        if not isinstance(ports, dict) or len(ports) > 256:
            LOGGER.debug("Unsupported port map.")
            return cls("unsupported")
        records = []
        for selector, row in ports.items():
            if not cls._supported(selector, row):
                LOGGER.debug("A port role cannot be compared.")
                return cls("unsupported")
            usage = row["usage"]
            if row.get("aggregated") or usage in ("evpn_uplink", "evpn_downlink"):
                records.append((selector, usage, row.get("ae_idx"), row.get("esilag")))
        LOGGER.debug("Found %d fabric port roles.", len(records))
        return cls("reported", tuple(sorted(records)))

    @staticmethod
    def _supported(selector: object, row: object) -> bool:
        """Exclude ranges, dynamic selection, and ambiguous aggregate settings."""
        if not isinstance(selector, str) or not re.fullmatch(
            r"(?:ge|xe|et)-[0-9]{1,3}/[0-9]{1,3}/[0-9]{1,3}", selector
        ):
            return False
        if not isinstance(row, dict) or "error" in row or row.get("dynamic_usage") is not None:
            return False
        usage = row.get("usage")
        if not isinstance(usage, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", usage):
            return False
        return PortProjection._aggregate(row, usage)

    @staticmethod
    def _aggregate(row: dict[str, object], usage: str) -> bool:
        """Require an explicit aggregate index before comparing aggregate membership."""
        if any(not isinstance(row[key], bool) for key in ("aggregated", "esilag") if key in row):
            return False
        if not row.get("aggregated"):
            return "ae_idx" not in row and not row.get("esilag")
        index = row.get("ae_idx")
        return (
            isinstance(index, int)
            and not isinstance(index, bool)
            and index >= 0
            and usage not in ("evpn_uplink", "evpn_downlink")
        )


class OverrideFields:
    """Limit the stored evidence to scalar address fields and verified local networks."""

    NETWORK = {"vlan_id", "subnet", "subnet6", "gateway", "gateway6"}
    INTERFACE = NamedInterfaces.FIELDS | {"evpn_anycast"}

    @classmethod
    def project(cls, row: object, networks: bool) -> dict[str, object]:
        """Reject unknown interface controls instead of silently translating partial settings."""
        if not isinstance(row, dict) or "error" in row or (not networks and row.keys() - cls.INTERFACE):
            raise EvpnDiscoveryError("Invalid EVPN override settings.")
        allowed = cls.NETWORK if networks else cls.INTERFACE
        fields = {key: row[key] for key in allowed if key in row}
        if any(not isinstance(item, (str, int)) for item in fields.values()):
            raise EvpnDiscoveryError("Invalid EVPN override field.")
        return fields

    @staticmethod
    def protect(settings: dict[str, object], network: dict[str, object]) -> set[str]:
        """Use a missing mask only when the same override verifies the local subnet and host."""
        for suffix, version in (("", 4), ("6", 6)):
            host, mask = "ip" + suffix, "netmask" + suffix
            if host in settings and mask not in settings:
                prefix = NetworkFields.network(network.get("subnet" + suffix), version)
                if NetworkFields.address(settings[host], version) not in prefix:
                    raise EvpnDiscoveryError("The override address differs from its network.")
                settings[mask] = str(prefix.prefixlen)
        return NamedInterfaces.ranges(settings, "switch")


@dataclass(frozen=True, slots=True, repr=False)
class SwitchOverride:
    """Bind each immutable address map to its actual member and source."""

    mac: str
    origin: str
    evidence: bytes
    ports: PortProjection
    port_fingerprint: str | None

    @classmethod
    def read(cls, body: Mapping[str, object], members: tuple[str, ...]) -> tuple[SwitchOverride, ...]:
        """Reject ambiguous overrides even when the switch has no matching device."""
        LOGGER.info("Checking EVPN switch overrides.")
        rows, keyed = body["switches"], body.get("switch_configs", {})
        if not isinstance(rows, list) or not isinstance(keyed, dict) or len(keyed) > len(members):
            raise EvpnDiscoveryError("Invalid EVPN switch overrides.")
        settings = [
            cls.project(mac, "member", row["config"]) for mac, row in zip(members, rows, strict=True) if "config" in row
        ]
        available = set(members)
        for key, value in keyed.items():
            mac = MacRules.require_mac("override", key)
            if mac not in available:
                raise EvpnDiscoveryError("Unknown or repeated EVPN override member.")
            available.remove(mac)
            settings.append(cls.project(mac, "topology", value))
        LOGGER.debug("Checked %d EVPN switch overrides.", len(settings))
        return tuple(settings)

    @classmethod
    def project(cls, mac: str, origin: str, value: object) -> SwitchOverride:
        """Keep port data out of address evidence and bind even unsupported maps to the review."""
        if not isinstance(value, dict) or "error" in value:
            raise EvpnDiscoveryError("Incomplete EVPN switch override.")
        fields: dict[str, object] = {}
        if "router_id" in value:
            fields["router_id"] = SwitchFieldRules.address(value["router_id"], router=True)
        for key in ("networks", "other_ip_configs"):
            if key in value:
                fields[key] = cls._records(value[key], key == "networks")
        fingerprint = None
        if "port_config" in value:
            fingerprint = SourceEvidence.fingerprint({"ok": True, "ports": value["port_config"]})
        evidence = json.dumps(fields, sort_keys=True, allow_nan=False).encode("ascii")
        return cls(mac, origin, evidence, PortProjection.read(value), fingerprint)

    @staticmethod
    def _records(value: object, networks: bool) -> dict[str, object]:
        """Keep only supported scalar settings. Never remove an unknown interface option silently."""
        if not isinstance(value, dict) or len(value) > 256:
            raise EvpnDiscoveryError("Invalid EVPN override map.")
        return {name: OverrideFields.project(row, networks) for name, row in TemplateFields.named(value).items()}

    def protected_prefixes(self) -> set[str]:
        """Protect each reported range independently of the switch inventory."""
        settings = json.loads(self.evidence)
        networks = TemplateFields.networks(settings, switch=True)
        prefixes = set(map(str, TemplateSubnets.network_ranges(networks)))
        if "router_id" in settings:
            prefixes.add(f"{settings['router_id']}/32")
        for name, interface in settings.get("other_ip_configs", {}).items():
            prefixes.update(OverrideFields.protect(interface, settings.get("networks", {}).get(name, {})))
        return prefixes
