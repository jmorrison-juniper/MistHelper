"""Compose bounded address previews from manual inputs or selected site evidence."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from ipaddress import IPv4Network, IPv6Network, ip_network
from typing import TYPE_CHECKING

from src.interfaces.campus_clone.planning.addressing.placement.advisory import WanComparison
from src.interfaces.campus_clone.planning.addressing.rules import AddressPoolExhaustedError, SchemaRules
from src.interfaces.campus_clone.planning.addressing.schemas import LabAddressRequest, ProtectedPrefix
from src.interfaces.campus_clone.planning.composition import (
    AddressPlanningComposition,
    AssignedTemplate,
    GatewayPairComposition,
    NetworkDependencyComposition,
)
from src.interfaces.campus_clone.planning.composition.networks import NetworkReport
from src.interfaces.campus_clone.planning.composition.templates import TemplateFields, TemplateSubnets
from src.interfaces.campus_clone.planning.evpn_options import EvpnOptionsSchema
from src.interfaces.campus_clone.planning.routing.gateway.schema import TemplateReferenceError

if TYPE_CHECKING:
    from src.interfaces.campus_clone.discovery.site.devices.behavior.switch_interfaces import SwitchInterfaces
    from src.interfaces.campus_clone.discovery.site.devices.schema.routers import RouterPair

LOGGER = logging.getLogger(__name__)


class PreviewError(ValueError):
    """Report a fixed input error without including an address or an exception chain."""


@dataclass(frozen=True, repr=False)
class LabPreview:
    """Keep the proposed translations for one manual routing domain."""

    prefixes: tuple[tuple[str, str], ...]
    hosts: tuple[tuple[str, str], ...]
    routing: str = ""
    advisories: tuple[str, ...] = ()

    def with_routing(self, text: str) -> LabPreview:
        """Translate the supplied fabric and routing settings without partial results."""
        if text == "":
            return self
        try:
            routing = GatewayPairComposition(self.prefixes).preview(text)
        except TemplateReferenceError as error:
            message = str(error)
            LOGGER.error("A campus device or policy reference failed validation.")
        except (ValueError, RecursionError):
            LOGGER.error("The campus configuration failed validation or address translation.")
            message = (
                "Check the EVPN options, network references, LAN gateway pair, BGP and BFD settings, "
                "named policies, templates, application services, and source prefixes."
            )
        else:
            return LabPreview(self.prefixes, self.hosts, routing, WanComparison.describe(routing))
        raise PreviewError(message)

    @classmethod
    def build(cls, sources: str, pool: str, protected: str, hosts: str) -> LabPreview:
        """Return all translations or refuse the entire preview."""
        LOGGER.info("Checking the supplied source prefixes and protected lab routes.")
        try:
            pools = LabInputs.pool_inputs(pool, protected)
            prefixes = pools.allocate(LabInputs.items(sources, 32))
            translated = LabInputs.translate_hosts(hosts, prefixes)
        except AddressPoolExhaustedError:
            message = "The lab pool has no free block for a source prefix. Select a larger pool."
        except PreviewError:
            raise
        except ValueError:
            message = "Check the CIDR values, prefix sizes, source overlaps, and host addresses."
        else:
            LOGGER.debug("Prepared %d prefix pairs and %d host pairs.", len(prefixes), len(translated))
            return cls(prefixes, translated)
        LOGGER.error("The manual lab address preview failed validation.")
        raise PreviewError(message)


@dataclass(frozen=True, slots=True, repr=False)
class LabPools:
    """Keep manual protection separate from additional routes that the worker observes."""

    pools: tuple[IPv4Network | IPv6Network, ...]
    protected: tuple[ProtectedPrefix, ...]

    def __post_init__(self) -> None:
        """Require explicit operator protection for each family before discovery can add routes."""
        families = {pool.version for pool in self.pools}
        if not families or len(families) != len(self.pools):
            raise PreviewError("Supply one lab pool per address family.")
        if families != {ip_network(item.cidr).version for item in self.protected}:
            raise PreviewError("Supply protected routes for each lab pool family and no other family.")

    def additional(self, observed: set[str]) -> tuple[str, ...]:
        """Expose only canonical routes that overlap a requested pool and are not manual entries."""
        manual = {item.cidr for item in self.protected}
        ranges = (SchemaRules.parse_canonical_cidr(item, "Lab route") for item in observed - manual)
        matches = (
            net for net in ranges if any(net.version == pool.version and net.overlaps(pool) for pool in self.pools)
        )
        return tuple(sorted(map(str, matches)))

    def _requests(
        self, pool: IPv4Network | IPv6Network, networks: tuple[IPv4Network | IPv6Network, ...]
    ) -> tuple[LabAddressRequest, ...]:
        """Give the batch planner only sources and protected routes from its own family."""
        protected = tuple(item for item in self.protected if ip_network(item.cidr).version == pool.version)
        selected = (str(net) for net in networks if net.version == pool.version)
        return tuple(LabAddressRequest(item, str(pool), "lab", protected) for item in selected)

    def allocate(self, sources: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
        """Run each strict batch separately and publish only the complete map in source order."""
        LOGGER.info("Checking the source address families against the lab pools.")
        networks = tuple(SchemaRules.parse_canonical_cidr(item, "Source prefix") for item in sources)
        if {net.version for net in networks} != {pool.version for pool in self.pools}:
            raise PreviewError("Supply exactly one lab pool for each source address family.")
        planner = AddressPlanningComposition.batch_mapping_planner()
        destinations: dict[str, str] = {}
        for pool in self.pools:
            mappings = planner.plan(self._requests(pool, networks), "operator-supplied")
            destinations.update((item.source, item.destination) for item in mappings)
        LOGGER.debug("Allocated %d source ranges across %d lab pools.", len(destinations), len(self.pools))
        return tuple((source, destinations[source]) for source in sources)


class LabInputs:
    """Validate operator input independently of the immutable address proposal."""

    @staticmethod
    def items(text: str, limit: int) -> tuple[str, ...]:
        """Reject empty entries and bound work before the allocator runs."""
        if not isinstance(text, str) or len(text) > 8192 or text.count(",") >= limit:
            raise PreviewError(f"Supply at most {limit} entries and 8192 characters per field.")
        entries = tuple(item.strip() for item in text.split(","))
        if not all(entries):
            raise PreviewError("Supply each required value. Do not leave empty entries between commas.")
        return entries

    @classmethod
    def pool_inputs(cls, pool: str, protected: str) -> LabPools:
        """Check the lab inputs before an automatic review reads the source template."""
        pools = tuple(SchemaRules.parse_canonical_cidr(item, "Pool prefix") for item in cls.items(pool, 2))
        exclusions = tuple(ProtectedPrefix(item, "lab") for item in cls.items(protected, 128))
        return LabPools(pools, exclusions)

    @classmethod
    def translate_hosts(cls, hosts: str, prefixes: tuple[tuple[str, str], ...]) -> tuple[tuple[str, str], ...]:
        """Preserve address order and use the unique mapping that contains each host."""
        if hosts == "":
            return ()
        routes = GatewayPairComposition(prefixes)
        try:
            return tuple((host, routes.translate_host(host)) for host in cls.items(hosts, 128))
        except PreviewError:
            raise
        except ValueError:
            LOGGER.error("A host address has no valid source mapping.")
        raise PreviewError("Each host address must belong to a supplied source prefix.")


@dataclass(frozen=True, slots=True, repr=False)
class FabricPool:
    """Allocate only the explicit ranges of one selected topology and its reachable networks."""

    pool: str
    protected: str

    @dataclass(frozen=True, slots=True, repr=False)
    class DeviceInputs:
        """Keep selected network names separate from the topology options and additional address claims."""

        names: tuple[str, ...]
        secondary: tuple[str, ...]

        @classmethod
        def read(cls, switches: SwitchInterfaces | None, routers: RouterPair | None) -> FabricPool.DeviceInputs:
            """Keep identically named policies on separate routers until each supplies its own references."""
            LOGGER.info("Checking network references on selected interfaces and routers.")
            names: set[str] = set()
            if switches:
                names.update(address.name for _, rows in switches.devices for address in rows or ())
            if routers:
                for row in routers.rows():
                    names.update(TemplateFields.named(row.get("ip_configs", {})))
                    sessions = TemplateFields.named(row["bgp_config"])
                    policies = TemplateFields.named(row["routing_policies"])
                    names.update(NetworkDependencyComposition.routing_names(sessions, policies))
            LOGGER.debug("Resolved %d selected device network names.", len(names))
            return cls(tuple(sorted(names)), routers.secondary_prefixes() if routers else ())

    @classmethod
    def optional(cls, components: tuple[str, ...], pool: str, protected: str) -> FabricPool | None:
        """Two blank fields request a comparison without an address preview."""
        if not pool and not protected:
            return None
        if not {"fabric_topology", "networks"}.issubset(components):
            raise PreviewError("Select Fabric topology and Networks for a discovered address preview.")
        if not pool.strip() or not protected.strip() or max(len(pool), len(protected)) > 8192:
            raise PreviewError("Enter both a lab pool and protected prefixes. Use at most 8192 characters per field.")
        return cls(pool.strip(), protected)

    @staticmethod
    def _reachable(
        options: dict[str, object], source: NetworkReport, names: tuple[str, ...]
    ) -> tuple[dict[str, object], ...]:
        """Follow exact network references. Never import unrelated organization resources."""
        records = {row.name: json.loads(row.settings) for row in source.rows}
        graph = NetworkDependencyComposition.preview(options, tuple(records.values()), names)
        if graph.missing:
            raise PreviewError("A topology or device references a missing network. Check its routing references.")
        return tuple(records[name] for name in graph.networks)

    @staticmethod
    def _sources(
        options: dict[str, object],
        records: tuple[dict[str, object], ...],
        templates: tuple[AssignedTemplate, ...],
        secondary: tuple[str, ...],
    ) -> tuple[str, ...]:
        """Share endpoint subnets, but never merge a fabric infrastructure pool with an endpoint."""
        infrastructure = tuple(EvpnOptionsSchema.explicit_prefixes(options))
        addresses = tuple(str(row[key]) for row in records for key in ("subnet", "subnet6") if key in row)
        try:
            switches = (item.record() for item in templates if item.collection == "network_templates")
            TemplateSubnets.loopbacks(switches, (*addresses, *secondary, *infrastructure))
            endpoints = TemplateSubnets.combine(addresses, secondary, *(template.prefixes for template in templates))
        except ValueError:
            raise PreviewError("Check the selected networks and templates for source overlaps.") from None
        return TemplateSubnets.ordered(map(ip_network, (*infrastructure, *endpoints)))

    def translate(
        self,
        options: dict[str, object],
        networks: tuple[NetworkReport, NetworkReport],
        excluded: set[str],
        templates: tuple[AssignedTemplate, ...] = (),
        devices: DeviceInputs = DeviceInputs((), ()),
    ) -> LabPreview:
        """Do not infer implicit source pools or translate an unresolved dependency."""
        source, lab = networks
        if source.blocked or lab.blocked:
            raise PreviewError("Unsupported network records block the address preview. Check both organizations.")
        records = self._reachable(options, source, devices.names)
        prefixes = self._sources(options, records, templates, devices.secondary)
        if not prefixes:
            raise PreviewError("The selected topology and its referenced networks report no explicit prefixes.")
        lab_ranges = excluded.union(str(prefix) for row in lab.rows for prefix in row.prefixes)
        blocked = self._exclusions(lab_ranges)
        document: dict[str, object] = {"fabric": {"options": options, "networks": records}}
        if templates:
            document["templates"] = AssignedTemplate.document(templates)
        preview = LabPreview.build(",".join(prefixes), self.pool, blocked, "")
        return preview.with_routing(json.dumps(document, allow_nan=False))

    def _exclusions(self, observed: set[str]) -> str:
        """Retain all operator protections, even when a site reports no matching ranges."""
        pools = LabInputs.pool_inputs(self.pool, self.protected)
        return ",".join((self.protected, *pools.additional(observed)))
