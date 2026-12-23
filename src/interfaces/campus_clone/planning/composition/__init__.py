"""Wire the lab address planner from its concrete collaborators.

This is the only module that names the concrete rebuilder, placer, and allocator together.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from ipaddress import ip_address, ip_network

from src.interfaces.campus_clone.domain.addressing.address_translation import AddressTranslation
from src.interfaces.campus_clone.planning.addressing.allocator import LabAddressAllocator
from src.interfaces.campus_clone.planning.addressing.placement.batch import BatchAddressMappingPlanner
from src.interfaces.campus_clone.planning.addressing.placement.core import (
    CandidateVerifier,
    PlacementPreconditions,
    SlotLayout,
    SlotPlacer,
)
from src.interfaces.campus_clone.planning.addressing.validation import PlanningInputBuilder
from src.interfaces.campus_clone.planning.composition.names import GatewayTenants
from src.interfaces.campus_clone.planning.composition.services import NamedRecords, ServiceDependencies
from src.interfaces.campus_clone.planning.composition.templates import GatewayInterface, TemplateFields, TemplatePlanner
from src.interfaces.campus_clone.planning.evpn_options import EvpnOptionsPlanner, EvpnOptionsSchema
from src.interfaces.campus_clone.planning.mapping import AddressMappingPlanner
from src.interfaces.campus_clone.planning.routing.gateway.planner import GatewayBgpPlanner
from src.interfaces.campus_clone.planning.routing.gateway.policy import GatewayPolicyPlanner, GatewayPolicySchema
from src.interfaces.campus_clone.planning.routing.gateway.schema import (
    FabricDocument,
    GatewayBgpSchema,
    GatewayDocument,
)
from src.interfaces.campus_clone.planning.routing.network import NetworkFields, NetworkPreviewPlanner, StaticRoutes
from src.interfaces.campus_clone.planning.routing.schema import NetworkDependencyPreview, NetworkDependencyResolver
from src.interfaces.campus_clone.planning.routing.switch_bgp import SwitchBgpSchema

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class AssignedTemplate:
    """Keep a validated source template separate from a destination creation request."""

    identifier: str
    collection: str
    settings: str
    prefixes: tuple[str, ...]
    services: tuple[str, ...]
    derived_only: bool = False
    linked: tuple[str, ...] = ()

    @classmethod
    def checked(cls, identifier: str, collection: str, raw: object, services: object) -> AssignedTemplate:
        """Validate all nested settings before the worker releases a source projection."""
        if collection not in ("network_templates", "gateway_templates") or not isinstance(raw, dict):
            raise ValueError("Invalid source template collection or settings.")
        LOGGER.info("Checking assigned template settings before translation.")
        switch = collection == "network_templates"
        NamedRecords.index([raw])
        TemplateFields.validate(raw, switch)
        StaticRoutes.read(raw)
        if "router_id" in raw:
            NetworkFields.address(raw["router_id"], 4)
        dependencies = ServiceDependencies.checked(raw, services)
        prefixes = TemplateFields.prefixes(raw, switch=switch)
        cls._routing(raw, switch)
        settings = json.dumps(raw, sort_keys=True, allow_nan=False)
        LOGGER.debug("Verified one template with %d explicit subnets.", len(prefixes))
        return cls(identifier, collection, settings, prefixes, dependencies)

    @staticmethod
    def _routing(raw: dict[str, object], switch: bool) -> None:
        """Validate source fields without applying the destination disjointness rule to the source."""
        policies = TemplateFields.named(raw.get("routing_policies", {}))
        for rule in policies.values():
            GatewayPolicySchema.validate(rule, switch=switch)
        schema = SwitchBgpSchema if switch else GatewayBgpSchema
        for session in TemplateFields.named(raw.get("bgp_config", {})).values():
            schema.validate(session)

    def record(self) -> dict[str, object]:
        """Return a fresh document without a mutable reference to the original response."""
        value = json.loads(self.settings)
        if not isinstance(value, dict):
            raise ValueError("Invalid assigned template.")
        return value

    @staticmethod
    def document(templates: tuple[AssignedTemplate, ...]) -> dict[str, object]:
        """Pass selected definitions and their service dependencies to the same address planner."""
        records: dict[str, object] = {item.collection: [item.record()] for item in templates}
        services = [json.loads(text) for item in templates for text in item.services]
        if services:
            records["services"] = services
        return records


class GatewayPairComposition:
    """Translate both routers and their policies with the same lab address allocation."""

    def __init__(self, prefixes: tuple[tuple[str, str], ...]) -> None:
        """Use the existing prefix allocation rather than allocate again per peer."""
        self._routes = tuple((ip_network(source), AddressTranslation(source, lab)) for source, lab in prefixes)

    def _route(self, value: str) -> AddressTranslation:
        """Reject an address outside the allocation or inside multiple source blocks."""
        address = ip_address(value)
        matches = [route for network, route in self._routes if address in network]
        if len(matches) != 1:
            raise ValueError("No unique source prefix for a gateway or policy")
        return matches[0]

    def translate_host(self, value: str) -> str:
        """Use the same canonical host rule for manual addresses, routers, and peers."""
        return self._route(value).translate_address(value)

    def _subnet(self, value: str) -> str:
        """Require the complete policy prefix to fit the mapping for its first address."""
        route = self._route(str(ip_network(value).network_address))
        return route.translate_subnet(value)

    def _gateway(self, document: GatewayDocument, settings: object) -> dict[str, object]:
        """Require the policy definitions for the gateway and each translated peer."""
        result = GatewayBgpPlanner().preview(settings, self.translate_host).configuration
        document.require_policies(result, document.policies)
        return result

    def preview(self, text: str) -> str:
        """Publish one allocation only after all supplied sections and references pass."""
        LOGGER.info("Checking the supplied campus fabric and routing settings.")
        document = GatewayDocument.parse(text)
        gateways: dict[str, dict[str, object]] = {}
        for address, settings in document.gateways.items():
            target = self.translate_host(address)
            if target in gateways:
                raise ValueError("Duplicate translated gateway")
            gateways[target] = self._gateway(document, settings)
        policies = {
            name: GatewayPolicyPlanner.preview(policy, self._subnet).configuration
            for name, policy in document.policies.items()
        }
        NetworkDependencyComposition.require_all(document.fabric, gateways, policies)
        result: dict[str, object] = {"gateways": gateways, "policies": policies} if gateways else {}
        if document.fabric is not None:
            result["fabric"] = self._fabric(document.fabric)
        if document.templates is not None:
            planner = TemplatePlanner(self.translate_host, self._subnet, NetworkDependencyComposition.require_all)
            result["templates"] = planner.preview(document.templates, document.fabric)
        LOGGER.debug("Translated %d LAN gateways and %d routing policies.", len(gateways), len(policies))
        return json.dumps(result, indent=2, ensure_ascii=True, allow_nan=False)

    def device_routes(self, routers: list[dict[str, object]], fabric: FabricDocument) -> list[dict[str, object]]:
        """Translate each device independently so identical policy names cannot cross routers."""
        LOGGER.info("Translating the two selected gateway configurations.")
        planner = TemplatePlanner(self.translate_host, self._subnet, NetworkDependencyComposition.require_all)
        results: list[dict[str, object]] = []
        for router in routers:
            sessions, policies = planner.routing(router, switch=False)
            NetworkDependencyComposition.require_all(fabric, sessions, policies)
            results.append(
                {
                    "id": router["id"],
                    "router_id": self.translate_host(str(router["router_id"])),
                    **self._interfaces(router, fabric),
                    **StaticRoutes.read(router).translate(self._subnet, self.translate_host),
                    "bgp_config": sessions,
                    "routing_policies": policies,
                }
            )
        LOGGER.debug("Translated %d gateway configurations.", len(results))
        return results

    def _interfaces(self, router: dict[str, object], fabric: FabricDocument) -> dict[str, object]:
        """Match the device subnet to the translated fabric, not just the network name."""
        if "ip_configs" not in router:
            return {}
        targets = NamedRecords.index(list(fabric.networks))
        translated = {}
        for interface in GatewayInterface.read(router):
            target = targets.get(interface.name, {})
            translated[interface.name] = interface.translate(target, self._subnet)
        result: dict[str, object] = {"ip_configs": translated}
        sources = NamedRecords.index(router["networks"])
        tenants = GatewayTenants.read(sources)
        if tenants.entries:
            # Both gateways share the fabric. Neither gateway owns the other gateway's tenant map.
            networks = {name: row.copy() for name, row in targets.items()}
            for name, matches in tenants.project(sources, targets).items():
                if "tenants" in networks[name] and networks[name]["tenants"] != matches:
                    raise ValueError("The gateway and organization tenant matches differ.")
                networks[name]["tenants"] = matches
            GatewayTenants.read(networks)  # Check for a collision with a routing-only network name.
            result["networks"] = list(networks.values())
        return result

    def _fabric(self, fabric: FabricDocument) -> dict[str, object]:
        """Reuse the peer mappings for the underlay, loopbacks, subnets, and network gateways."""
        LOGGER.info("Translating the supplied EVPN options and network records.")
        options = EvpnOptionsPlanner().preview(fabric.options, self._subnet).options
        planner = NetworkPreviewPlanner()
        networks = [planner.preview(record, self._subnet, self.translate_host).network for record in fabric.networks]
        if any("tenants" in network for network in networks):
            GatewayTenants.read(NamedRecords.index(networks))
        LOGGER.debug("Translated %d EVPN options and %d networks.", len(options), len(networks))
        return {"options": options, "networks": networks}


class AddressPlanningComposition:
    """Build the allocator and the mapping planner from the default collaborators."""

    @staticmethod
    def allocator() -> LabAddressAllocator:
        """Return an allocator that rebuilds inputs and places candidates with the default collaborators."""
        placer = SlotPlacer(PlacementPreconditions(), SlotLayout(), CandidateVerifier())
        return LabAddressAllocator(PlanningInputBuilder(), placer)

    @classmethod
    def mapping_planner(cls) -> AddressMappingPlanner:
        """Return a mapping planner that uses a freshly composed allocator."""
        return AddressMappingPlanner(cls.allocator())

    @classmethod
    def batch_mapping_planner(cls) -> BatchAddressMappingPlanner:
        """Return a batch planner that reserves each proposed destination."""
        return BatchAddressMappingPlanner(cls.mapping_planner())


class NetworkDependencyComposition:
    """Connect supported EVPN and network records to a partial dependency preview."""

    @classmethod
    def require_all(
        cls,
        fabric: FabricDocument | None,
        gateways: dict[str, dict[str, object]],
        policies: dict[str, dict[str, object]],
    ) -> None:
        """Check every supplied network, including records outside the virtual switches."""
        entries = cls._records(fabric.networks) if fabric else ()
        roots = set(cls._roots(fabric.options)) if fabric else set()
        roots.update(name for name, _ in entries)  # Also follow links on isolated records.
        roots.update(cls.routing_names(gateways, policies))
        if NetworkDependencyResolver.resolve(tuple(sorted(roots)), entries).missing:
            raise ValueError("A referenced network is missing.")

    @staticmethod
    def routing_names(gateways: Mapping[str, object], policies: Mapping[str, object]) -> set[str]:
        """Collect the same explicit references before allocation and after translation."""
        roots: set[str] = set()
        for settings in gateways.values():
            if not isinstance(settings, dict):
                raise ValueError("Invalid gateway BGP settings.")
            names = settings.get("networks", [])
            if not isinstance(names, list):
                raise ValueError("Invalid gateway network references.")
            roots.update(names)
        for policy in policies.values():
            if not isinstance(policy, dict):
                raise ValueError("Invalid routing policy.")
            terms = policy.get("terms")
            if not isinstance(terms, list):
                raise ValueError("Invalid routing policy terms.")
            for term in terms:
                roots.update(term.get("matching", {}).get("network", []))
        return roots

    @staticmethod
    def _roots(options: object) -> tuple[str, ...]:
        """Validate EVPN options and collect bounded virtual-switch references."""
        validated = EvpnOptionsSchema.validate(options, "options")
        instances = validated.get("vs_instances", {})
        if not isinstance(instances, dict):
            raise ValueError("Invalid EVPN virtual-switch instances")
        roots: dict[str, None] = {}
        count = 0
        for settings in instances.values():
            if not isinstance(settings, dict) or not isinstance(settings.get("networks", []), list):
                raise ValueError("Invalid EVPN virtual-switch networks")
            for name in settings.get("networks", []):
                count += 1
                if count > 10000 or not isinstance(name, str):
                    raise ValueError("Invalid EVPN virtual-switch networks")
                roots[name] = None
        return tuple(roots)

    @staticmethod
    def _records(records: object) -> tuple[tuple[str, tuple[str, ...]], ...]:
        """Validate network records before collecting their routing references."""
        if not isinstance(records, tuple) or len(records) > 10000:
            raise ValueError("Invalid network dependency records")
        result: list[tuple[str, tuple[str, ...]]] = []
        count = 0
        for record in records:
            validated = NetworkFields.validate(record)
            name, links = validated["name"], validated.get("routed_for_networks", [])
            if not isinstance(name, str) or not isinstance(links, list):
                raise ValueError("Invalid network dependency records")
            count += len(links)
            if count > 10000 or not all(isinstance(link, str) for link in links):
                raise ValueError("Invalid network dependency records")
            result.append((name, tuple(links)))
        return tuple(result)

    @classmethod
    def preview(cls, options: object, records: object, device_names: tuple[str, ...] = ()) -> NetworkDependencyPreview:
        """Preview references from supplied records without proving discovery completeness."""
        LOGGER.info("Validating EVPN and network records for a dependency preview.")
        try:
            roots = tuple(dict.fromkeys((*cls._roots(options), *device_names)))
            entries = cls._records(records)
            preview = NetworkDependencyResolver.resolve(roots, entries)
        except ValueError:
            LOGGER.error("The EVPN or network dependency input is invalid.")
            raise
        LOGGER.debug("Prepared a dependency preview from %d roots and %d network records.", len(roots), len(entries))
        return preview
