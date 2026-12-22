"""Compose independent switch and gateway template previews with one lab allocation."""

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from ipaddress import IPv4Network, IPv6Network, ip_network

from src.interfaces.campus_clone.planning.composition.devices import DevicePairs
from src.interfaces.campus_clone.planning.composition.names import TemplateNames
from src.interfaces.campus_clone.planning.composition.services import ApplicationServices, NamedRecords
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


class TemplateFields:
    """Limit each template to fields with a verified translation rule."""

    @staticmethod
    def validate(record: Settings, switch: bool) -> None:
        """Reject source identifiers, implicit defaults, and unsupported commands."""
        common = {"name", "bgp_config", "routing_policies", "networks", *StaticRoutes.FAMILIES}
        allowed = common if switch else common | {"type", "router_id", "service_policies"}
        if set(record) - allowed or not any(record.get(field) for field in allowed - {"name", "type"}):
            raise ValueError("Unsupported or missing template fields.")
        if "type" in record and record["type"] not in ("spoke", "standalone"):
            raise ValueError("Unsupported gateway template type.")
        if "router_id" in record and not isinstance(record["router_id"], str):
            raise ValueError("Invalid gateway router ID.")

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
            return tuple(NamedRecords.index(record.get("networks", [])).values())
        allowed = {"vlan_id", "subnet", "gateway", "subnet6", "gateway6", "isolation"}
        rows = []
        for name, fields in cls.named(record.get("networks", {})).items():
            if not isinstance(fields, dict) or "vlan_id" not in fields or set(fields) - allowed:
                raise ValueError("Invalid switch network fields.")
            rows.append({"name": name, **fields})
        return tuple(rows)

    @classmethod
    def prefixes(cls, record: Settings, *, switch: bool) -> tuple[str, ...]:
        """Keep duplicate claims for validation. Allocate larger blocks before smaller ones."""
        LOGGER.info("Checking explicit template subnets.")
        prefixes: list[IPv4Network | IPv6Network] = []
        for item in cls.networks(record, switch):
            network = NetworkFields.validate(item)
            prefixes.extend(ip_network(str(network[key])) for key in ("subnet", "subnet6") if key in network)
        LOGGER.debug("Checked %d explicit template subnets.", len(prefixes))
        return TemplateSubnets.ordered(prefixes)

    @staticmethod
    def switch_terms(policy: Settings) -> None:
        """Restrict validated gateway terms to fields and protocols shared by switches."""
        terms = policy["terms"]
        if not isinstance(terms, list):
            raise ValueError("Invalid switch policy terms.")
        for term in terms:
            match = term.get("matching", {})
            if "network" in match or "aggregate" in match.get("protocol", []):
                raise ValueError("Unsupported switch match.")
            if set(term.get("actions", {})) - {"accept"}:
                raise ValueError("Unsupported switch action.")


@dataclass(frozen=True)
class TemplatePlanner:
    """Use the site allocation but never borrow another template's local definitions."""

    host: Callable[[str], str]
    subnet: Callable[[str], str]
    check_networks: Callable[[FabricDocument, NamedSettings, NamedSettings], None]

    def preview(self, source: Settings) -> Settings:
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
        if "destination_names" in source:
            TemplateNames.check(names, source["destination_names"])
        if "device_pairs" in source:
            result["device_pairs"] = DevicePairs.preview(source["device_pairs"], names)
        LOGGER.debug("Translated %d templates and %d services.", count, len(services))
        return result

    def _template(self, record: Settings, switch: bool, services: set[str]) -> Settings:
        """Preserve missing fields and keep all network and policy checks local."""
        TemplateFields.validate(record, switch)
        rows = TemplateFields.networks(record, switch)
        sessions, policies = self.routing(record, switch)
        self.check_networks(FabricDocument({}, rows), sessions, policies)
        result = {**record, **StaticRoutes.read(record).translate(self.subnet, self.host)}
        if "bgp_config" in record:
            result["bgp_config"] = sessions
        if "routing_policies" in record:
            result["routing_policies"] = policies
        router = record.get("router_id")
        if isinstance(router, str):
            result["router_id"] = self.host(router)
        networks = [NetworkPreviewPlanner().preview(row, self.subnet, self.host).network for row in rows]
        if "service_policies" in record:
            names = {str(row["name"]) for row in networks}
            result["service_policies"] = ApplicationServices.policies(record["service_policies"], services, names)
        if "networks" in record:
            result["networks"] = self._switch_networks(networks) if switch else networks
        return result

    @staticmethod
    def _switch_networks(networks: list[Settings]) -> NamedSettings:
        """Restore the Mist switch map without changing the translated records."""
        return {str(row["name"]): {key: value for key, value in row.items() if key != "name"} for row in networks}

    def routing(self, record: Settings, switch: bool) -> tuple[NamedSettings, NamedSettings]:
        """Validate policy names on both the BGP sessions and their individual neighbors."""
        policies: NamedSettings = {}
        for name, rule in TemplateFields.named(record.get("routing_policies", {})).items():
            policy = GatewayPolicyPlanner.preview(rule, self.subnet).configuration
            if switch:
                TemplateFields.switch_terms(policy)
            policies[name] = policy
        sessions: NamedSettings = {}
        planner = SwitchBgpPlanner() if switch else GatewayBgpPlanner()
        for name, settings in TemplateFields.named(record.get("bgp_config", {})).items():
            session = planner.preview(settings, self.host).configuration
            GatewayDocument.require_policies(session, policies)
            sessions[name] = session
        return sessions, policies
