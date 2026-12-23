"""Share the immutable device profile contract without importing the submission code."""

import json
import logging
from dataclasses import asdict, dataclass

from src.interfaces.campus_clone.discovery.site.devices.behavior.switch_interfaces import SwitchInterfaces
from src.interfaces.campus_clone.discovery.site.devices.schema.routers import RouterPair
from src.interfaces.campus_clone.planning.addressing.placement.preview import LabPreview
from src.interfaces.campus_clone.planning.composition import GatewayPairComposition
from src.interfaces.campus_clone.planning.routing.gateway.schema import FabricDocument
from src.mist.access.auth.operator.worker.campus.staging.schema import ProfileAction, ProfileRequest

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class ProfileReview:
    """Expose only the selected device projections, not the private lab inventory."""

    request: ProfileRequest
    source: tuple[str, str]
    destination: tuple[str, str]
    prefixes: tuple[tuple[str, str], ...]
    actions: tuple[ProfileAction, ...]

    @property
    def warning(self) -> str:
        """State which settings the operator can approve for this type."""
        if self.request.kind == "switch":
            return (
                "Warning: Another client can create a conflict after each check. Some profiles can succeed alone. "
                "Only additional static interfaces and their local networks are included. "
                "No device assignment, management change, port change, or EVPN deployment occurs."
            )
        return (
            "Warning: Another client can create a conflict after each check. "
            "One profile can succeed without the other. Only explicit routing and local Layer 3 dependencies "
            "are included. No organization access policy is copied. No device assignment occurs. "
            "These profiles do not verify connectivity or active routing."
        )

    @staticmethod
    def translate(
        request: ProfileRequest, pair: RouterPair | SwitchInterfaces, preview: LabPreview
    ) -> tuple[ProfileAction, ...]:
        """Discard source device IDs and keep each router's policy dictionary in its own body."""
        if isinstance(pair, SwitchInterfaces):
            return ProfileReview._switches(request, pair, preview)
        if request.kind != "gateway":
            raise ValueError("The routing evidence does not match the requested profiles.")
        LOGGER.info("Building two gateway profiles from the selected routing comparison.")
        fabric = FabricDocument.parse(json.loads(preview.routing)["fabric"])
        routes = GatewayPairComposition(preview.prefixes).device_routes(pair.rows(), fabric)
        actions = []
        for scope, route in zip(request.targets(), routes, strict=True):
            route.pop("id")  # Mist assigns the destination ID. A source device is never an assignment target.
            body = {**route, "name": scope.name, "type": "gateway", "networks": fabric.networks}
            actions.append(ProfileAction(scope, json.dumps(body, sort_keys=True, allow_nan=False)))
        LOGGER.debug("Built %d gateway profile bodies.", len(actions))
        return actions[0], actions[1]

    @staticmethod
    def _switches(
        request: ProfileRequest, interfaces: SwitchInterfaces, preview: LabPreview
    ) -> tuple[ProfileAction, ...]:
        """Include only the local VLAN and address families that each static interface needs."""
        LOGGER.info("Building independent switch profiles from the reviewed interface maps.")
        if request.kind != "switch" or tuple(key for key, _ in interfaces.devices) != request.members:
            raise ValueError("The selected switch order changed.")
        fabric = FabricDocument.parse(json.loads(preview.routing)["fabric"])
        prefixes = dict(preview.prefixes)
        translated = interfaces.translate(list(fabric.networks), prefixes)
        actions = []
        for scope, (identifier, addresses) in zip(request.targets(), interfaces.devices, strict=True):
            settings = translated[identifier]
            if not settings or not addresses:
                raise ValueError("Every switch requires an explicit static interface.")
            networks = {}
            for address in addresses:
                fields = {"subnet" + suffix: prefixes[subnet] for suffix, subnet in address.subnets}
                networks[address.name] = {"vlan_id": address.vlan, **fields}
            body = {"name": scope.name, "type": "switch", "networks": networks, "other_ip_configs": settings}
            actions.append(ProfileAction(scope, json.dumps(body, sort_keys=True, allow_nan=False)))
        LOGGER.debug("Built %d switch profile bodies.", len(actions))
        return tuple(actions)

    def public(self) -> dict[str, object]:
        """Give both clients one canonical shape for independent comparison."""
        return {
            "request": asdict(self.request),
            "source": list(self.source),
            "destination": list(self.destination),
            "prefixes": [list(item) for item in self.prefixes],
            "bodies": [action.body for action in self.actions],
        }
