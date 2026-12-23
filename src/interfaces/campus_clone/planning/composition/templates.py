"""Compose independent switch and gateway template previews with one lab allocation."""

import logging
from collections.abc import Callable, Iterable
from copy import deepcopy
from dataclasses import dataclass
from ipaddress import IPv4Network, IPv6Network, ip_network
from itertools import pairwise

from src.interfaces.campus_clone.domain.addressing.address_translation import AddressTranslation
from src.interfaces.campus_clone.domain.addressing.secondary import SecondaryAddresses
from src.interfaces.campus_clone.planning.composition.devices import DevicePairs
from src.interfaces.campus_clone.planning.composition.names import GatewayTenants, TemplateNames
from src.interfaces.campus_clone.planning.composition.networks import RoutingInstances
from src.interfaces.campus_clone.planning.composition.services import ApplicationServices, NamedRecords, TemplateServers
from src.interfaces.campus_clone.planning.evpn_options import EvpnOptionsSchema, VrfLoopbacks
from src.interfaces.campus_clone.planning.routing.gateway.planner import GatewayBgpPlanner
from src.interfaces.campus_clone.planning.routing.gateway.policy import GatewayPolicyPlanner
from src.interfaces.campus_clone.planning.routing.gateway.schema import FabricDocument, GatewayDocument
from src.interfaces.campus_clone.planning.routing.network import NetworkFields, NetworkPreviewPlanner, StaticRoutes
from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames
from src.interfaces.campus_clone.planning.routing.switch_bgp import SwitchBgpPlanner

LOGGER = logging.getLogger(__name__)
type Settings = dict[str, object]
type NamedSettings = dict[str, Settings]


class TemplateSubnets:
    """Build a deterministic address list without hiding duplicate claims in one template."""

    @staticmethod
    def loopbacks(switches: Iterable[Settings], reserved: Iterable[str]) -> tuple[str, ...]:
        """Reject repeated infrastructure claims before shared endpoint ranges lose their multiplicity."""
        pools = [
            prefix
            for record in switches
            for instance in RoutingInstances.read(record, True).entries or ()
            for _, prefix in instance.loopbacks.entries
        ]
        if not pools:
            return ()
        LOGGER.info("Checking the isolation of %d VRF loopback pools.", len(pools))
        VrfLoopbacks.require_isolation(pools, reserved)
        LOGGER.debug("Verified %d separate VRF loopback pools.", len(pools))
        return tuple(pools)

    @staticmethod
    def network_ranges(rows: Iterable[object]) -> list[IPv4Network | IPv6Network]:
        """Use the same validated network boundaries in the fabric and template checks."""
        prefixes: list[IPv4Network | IPv6Network] = []
        for item in rows:
            network = NetworkFields.validate(item)
            prefixes.extend(ip_network(str(network[key])) for key in ("subnet", "subnet6") if key in network)
        return prefixes

    @staticmethod
    def check_secondary(additional: list[IPv4Network], networks: NamedSettings) -> None:
        """Check adjacent sorted ranges for partial overlaps and reuse by another interface."""
        if not additional:
            return
        named = (NetworkFields.network(row["subnet"], 4) for row in networks.values() if "subnet" in row)
        blocks = [item for item in named if isinstance(item, IPv4Network)]
        if any(left.overlaps(right) for left, right in pairwise(sorted(blocks + additional))):
            raise ValueError("The gateway interface subnets overlap.")

    @staticmethod
    def ordered(ranges: Iterable[IPv4Network | IPv6Network]) -> tuple[str, ...]:
        """Place larger blocks first so a small allocation cannot divide a usable range."""
        ordered = sorted(ranges, key=lambda block: (block.prefixlen, int(block.network_address)))
        return tuple(map(str, ordered))

    @staticmethod
    def combine(*groups: tuple[str, ...]) -> tuple[str, ...]:
        """Share exact matches across templates. Leave partial overlaps for the allocation check."""
        LOGGER.info("Checking the source ranges from %d templates.", len(groups))
        ranges: set[IPv4Network | IPv6Network] = set()
        for group in groups:
            blocks = set(map(ip_network, group))
            if len(blocks) != len(group):
                raise ValueError("A template claims the same subnet twice.")
            ranges.update(blocks)
        result = TemplateSubnets.ordered(ranges)
        LOGGER.debug("Checked %d distinct template ranges.", len(result))
        return result


