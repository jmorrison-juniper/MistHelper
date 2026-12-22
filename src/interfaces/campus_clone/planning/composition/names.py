"""Check proposed template names against one explicit inventory per device family."""

import logging
from collections.abc import Collection
from unicodedata import normalize

from src.interfaces.campus_clone.planning.routing.gateway.schema import TemplateReferenceError
from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames

LOGGER = logging.getLogger(__name__)


class TemplateNameConflict(TemplateReferenceError):
    """Identify an actual intersection, not a failure to verify the inventory."""


class TemplateNames:
    """Apply the same collision rule to supplied names and the worker's fresh inventory."""

    @staticmethod
    def key(name: str) -> str:
        """Use the same spelling rules for conflict detection and recovery."""
        return normalize("NFKC", name).casefold().strip()

    @classmethod
    def _keys(cls, names: Collection[str]) -> set[str]:
        """Compare normalized names without changing the spelling sent to Mist."""
        if len(names) > 1000 or not NetworkReferenceNames.labels(list(names)):
            raise TemplateReferenceError("Supply up to 1000 valid destination template names per device type.")
        keys = {cls.key(name) for name in names}
        if len(keys) != len(names) or "" in keys:
            raise TemplateReferenceError("Remove ambiguous template names before review.")
        return keys

    @classmethod
    def require_free(cls, family: str, proposed: Collection[str], existing: list[str]) -> None:
        """Reject any collision before returning even an independent partial translation."""
        LOGGER.info("Checking the proposed %s template names.", family)
        if cls._keys(proposed).intersection(cls._keys(existing)):
            LOGGER.error("A destination %s template name conflicts with the proposal.", family)
            raise TemplateNameConflict(f"The destination already has a {family} template name in this plan.")
        LOGGER.debug("Checked %d proposals against %d template names.", len(proposed), len(existing))

    @classmethod
    def check(cls, proposed: dict[str, set[str]], inventory: object) -> None:
        """Require explicit lists for exactly the families in the preview."""
        families = {family for family, names in proposed.items() if names}
        if not isinstance(inventory, dict) or set(inventory) != families:
            raise TemplateReferenceError("Supply destination template names for each selected device type.")
        for family in sorted(families):
            names = inventory[family]
            if not isinstance(names, list):
                raise TemplateReferenceError("Supply each destination template name list as an array.")
            cls.require_free(family, proposed[family], names)
