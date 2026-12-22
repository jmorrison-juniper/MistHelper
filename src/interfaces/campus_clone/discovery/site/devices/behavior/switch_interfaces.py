"""Project only selected switch addresses and translate them through verified fabric networks."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from ipaddress import IPv4Network, IPv6Network

from src.interfaces.campus_clone.domain.addressing.address_translation import AddressTranslation
from src.interfaces.campus_clone.planning.composition.names import TemplateNames
from src.interfaces.campus_clone.planning.composition.services import NamedRecords
from src.interfaces.campus_clone.planning.routing.network import NetworkFields
from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class SwitchAddress:
    """Keep a single static host with its exact VLAN and optional switch settings."""

    name: str
    vlan: int
    subnet: str
    settings: str

    @classmethod
    def read(cls, row: object) -> SwitchAddress:
        """Validate the reduced worker record again before the client uses it."""
        if not isinstance(row, dict) or row.keys() != {"name", "vlan_id", "subnet", "settings"}:
            raise ValueError("Invalid switch interface fields.")
        name, vlan, settings = row["name"], row["vlan_id"], row["settings"]
        if not NetworkReferenceNames.network_labels([name]) or not isinstance(settings, dict):
            raise ValueError("Check the switch network name and settings.")
        NetworkFields.validate({"name": name, "vlan_id": vlan})
        cls._static(settings, row["subnet"])
        return cls(name, vlan, row["subnet"], json.dumps(settings, sort_keys=True))

    @staticmethod
    def _static(settings: dict[str, object], subnet: object) -> None:
        """Resolve an omitted mask only from the explicit device network."""
        suffix = "6" if "ip6" in settings else ""
        mode, host, mask = "type" + suffix, "ip" + suffix, "netmask" + suffix
        if settings.keys() - {mode, host, mask, "evpn_anycast"} or settings.get(mode) != "static":
            raise ValueError("Use one explicit static address family per switch interface.")
        if not isinstance(settings.get("evpn_anycast", False), bool):
            raise ValueError("Check the switch anycast setting.")
        version = 6 if suffix else 4
        prefix = NetworkFields.network(subnet, version)
        if NetworkFields.address(settings.get(host), version) not in prefix:
            raise ValueError("The switch address differs from its network.")
        if mask in settings:
            SwitchAddress._mask(settings[mask], prefix)

    @staticmethod
    def _mask(value: object, prefix: IPv4Network | IPv6Network) -> None:
        """Reject an explicit mask that conflicts with the local switch network."""
        masks = {str(prefix.prefixlen), f"/{prefix.prefixlen}"}
        if prefix.version == 4:
            masks.add(str(prefix.netmask))
        if not isinstance(value, str) or value not in masks:
            raise ValueError("The switch mask differs from its network.")

    def record(self) -> dict[str, object]:
        """Release only the validated fields, not the original device or network record."""
        return {"name": self.name, "vlan_id": self.vlan, "subnet": self.subnet, "settings": json.loads(self.settings)}

    def translated(self, network: dict[str, object], prefixes: dict[str, str]) -> dict[str, object]:
        """Require the named reachable network to match both the VLAN and the full mapped subnet."""
        settings: dict[str, object] = json.loads(self.settings)
        suffix = "6" if "ip6" in settings else ""
        target = prefixes.get(self.subnet)
        if not target or network.get("vlan_id") != self.vlan or network.get("subnet" + suffix) != target:
            raise ValueError("The switch VLAN or subnet differs from the fabric network.")
        key = "ip" + suffix
        settings[key] = AddressTranslation(self.subnet, target).translate_address(str(settings[key]))
        return settings


class SwitchProjection:
    """Keep selected device evidence private until every inventory page passes."""

    def __init__(self, identifiers: tuple[str, ...]) -> None:
        """Bind the projection to the original selection."""
        self._selected = frozenset(identifiers)
        self._rows: dict[str, list[dict[str, object]] | None] = {}

    def capture(self, identifier: str, entry: dict[str, object], organization: str) -> None:
        """A verified site alone cannot substitute for a selected switch owner."""
        if identifier not in self._selected:
            return
        if entry.get("org_id") != organization or entry.get("type") != "switch":
            raise ValueError("Check the selected switch owner and type.")
        if "other_ip_configs" not in entry:
            self._rows[identifier] = None
            return
        interfaces = self._named(entry["other_ip_configs"])
        networks = self._named(entry.get("networks", {}))
        self._rows[identifier] = [
            self._record(name, interfaces[name], networks.get(name)) for name in sorted(interfaces)
        ]

    @staticmethod
    def _named(value: object) -> dict[str, object]:
        """Reject ambiguous device references before selecting a network."""
        if not isinstance(value, dict) or len(value) > 256 or not NetworkReferenceNames.network_labels(list(value)):
            raise ValueError("Check the switch interface and network maps.")
        if len({TemplateNames.key(name) for name in value}) != len(value):
            raise ValueError("Ambiguous switch network names.")
        return value

    @staticmethod
    def _record(name: str, settings: object, network: object) -> dict[str, object]:
        """Discard unrelated network properties before the reply leaves the worker."""
        if not isinstance(network, dict) or not isinstance(settings, dict):
            raise ValueError("The switch interface has no verified local network.")
        subnet = network.get("subnet6" if "ip6" in settings else "subnet")
        row = {"name": name, "vlan_id": network.get("vlan_id"), "subnet": subnet, "settings": settings}
        return SwitchAddress.read(row).record()

    def verified(self, rows: object) -> dict[str, list[dict[str, object]] | None]:
        """Release settings only for verified members of the same source topology."""
        if self._rows.keys() != self._selected:
            raise ValueError("The selected switch inventory changed.")
        if not isinstance(rows, list):
            raise ValueError("Missing switch membership evidence.")
        members = [row for row in rows if row["id"] in self._selected and row["role"] not in (None, "none")]
        if len(members) != len(self._selected) or len({row["topology_id"] for row in members}) != 1:
            raise ValueError("Select switches from one verified topology.")
        SwitchInterfaces.parse(self._rows, tuple(self._selected))
        return self._rows


@dataclass(frozen=True, slots=True, repr=False)
class SwitchInterfaces:
    """Keep absent and explicitly empty maps distinct across review and preflight."""

    devices: tuple[tuple[str, tuple[SwitchAddress, ...] | None], ...]

    @classmethod
    def parse(cls, raw: object, selected: tuple[str, ...]) -> SwitchInterfaces:
        """Reject unrelated records and missing switches in a private reply."""
        if not isinstance(raw, dict) or raw.keys() != set(selected) or len(raw) != len(selected):
            raise ValueError("The interface report does not match the selected switches.")
        return cls(tuple((identifier, cls._addresses(raw[identifier])) for identifier in selected))

    @staticmethod
    def _addresses(rows: object) -> tuple[SwitchAddress, ...] | None:
        """Do not collapse duplicate interfaces or VLANs into one entry."""
        if rows is None:
            return None
        if not isinstance(rows, list) or len(rows) > 256:
            raise ValueError("Invalid switch interface list.")
        addresses = tuple(SwitchAddress.read(row) for row in rows)
        names = {TemplateNames.key(item.name) for item in addresses}
        if len(names) != len(rows) or len({item.vlan for item in addresses}) != len(rows):
            raise ValueError("Ambiguous switch interfaces.")
        return addresses

    def translate(
        self, networks: list[object], prefixes: dict[str, str]
    ) -> dict[str, dict[str, dict[str, object]] | None]:
        """Translate only against the networks that the selected topology reaches."""
        LOGGER.info("Checking selected switch interfaces against the fabric address map.")
        targets = NamedRecords.index(networks)
        if len({TemplateNames.key(name) for name in targets}) != len(targets):
            raise ValueError("Ambiguous fabric network names.")
        result = {}
        for identifier, addresses in self.devices:
            result[identifier] = (
                None
                if addresses is None
                else {item.name: item.translated(targets.get(item.name, {}), prefixes) for item in addresses}
            )
        LOGGER.debug("Checked interface maps for %d selected switches.", len(result))
        return result