@dataclass(frozen=True, slots=True, repr=False)
class GatewayInterface:
    """Bind all static gateway hosts to one explicit local network."""

    name: str
    hosts: tuple[Host, ...]
    secondary: SecondaryAddresses | None

    @dataclass(frozen=True, slots=True, repr=False)
    class Host:
        """Keep one primary address with its verified network and original mask notation."""

        prefix: IPv4Network | IPv6Network
        address: str
        mask: str

        @property
        def suffix(self) -> str:
            """Select the Mist fields for the verified address family."""
            return "6" if self.prefix.version == 6 else ""

        @classmethod
        def read(cls, value: Settings, network: Settings, suffix: str) -> GatewayInterface.Host:
            """Require a static mode, host, and mask from the same family."""
            if value["type" + suffix] != "static":
                raise ValueError("Use static gateway interface addresses.")
            version = 6 if suffix else 4
            prefix = NetworkFields.network(network.get("subnet" + suffix), version)
            address = NetworkFields.address(value["ip" + suffix], version)
            if address not in prefix:
                raise ValueError("The gateway interface does not match its network.")
            masks = {str(prefix.prefixlen), f"/{prefix.prefixlen}"}
            if prefix.version == 4:
                masks.add(str(prefix.netmask))
            mask = value["netmask" + suffix]
            if not isinstance(mask, str) or mask not in masks:
                raise ValueError("The interface mask differs from its network.")
            return cls(prefix, str(address), mask)

        def translate(self, network: Settings, subnet: Callable[[str], str]) -> Settings:
            """Refuse a different prefix even when the target could contain the host."""
            suffix = self.suffix
            target = NetworkFields.network(network.get("subnet" + suffix), self.prefix.version)
            if self.prefix.overlaps(target) or str(target) != subnet(str(self.prefix)):
                raise ValueError("Check the translated gateway interface network.")
            translation = AddressTranslation(str(self.prefix), str(target))
            return {
                "type" + suffix: "static",
                "ip" + suffix: translation.translate_address(self.address),
                "netmask" + suffix: self.mask,
            }

    @classmethod
    def read(cls, record: Settings) -> tuple[GatewayInterface, ...]:
        """Reject missing references and names that Mist could resolve to two networks."""
        entries = record["ip_configs"]
        networks = NamedRecords.index(record.get("networks", []))
        if not isinstance(entries, dict) or not entries.keys() <= networks.keys():
            raise ValueError("Check the gateway interface network names.")
        if len({TemplateNames.key(name) for name in networks}) != len(networks):
            raise ValueError("The gateway interface network names are ambiguous.")
        interfaces = tuple(cls._parse(name, value, networks[name]) for name, value in entries.items())
        additional = [block for item in interfaces for block in item.additional()]
        TemplateSubnets.check_secondary(additional, networks)
        return interfaces

    @classmethod
    def _parse(cls, name: str, value: object, network: Settings) -> GatewayInterface:
        """Reject partial field sets and secondary hosts without a primary IPv4 address."""
        if not isinstance(value, dict):
            raise ValueError("Check the gateway interface settings.")
        families = tuple(suffix for suffix in ("", "6") if "ip" + suffix in value)
        fields = {key + suffix for suffix in families for key in ("type", "ip", "netmask")}
        if {"ip", "secondary_ips"} <= value.keys():
            fields.add("secondary_ips")
        if not families or set(value) != fields:
            raise ValueError("Supply the mode, host, and mask for each static gateway address.")
        hosts = tuple(cls.Host.read(value, network, suffix) for suffix in families)
        secondary = SecondaryAddresses.optional(value, hosts[0].address)  # IPv4 comes first when secondary hosts exist.
        return cls(name, hosts, secondary)

    def additional(self) -> set[IPv4Network]:
        """Do not count the named primary subnet a second time."""
        if self.secondary is None:
            return set()
        return self.secondary.networks().difference(host.prefix for host in self.hosts)

    def translate(self, network: Settings, subnet: Callable[[str], str]) -> Settings:
        """Preserve offsets using the validated translated network of this interface."""
        if network.get("name") != self.name:
            raise ValueError("Check the translated gateway interface network.")
        LOGGER.info("Translating the verified gateway interface hosts.")
        result: Settings = {}
        for host in self.hosts:
            result.update(host.translate(network, subnet))
        if self.secondary is not None:
            result["secondary_ips"] = self.secondary.translate(subnet)
        LOGGER.debug("Translated %d gateway address families.", len(self.hosts))
        return result


