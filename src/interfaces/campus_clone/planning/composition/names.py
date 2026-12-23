"""Check proposed template names against one explicit inventory per device family."""

import logging
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from unicodedata import normalize

from src.interfaces.campus_clone.planning.routing.gateway.schema import TemplateReferenceError
from src.interfaces.campus_clone.planning.routing.network import NetworkFields
from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames

LOGGER = logging.getLogger(__name__)


class TemplateNameConflict(TemplateReferenceError):
    """Identify an actual intersection, not a failure to verify the inventory."""


@dataclass(frozen=True, slots=True, repr=False)
class GatewayTenants:
    """Bind each tenant to exactly one local network and preserve its ordered matches."""

    type Networks = Mapping[str, dict[str, object]]
    entries: tuple[tuple[str, NetworkFields.Tenants], ...]

    @classmethod
    def read(cls, networks: Networks) -> GatewayTenants:
        """Check the entire namespace before a policy can refer to any tenant."""
        LOGGER.info("Checking gateway tenant names and address limits.")
        entries = []
        remaining = 256
        for name, network in networks.items():
            if "tenants" not in network:
                continue
            matches = NetworkFields.Tenants.read(network, remaining)
            remaining -= sum(len(values) for _, values in matches.entries)
            entries.append((name, matches))  # Preserve an explicit empty map.
        result = cls(tuple(entries))
        names = [*networks, *result.names()]
        if len({TemplateNames.key(name) for name in names}) != len(names):
            raise TemplateReferenceError("Remove ambiguous gateway tenant or network names.")
        LOGGER.debug("Checked %d gateway tenant matches.", 256 - remaining)
        return result

    def names(self) -> tuple[str, ...]:
        """Retain duplicates until the template namespace check completes."""
        return tuple(name for _, matches in self.entries for name, _ in matches.entries)

    def project(self, sources: Networks, targets: Networks) -> dict[str, dict[str, dict[str, list[str]]]]:
        """Use the same parent range for validation, then use its lab allocation for translation."""
        LOGGER.info("Checking gateway tenant matches against their parent networks.")
        result = {}
        for network, matches in self.entries:
            result[network] = matches.project(sources[network], targets[network])
        LOGGER.debug("Checked tenant maps on %d gateway networks.", len(result))
        return result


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
