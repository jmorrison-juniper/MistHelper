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


class _StaticFamilies:
    """Bind each reported host to its own address family before either host enters the review."""

    @staticmethod
    def suffixes(settings: dict[str, object]) -> tuple[str, ...]:
        """Exclude unused network families and reject settings without a matching host."""
        families = tuple(suffix for suffix in ("", "6") if "ip" + suffix in settings)
        allowed = {key + suffix for suffix in families for key in ("type", "ip", "netmask")}
        if not families or settings.keys() - allowed - {"evpn_anycast"}:
            raise ValueError("Check the switch interface settings.")
        if not isinstance(settings.get("evpn_anycast", False), bool):
            raise ValueError("Check the switch anycast setting.")
        return families

    @classmethod
    def checked(cls, row: dict[str, object], settings: dict[str, object]) -> tuple[tuple[str, str], ...]:
        """Require exactly the subnets of the configured hosts in the private reply."""
        families = cls.suffixes(settings)
        fields = {"subnet" + suffix for suffix in families}
        if row.keys() != {"name", "vlan_id", "settings", *fields}:
            raise ValueError("Check the switch interface subnets.")
        return tuple((suffix, cls._static(settings, row["subnet" + suffix], suffix)) for suffix in families)

    @staticmethod
    def _static(settings: dict[str, object], subnet: object, suffix: str) -> str:
        """Resolve an omitted mask only from the explicit device network."""
        mode, host, mask = "type" + suffix, "ip" + suffix, "netmask" + suffix
        if settings.get(mode) != "static":
            raise ValueError("Use explicit static addresses on the switch interface.")
        version = 6 if suffix else 4
        prefix = NetworkFields.network(subnet, version)
        if NetworkFields.address(settings.get(host), version) not in prefix:
            raise ValueError("The switch address differs from its network.")
        if mask in settings:
            _StaticFamilies._mask(settings[mask], prefix)
        return str(prefix)

    @staticmethod
    def _mask(value: object, prefix: IPv4Network | IPv6Network) -> None:
        """Reject an explicit mask that conflicts with the local switch network."""
        masks = {str(prefix.prefixlen), f"/{prefix.prefixlen}"}
        if prefix.version == 4:
            masks.add(str(prefix.netmask))
        if not isinstance(value, str) or value not in masks:
            raise ValueError("The switch mask differs from its network.")


@dataclass(frozen=True, slots=True, repr=False)
class SwitchAddress:
    """Keep the static hosts of one VLAN with their own verified subnets."""

    name: str
    vlan: int
    subnets: tuple[tuple[str, str], ...]
    settings: str

    @classmethod
    def read(cls, row: object) -> SwitchAddress:
        """Validate the reduced worker record again before the client uses it."""
        if not isinstance(row, dict) or not {"name", "vlan_id", "settings"} <= row.keys():
            raise ValueError("Invalid switch interface fields.")
        name, vlan, settings = row["name"], row["vlan_id"], row["settings"]
        if not NetworkReferenceNames.network_labels([name]) or not isinstance(settings, dict):
            raise ValueError("Check the switch network name and settings.")
        NetworkFields.validate({"name": name, "vlan_id": vlan})
        subnets = _StaticFamilies.checked(row, settings)
        return cls(name, vlan, subnets, json.dumps(settings, sort_keys=True))

    def record(self) -> dict[str, object]:
        """Release only the validated fields, not the original device or network record."""
        fields = {"subnet" + suffix: subnet for suffix, subnet in self.subnets}
        return {"name": self.name, "vlan_id": self.vlan, **fields, "settings": json.loads(self.settings)}

    def translated(self, network: dict[str, object], prefixes: dict[str, str]) -> dict[str, object]:
        """Require the named reachable network to match both the VLAN and the full mapped subnet."""
        settings: dict[str, object] = json.loads(self.settings)
        if network.get("vlan_id") != self.vlan:
            raise ValueError("The switch VLAN or subnet differs from the fabric network.")
        for suffix, subnet in self.subnets:
            target = prefixes.get(subnet)
            if not target or network.get("subnet" + suffix) != target:
                raise ValueError("The switch VLAN or subnet differs from the fabric network.")
            key = "ip" + suffix
            settings[key] = AddressTranslation(subnet, target).translate_address(str(settings[key]))
        return settings