class SwitchProfiles:
    """Verify switch controls against only the VLANs in this switch template."""

    RESERVED = frozenset({"ap", "iot", "uplink", "default", "dynamic"})
    FLAGS = frozenset({"disabled", "poe_disabled", "stp_edge", "stp_no_root_port", "stp_p2p", "enable_qos"})

    @classmethod
    def validate(cls, profiles: Settings, rows: list[Settings]) -> None:
        """Refuse ambiguous profile names before the worker releases the template."""
        LOGGER.info("Checking switch port profiles and local VLAN references.")
        names = {TemplateNames.key(name) for name in profiles}
        if len(profiles) > 256 or len(names) != len(profiles) or names & cls.RESERVED:
            raise ValueError("Check the number and names of the switch port profiles.")
        if profiles:
            networks = cls.local_networks(rows)
            for profile in profiles.values():
                cls._profile(profile, networks)
        LOGGER.debug("Checked %d switch port profiles.", len(profiles))

    @staticmethod
    def local_networks(rows: list[Settings]) -> set[str]:
        """Do not resolve two spellings or two names for the same VLAN."""
        networks = NamedRecords.index([NetworkFields.validate(row) for row in rows])
        names = {TemplateNames.key(name) for name in networks}
        vlans = {network["vlan_id"] for network in networks.values()}
        if len(names) != len(rows) or len(vlans) != len(rows):
            raise ValueError("The local switch networks are ambiguous.")
        return set(networks)

    @classmethod
    def snooping(cls, value: object, rows: list[Settings]) -> None:
        """Never expand a named DHCP rule to all networks in the destination."""
        LOGGER.info("Checking DHCP snooping on local switch networks.")
        flags = {"enabled", "enable_arp_spoof_check", "enable_ip_source_guard"}
        if not isinstance(value, dict) or value.get("all_networks") is not False:
            raise ValueError("Supply an explicit list of DHCP snooping networks.")
        if "enabled" not in value or value.keys() - flags - {"all_networks", "networks"}:
            raise ValueError("Check the DHCP snooping fields.")
        if any(not isinstance(value[key], bool) for key in flags.intersection(value)):
            raise ValueError("Use Boolean DHCP snooping flags.")
        names = NamedRecords.names(value.get("networks"))
        if not cls.local_networks(rows).issuperset(names):
            raise ValueError("A DHCP snooping network is missing.")
        LOGGER.debug("Checked %d DHCP snooping networks.", len(names))

    @classmethod
    def _profile(cls, profile: object, networks: set[str]) -> None:
        """Preserve explicit settings without inferring dynamic or inherited membership."""
        if not isinstance(profile, dict) or profile.get("mode") not in ("access", "trunk"):
            raise ValueError("Supply an explicit access or trunk profile.")
        if any(not isinstance(profile[key], bool) for key in cls.FLAGS.intersection(profile)):
            raise ValueError("The switch port profile flags must be Boolean.")
        if profile["mode"] == "access" or "port_network" in profile:
            native = NamedRecords.names([profile.get("port_network")])
            if not networks.issuperset(native):
                raise ValueError("The native switch network is missing.")
        fields = cls._references(profile, networks)
        if profile.keys() - cls.FLAGS - fields - {"mode", "port_network"}:
            raise ValueError("The switch port profile contains unsupported settings.")

    @staticmethod
    def _references(profile: Settings, networks: set[str]) -> set[str]:
        """Require exact voice and tagged network names in their original order."""
        if profile["mode"] == "access":
            if "voip_network" in profile and not networks.issuperset(NamedRecords.names([profile["voip_network"]])):
                raise ValueError("The voice network is missing.")
            return {"voip_network"}
        if profile.get("all_networks", False) is not False:
            raise ValueError("Supply explicit trunk networks.")
        if not networks.issuperset(NamedRecords.names(profile.get("networks"))):
            raise ValueError("A trunk network is missing.")
        return {"networks", "all_networks"}


