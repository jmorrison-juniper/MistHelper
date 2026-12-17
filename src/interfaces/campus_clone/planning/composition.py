"""Wire the lab address planner from its concrete collaborators.

This is the only module that names the concrete rebuilder, placer, and allocator together.
"""

from __future__ import annotations

from src.interfaces.campus_clone.planning.addressing.allocator import LabAddressAllocator
from src.interfaces.campus_clone.planning.addressing.placement.batch import BatchAddressMappingPlanner
from src.interfaces.campus_clone.planning.addressing.placement.core import (
    CandidateVerifier,
    PlacementPreconditions,
    SlotLayout,
    SlotPlacer,
)
from src.interfaces.campus_clone.planning.addressing.validation import PlanningInputBuilder
from src.interfaces.campus_clone.planning.mapping import AddressMappingPlanner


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
