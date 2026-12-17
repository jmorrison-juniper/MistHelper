"""Wire the lab address planner from its concrete collaborators.

This is the only module that names the concrete rebuilder, placer, and allocator together.
"""

from __future__ import annotations

import logging

from src.interfaces.campus_clone.planning.addressing.allocator import LabAddressAllocator
from src.interfaces.campus_clone.planning.addressing.placement.batch import BatchAddressMappingPlanner
from src.interfaces.campus_clone.planning.addressing.placement.core import (
    CandidateVerifier,
    PlacementPreconditions,
    SlotLayout,
    SlotPlacer,
)
from src.interfaces.campus_clone.planning.addressing.validation import PlanningInputBuilder
from src.interfaces.campus_clone.planning.evpn_options import EvpnOptionsSchema
from src.interfaces.campus_clone.planning.mapping import AddressMappingPlanner
from src.interfaces.campus_clone.planning.routing.network import NetworkFields
from src.interfaces.campus_clone.planning.routing.schema import NetworkDependencyPreview, NetworkDependencyResolver

LOGGER = logging.getLogger(__name__)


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
    def preview(cls, options: object, records: object) -> NetworkDependencyPreview:
        """Preview references from supplied records without proving discovery completeness."""
        LOGGER.info("Validating EVPN and network records for a dependency preview.")
        try:
            roots, entries = cls._roots(options), cls._records(records)
            preview = NetworkDependencyResolver.resolve(roots, entries)
        except ValueError:
            LOGGER.error("The EVPN or network dependency input is invalid.")
            raise
        LOGGER.debug("Prepared a dependency preview from %d roots and %d network records.", len(roots), len(entries))
        return preview