class TemplateFields:
    """Limit each template to fields with a verified translation rule."""

    SWITCH_CONTROLS = frozenset({"port_usages", "dhcp_snooping"})

    class SnoopingError(ValueError):
        """Identify a DHCP scope failure without disclosing the network names."""

    class IsolationError(ValueError):
        """Reject a switch setting that requires independent uplink evidence."""

    @staticmethod
    def validate(
        record: Settings, switch: bool
    ) -> tuple[tuple[GatewayInterface, ...], RoutingInstances, TemplateServers]:
        """Reject source identifiers, implicit defaults, and unsupported commands."""
        common = {"name", "bgp_config", "routing_policies", "networks", *StaticRoutes.FAMILIES}
        gateway = {"type", "router_id", "service_policies", "ip_configs", "dhcpd_config", *TemplateServers.OVERRIDES}
        specific = TemplateFields.SWITCH_CONTROLS if switch else gateway
        allowed = common | specific | {"vrf_config", "vrf_instances", *TemplateServers.LISTS}
        if set(record) - allowed or not any(record.get(field) for field in allowed - {"name", "type"}):
            raise ValueError("Unsupported or missing template fields.")
        if "type" in record and record["type"] not in ("spoke", "standalone"):
            raise ValueError("Unsupported gateway template type.")
        if "router_id" in record and not isinstance(record["router_id"], str):
            raise ValueError("Invalid gateway router ID.")
        interfaces = GatewayInterface.read(record) if "ip_configs" in record else ()
        return interfaces, RoutingInstances.read(record, switch), TemplateServers.read(record)

    @staticmethod
    def named(value: object) -> Settings:
        """Require explicit names for each BGP session, policy, and switch network."""
        if not isinstance(value, dict) or not NetworkReferenceNames.network_labels(list(value)):
            raise ValueError("Invalid template setting names.")
        return value

    @classmethod
    def networks(cls, record: Settings, switch: bool) -> tuple[object, ...]:
        """Normalize only the switch map keys. A switch VLAN must be explicit."""
        if not switch:
            networks = NamedRecords.index(record.get("networks", []))
            GatewayTenants.read(networks).project(networks, networks)
            # The common routing validator must not treat a tenant as a network or allocate it separately.
            return tuple({key: value for key, value in row.items() if key != "tenants"} for row in networks.values())
        rows: list[Settings] = []
        for name, fields in cls.named(record.get("networks", {})).items():
            rows.append(cls._switch_network(name, fields))
        if "port_usages" in record:
            SwitchProfiles.validate(cls.named(record["port_usages"]), rows)
        if "dhcp_snooping" in record:
            try:
                SwitchProfiles.snooping(record["dhcp_snooping"], rows)
            except ValueError:
                LOGGER.error("The DHCP snooping settings or local VLAN references are invalid.")
                raise cls.SnoopingError("Check the switch DHCP snooping settings.") from None
        return tuple(rows)

    @classmethod
    def _switch_network(cls, name: str, fields: object) -> Settings:
        """Do not copy client isolation without a verified isolation VLAN and uplink."""
        if not isinstance(fields, dict) or "vlan_id" not in fields:
            raise ValueError("Invalid switch network fields.")
        if fields.get("isolation", False) is not False or "isolation_vlan_id" in fields:
            raise cls.IsolationError("The worker cannot verify the switch isolation VLAN and uplink.")
        if fields.keys() - {"vlan_id", "subnet", "gateway", "subnet6", "gateway6", "isolation"}:
            raise ValueError("Invalid switch network fields.")
        return {"name": name, **fields}

    @classmethod
    def prefixes(cls, record: Settings, *, switch: bool) -> tuple[str, ...]:
        """Keep duplicate claims for validation and reserve explicit VRF pools separately."""
        LOGGER.info("Checking explicit template subnets.")
        prefixes = TemplateSubnets.network_ranges(cls.networks(record, switch))
        if switch:
            pools = TemplateSubnets.loopbacks((record,), map(str, prefixes))
            prefixes.extend(map(ip_network, pools))
        elif "ip_configs" in record:
            for interface in GatewayInterface.read(record):
                prefixes.extend(interface.additional())
        LOGGER.debug("Checked %d explicit template subnets.", len(prefixes))
        return TemplateSubnets.ordered(prefixes)


