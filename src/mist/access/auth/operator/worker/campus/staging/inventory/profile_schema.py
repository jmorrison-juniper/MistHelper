"""Share the immutable gateway profile contract without importing the submission code."""

import json
import logging
from dataclasses import asdict, dataclass
from typing import ClassVar

from src.interfaces.campus_clone.discovery.site.devices.schema.routers import RouterPair
from src.interfaces.campus_clone.planning.addressing.placement.preview import LabPreview
from src.interfaces.campus_clone.planning.composition import GatewayPairComposition
from src.interfaces.campus_clone.planning.routing.gateway.schema import FabricDocument
from src.mist.access.auth.operator.worker.campus.staging.schema import ProfileAction, ProfileRequest

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class ProfileReview:
    """Expose only the two selected router projections, not the private lab inventory."""

    request: ProfileRequest
    source: tuple[str, str]
    destination: tuple[str, str]
    prefixes: tuple[tuple[str, str], ...]
    actions: tuple[ProfileAction, ProfileAction]
    warning: ClassVar[str] = (
        "Warning: Another client can create a conflict after each check. One profile can succeed without the other. "
        "Only explicit routing and local Layer 3 dependencies are included. No organization access policy is copied. "
        "No device assignment occurs. These profiles do not verify connectivity or active routing."
    )

    @staticmethod
    def translate(
        request: ProfileRequest, pair: RouterPair, preview: LabPreview
    ) -> tuple[ProfileAction, ProfileAction]:
        """Discard source device IDs and keep each router's policy dictionary in its own body."""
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

    def public(self) -> dict[str, object]:
        """Give both clients one canonical shape for independent comparison."""
        return {
            "request": asdict(self.request),
            "source": list(self.source),
            "destination": list(self.destination),
            "prefixes": [list(item) for item in self.prefixes],
            "bodies": [action.body for action in self.actions],
        }
