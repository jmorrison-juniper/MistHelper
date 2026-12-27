"""Compare supplied device pairs without inferring live ownership or hardware compatibility."""

import logging
from dataclasses import dataclass

from src.interfaces.campus_clone.discovery.evpn.schemas.foundation.codes import SWITCH_ROLES
from src.interfaces.campus_clone.discovery.site.devices.rules.field_rules import MODEL_PATTERN
from src.interfaces.campus_clone.planning.routing.gateway.schema import TemplateReferenceError
from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames

LOGGER = logging.getLogger(__name__)
MAPPABLE_ROLES = SWITCH_ROLES - {"none"}


@dataclass(frozen=True, repr=False)
class DeviceProfile:
    """Use a local alias instead of a Mist identifier or a management address."""

    name: str
    family: str
    model: str
    role: str | None

    @classmethod
    def parse(cls, record: object) -> DeviceProfile:
        """Only switch profiles can carry an EVPN role."""
        if not isinstance(record, dict) or record.get("type") not in ("switch", "gateway"):
            raise TemplateReferenceError("Supply a switch or gateway for each device.")
        fields = {"name", "type", "model"}
        if record["type"] == "switch":
            fields.add("role")
            role = record.get("role")
            if not isinstance(role, str) or role not in MAPPABLE_ROLES:
                raise TemplateReferenceError("Supply a known EVPN role for each switch device.")
        if set(record) != fields or not NetworkReferenceNames.network_labels([record.get("name")]):
            raise TemplateReferenceError("Check the device fields and use an alias instead of an address.")
        model = record["model"]
        if not isinstance(model, str) or not MODEL_PATTERN.fullmatch(model):
            raise TemplateReferenceError("Supply a model code for each device.")
        return cls(record["name"], record["type"], model, record.get("role"))

    def require_match(self, target: DeviceProfile) -> None:
        """A different model needs compatibility evidence outside this preview."""
        if (self.family, self.model, self.role) != (target.family, target.model, target.role):
            raise TemplateReferenceError("Match the device type, model, and switch role in each pair.")


class DevicePairs:
    """Bind each source alias to one distinct lab alias and one supplied template."""

    @classmethod
    def preview(cls, pairs: object, names: dict[str, set[str]]) -> list[dict[str, object]]:
        """Preserve operator order but never reuse an alias on either side."""
        LOGGER.info("Checking the supplied device pairs and template references.")
        if not isinstance(pairs, list) or not 1 <= len(pairs) <= 256:
            raise TemplateReferenceError("Supply 1 to 256 device pairs or omit device_pairs.")
        seen: set[str] = set()
        result = [cls.check_pair(pair, names, seen) for pair in pairs]
        LOGGER.debug("Checked %d device pairs.", len(result))
        return result

    @staticmethod
    def check_pair(pair: object, names: dict[str, set[str]], seen: set[str]) -> dict[str, object]:
        """Separate switch and gateway template names even when their text matches."""
        if not isinstance(pair, dict) or set(pair) != {"source", "destination", "template"}:
            raise TemplateReferenceError("Supply a source, destination, and template for each device pair.")
        source = DeviceProfile.parse(pair["source"])
        target = DeviceProfile.parse(pair["destination"])
        source.require_match(target)
        aliases = {source.name.casefold(), target.name.casefold()}
        if len(aliases) != 2 or seen.intersection(aliases):
            raise TemplateReferenceError("Use each device alias only once across all pairs.")
        template = pair["template"]
        if not isinstance(template, str) or template not in names[source.family]:
            raise TemplateReferenceError("Supply a matching template for each device type.")
        seen.update(aliases)
        return pair