@dataclass(frozen=True)
class TemplatePlanner:
    """Use the site allocation but never borrow another template's local definitions."""

    host: Callable[[str], str]
    subnet: Callable[[str], str]
    check_networks: Callable[[FabricDocument, NamedSettings, NamedSettings], None]

    @staticmethod
    def check_scope(templates: Settings, fabric: FabricDocument | None = None) -> None:
        """Check both template families and fabric ranges before shared endpoint claims can merge."""
        switches = NamedRecords.index(templates.get("network_templates", [])).values()
        if not any("vrf_instances" in row for row in switches):
            return
        gateways = NamedRecords.index(templates.get("gateway_templates", [])).values()
        reserved: list[str] = []
        for row in switches:
            networks = TemplateFields.networks(row, True)
            reserved.extend(map(str, TemplateSubnets.network_ranges(networks)))
        for row in gateways:
            reserved.extend(TemplateFields.prefixes(row, switch=False))
        if fabric is not None:
            reserved.extend(EvpnOptionsSchema.explicit_prefixes(fabric.options))
            reserved.extend(map(str, TemplateSubnets.network_ranges(fabric.networks)))
        TemplateSubnets.loopbacks(switches, reserved)

    def preview(self, source: Settings, fabric: FabricDocument | None = None) -> Settings:
        """Return all supplied resources only after every template passes validation."""
        LOGGER.info("Checking supplied switch and gateway templates.")
        if set(source) - {"network_templates", "gateway_templates", "services", "device_pairs", "destination_names"}:
            raise ValueError("Unknown template section.")
        services = NamedRecords.index(source.get("services", []))
        service_names = set(services)
        result: Settings = {}
        if "services" in source:
            result["services"] = [ApplicationServices.translate(item, self.subnet) for item in services.values()]
        names: dict[str, set[str]] = {"switch": set(), "gateway": set()}
        for key, family in (("network_templates", "switch"), ("gateway_templates", "gateway")):
            if key in source:
                records = NamedRecords.index(source[key])
                result[key] = [self._template(row, family == "switch", service_names) for row in records.values()]
                names[family] = set(records)
        count = len(names["switch"]) + len(names["gateway"])
        if not count:
            raise ValueError("Supply at least one template.")
        self.check_scope(source, fabric)
        if "destination_names" in source:
            TemplateNames.check(names, source["destination_names"])
        if "device_pairs" in source:
            result["device_pairs"] = DevicePairs.preview(source["device_pairs"], names)
        LOGGER.debug("Translated %d templates and %d services.", count, len(services))
        return result

    def _template(self, record: Settings, switch: bool, services: set[str]) -> Settings:
        """Preserve missing fields and keep all network and policy checks local."""
        interfaces, instances, servers = TemplateFields.validate(record, switch)
        rows = TemplateFields.networks(record, switch)
        sessions, policies = self.routing(record, switch)
        self.check_networks(FabricDocument({}, rows), sessions, policies)
        result = {**record, **StaticRoutes.read(record).translate(self.subnet, self.host)}
        result.update(instances.translate(self.subnet, self.host))
        result.update(servers.translate(self.host))
        for key in TemplateFields.SWITCH_CONTROLS.intersection(record):
            result[key] = deepcopy(record[key])  # Keep ordered VLAN lists independent of the supplied template.
        if "bgp_config" in record:
            result["bgp_config"] = sessions
        if "routing_policies" in record:
            result["routing_policies"] = policies
        router = record.get("router_id")
        if isinstance(router, str):
            result["router_id"] = self.host(router)
        networks = [NetworkPreviewPlanner().preview(row, self.subnet, self.host).network for row in rows]
        if switch:
            if "networks" in result:
                result["networks"] = self._switch_map(networks)
        else:
            self._gateway_settings(result, networks, interfaces, services)
        return result

    @staticmethod
    def _switch_map(networks: list[Settings]) -> NamedSettings:
        """Restore the switch map without inserting gateway network fields."""
        return {str(row["name"]): {key: value for key, value in row.items() if key != "name"} for row in networks}

    def _gateway_settings(
        self,
        result: Settings,
        networks: list[Settings],
        interfaces: tuple[GatewayInterface, ...],
        services: set[str],
    ) -> None:
        """Resolve address and service references only against this template's translated networks."""
        sources = NamedRecords.index(result.get("networks", []))
        targets = NamedRecords.index(networks)
        tenants = GatewayTenants.read(sources)
        for name, matches in tenants.project(sources, targets).items():
            targets[name]["tenants"] = matches
        if "service_policies" in result:
            local = set(targets).union(tenants.names())
            result["service_policies"] = ApplicationServices.policies(result["service_policies"], services, local)
        if "ip_configs" in result:
            result["ip_configs"] = {item.name: item.translate(targets[item.name], self.subnet) for item in interfaces}
        if "networks" in result:
            result["networks"] = networks

    def routing(self, record: Settings, switch: bool) -> tuple[NamedSettings, NamedSettings]:
        """Validate policy names on both the BGP sessions and their individual neighbors."""
        policies: NamedSettings = {}
        for name, rule in TemplateFields.named(record.get("routing_policies", {})).items():
            policies[name] = GatewayPolicyPlanner.preview(rule, self.subnet, switch=switch).configuration
        sessions: NamedSettings = {}
        planner = SwitchBgpPlanner() if switch else GatewayBgpPlanner()
        for name, settings in TemplateFields.named(record.get("bgp_config", {})).items():
            session = planner.preview(settings, self.host).configuration
            GatewayDocument.require_policies(session, policies)
            sessions[name] = session
        return sessions, policies