class InterfaceEvidence:
    """Resolve selected interface settings without assuming a precedence between Mist records."""

    def __init__(self) -> None:
        """Keep each reported network map for independent comparison."""
        self.origins: list[str] = []
        self._networks: list[dict[str, object]] = []
        self._interfaces: dict[str, object] | None = None

    def include(self, origin: str, entry: dict[str, object]) -> None:
        """An explicit empty map contradicts any nonempty map."""
        if "networks" in entry:
            self._networks.append(self._named(entry["networks"]))
        if "other_ip_configs" not in entry:
            return
        fields = self._named(entry["other_ip_configs"])
        if self._interfaces is not None and json.dumps(fields, sort_keys=True) != json.dumps(
            self._interfaces, sort_keys=True
        ):
            raise ValueError("The device and EVPN interface settings differ.")
        self._interfaces = fields
        self.origins.append(origin)

    @staticmethod
    def _named(value: object) -> dict[str, object]:
        """Reject ambiguous device references before selecting a network."""
        if not isinstance(value, dict) or len(value) > 256 or not NetworkReferenceNames.network_labels(list(value)):
            raise ValueError("Check the switch interface and network maps.")
        if len({TemplateNames.key(name) for name in value}) != len(value):
            raise ValueError("Ambiguous switch network names.")
        return value

    def rows(self) -> list[dict[str, object]] | None:
        """Resolve each static host against all explicit definitions of its network."""
        if self._interfaces is None:
            return None
        return [self._record(name, self._interfaces[name]) for name in sorted(self._interfaces)]

    def _record(self, name: str, settings: object) -> dict[str, object]:
        """Require exact names, VLANs, and active subnets in every matching definition."""
        if not isinstance(settings, dict):
            raise ValueError("Invalid switch interface.")
        suffixes = _StaticFamilies.suffixes(settings)
        records = []
        for networks in self._networks:
            for key, network in networks.items():
                if TemplateNames.key(key) != TemplateNames.key(name):
                    continue
                if key != name or not isinstance(network, dict):
                    raise ValueError("Ambiguous switch network.")
                fields = {"subnet" + suffix: network.get("subnet" + suffix) for suffix in suffixes}
                row = {"name": name, "vlan_id": network.get("vlan_id"), **fields, "settings": settings}
                records.append(SwitchAddress.read(row))
        if len(set(records)) != 1:
            raise ValueError("The switch interface has no unique local network.")
        return records[0].record()


class SwitchProjection:
    """Keep selected device evidence private until every inventory page passes."""

    def __init__(self, identifiers: tuple[str, ...]) -> None:
        """Bind the projection to the original selection."""
        self._selected = frozenset(identifiers)
        self._devices: dict[str, InterfaceEvidence] = {}

    def capture(self, identifier: str, entry: dict[str, object], organization: str) -> None:
        """A verified site alone cannot substitute for a selected switch owner."""
        if identifier not in self._selected:
            return
        if entry.get("org_id") != organization or entry.get("type") != "switch":
            raise ValueError("Check the selected switch owner and type.")
        self._devices[identifier] = InterfaceEvidence()
        self.include(identifier, "device", entry)

    def include(self, identifier: str, origin: str, entry: dict[str, object]) -> None:
        """Exclude unrelated devices even when their topology also contains selected members."""
        if identifier in self._devices:
            self._devices[identifier].include(origin, entry)

    def _membership(self, rows: object) -> None:
        """Require one verified source topology before resolving any interface."""
        if self._devices.keys() != self._selected:
            raise ValueError("The selected switch inventory changed.")
        if not isinstance(rows, list):
            raise ValueError("Missing switch membership evidence.")
        members = [row for row in rows if row["id"] in self._selected and row["role"] not in (None, "none")]
        if len(members) != len(self._selected) or len({row["topology_id"] for row in members}) != 1:
            raise ValueError("Select switches from one verified topology.")

    def verified(self, rows: object) -> dict[str, object]:
        """Release settings only for verified members of the same source topology."""
        LOGGER.info("Checking selected switch interface sources.")
        self._membership(rows)
        report = {
            "interfaces": {key: device.rows() for key, device in self._devices.items()},
            "interface_sources": {key: device.origins for key, device in self._devices.items()},
        }
        SwitchInterfaces.report(report, tuple(self._selected))
        LOGGER.debug("Checked interface sources for %d switches.", len(self._devices))
        return report


@dataclass(frozen=True, slots=True, repr=False)
class SwitchInterfaces:
    """Keep absent and explicitly empty maps distinct across review and preflight."""

    devices: tuple[tuple[str, tuple[SwitchAddress, ...] | None], ...]
    origins: tuple[tuple[str, ...], ...] = ()

    @classmethod
    def report(cls, reply: dict[str, object], selected: tuple[str, ...]) -> SwitchInterfaces:
        """Bind each source label to the reviewed device and distinguish missing and empty maps."""
        parsed = cls.parse(reply.get("interfaces", {}), selected)
        origins = reply.get("interface_sources", {})
        if not isinstance(origins, dict) or origins.keys() != set(selected):
            raise ValueError("Missing switch interface sources.")
        ordered = []
        for identifier, addresses in parsed.devices:
            labels = origins[identifier]
            if not isinstance(labels, list) or len(labels) > 3 or bool(labels) != (addresses is not None):
                raise ValueError("Inconsistent switch interface sources.")
            if labels != [key for key in ("device", "member", "topology") if key in labels]:
                raise ValueError("Invalid switch interface source order.")
            ordered.append(tuple(labels))
        return cls(parsed.devices, tuple(ordered))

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
