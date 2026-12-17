"""Rebuild the planning networks from text for each allocation.

The rebuilder reads the current field values of the request each time it runs. It applies the same
shared rules as the schemas, so invalid text fails closed. Valid changed text is used as the new input.
A new set of network objects exists for each call, so no cached network object survives a call.
"""

from __future__ import annotations

from src.interfaces.campus_clone.planning.addressing.rules import SchemaRules
from src.interfaces.campus_clone.planning.addressing.schemas import (
    LabAddressRequest,
    PlanningInputs,
    ProtectedPrefix,
    ScopedNetwork,
)


class PlanningInputBuilder:
    """Parse every text field again so no cached network object can change the plan."""

    def build(self, request: LabAddressRequest) -> PlanningInputs:
        """Return the networks for one allocation, rebuilt from the validated text."""
        protected = tuple(
            self._scope(item)
            for item in SchemaRules.require_protected_items(request.protected_prefixes, ProtectedPrefix)
        )
        return PlanningInputs(
            source_prefix=request.source_prefix,
            pool_prefix=request.pool_prefix,
            collision_domain=SchemaRules.validate_collision_domain(request.collision_domain),
            source_network=SchemaRules.parse_canonical_cidr(request.source_prefix, "Source prefix"),
            pool_network=SchemaRules.parse_canonical_cidr(request.pool_prefix, "Pool prefix"),
            protected=protected,
        )

    @staticmethod
    def _scope(item: ProtectedPrefix) -> ScopedNetwork:
        """Rebuild one protected prefix and its collision domain from the text fields."""
        return ScopedNetwork(
            collision_domain=SchemaRules.validate_collision_domain(item.collision_domain),
            network=SchemaRules.parse_canonical_cidr(item.cidr, "Protected prefix"),
        )
