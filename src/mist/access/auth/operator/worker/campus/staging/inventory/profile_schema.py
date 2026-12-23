"""Share the immutable device profile contract without importing the submission code."""

import json
import logging
from dataclasses import asdict, dataclass

from src.interfaces.campus_clone.discovery.site.devices.behavior.switch_interfaces import SwitchInterfaces
from src.interfaces.campus_clone.discovery.site.devices.schema.routers import RouterPair
from src.interfaces.campus_clone.planning.addressing.placement.preview import LabPreview
from src.interfaces.campus_clone.planning.composition import GatewayPairComposition
from src.interfaces.campus_clone.planning.routing.gateway.schema import FabricDocument
from src.mist.access.auth.operator.worker.campus.staging.schema import (
    PairedReview,
    ProfileAction,
    ProfileRequest,
    SiteProfileRequest,
    SwitchScope,
)

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class ProfileDevices:
    """Keep both source projections together until the worker verifies their shared map."""

    switches: SwitchInterfaces | None
    routers: RouterPair | None

    @staticmethod
    def label(count: int, *, combined: bool) -> str:
        """Use the same switch count and device types in the offer and final decision."""
        switches = f"{count} unattached switch profile" + ("s" if count != 1 else "")
        return switches + " and two unattached gateway profiles" if combined else switches

    def check(self, request: ProfileRequest) -> None:
        """Prevent a partial projection or a changed order from dropping an approved device."""
        switches = tuple(key for key, _ in self.switches.devices) if self.switches else ()
        routers = tuple(row["id"] for row in self.routers.rows()) if self.routers else ()
        if (
            switches != (request.members if request.kind != "gateway" else ())
            or switches + routers != request.identifiers
        ):
            raise ValueError("The selected profile devices changed.")


@dataclass(frozen=True, slots=True, repr=False)
class ProfileReview:
    """Expose only the selected device projections, not the private lab inventory."""

    request: ProfileRequest
    source: tuple[str, str]
    destination: tuple[str, str]
    prefixes: tuple[tuple[str, str], ...]
    actions: tuple[ProfileAction, ...]
    templates: PairedReview | None = None

    def __post_init__(self) -> None:
        """Require identical scopes, names, and translations across the two reviews."""
        if isinstance(self.request, SiteProfileRequest):
            if self.templates is None or self.templates.switch.request != self.request.template_request():
                raise ValueError("The site and profile requests differ.")
            first = self.templates.switch
            if (self.source, self.destination, self.prefixes) != (first.source, first.destination, first.prefixes):
                raise ValueError("The site and profile maps differ.")
        elif self.templates is not None:
            raise ValueError("A profile decision cannot create a site.")

    @property
    def warning(self) -> str:
        """State which settings the operator can approve for this type."""
        if self.templates is not None:
            return (
                "Warning: Another client can create a conflict after each check. Successful creations remain. "
                "The worker creates unattached profiles first, then both templates. Only two verified templates "
                "permit the new site. The site can inherit organization defaults. No device moves or receives "
                "a profile. This does not deploy EVPN or verify connectivity."
            )
        if self.request.kind == "combined":
            return (
                "Warning: Another client can create a conflict after each check. Some profiles can succeed alone. "
                "All profiles use one address map. Only switch static interfaces, gateway routing, and local "
                "network dependencies are included. No assignments, port changes, management changes, "
                "organization access policies, or EVPN deployment occur."
            )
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
    def translate(request: ProfileRequest, devices: ProfileDevices, preview: LabPreview) -> tuple[ProfileAction, ...]:
        """Use the same validated prefix map for all numbered targets."""
        devices.check(request)
        fabric = FabricDocument.parse(json.loads(preview.routing)["fabric"])
        targets = request.targets()
        actions: tuple[ProfileAction, ...] = ()
        if devices.switches:
            actions = ProfileReview._switches(targets[: len(request.members)], devices.switches, preview, fabric)
        if devices.routers:
            actions += ProfileReview._gateways(targets[-2:], devices.routers, preview, fabric)
        return actions

    @staticmethod
    def _gateways(
        targets: tuple[SwitchScope, ...], pair: RouterPair, preview: LabPreview, fabric: FabricDocument
    ) -> tuple[ProfileAction, ...]:
        """Discard source device IDs and keep each router's policy dictionary in its own body."""
        LOGGER.info("Building two gateway profiles from the selected routing comparison.")
        routes = GatewayPairComposition(preview.prefixes).device_routes(pair.rows(), fabric)
        actions = []
        for scope, route in zip(targets, routes, strict=True):
            route.pop("id")  # Mist assigns the destination ID. A source device is never an assignment target.
            route.setdefault("networks", fabric.networks)  # Keep the device-specific tenant matches when present.
            actions.append(ProfileAction.build(scope, "gateway", route))
        LOGGER.debug("Built %d gateway profile bodies.", len(actions))
        return actions[0], actions[1]

    @staticmethod
    def _switches(
        targets: tuple[SwitchScope, ...], interfaces: SwitchInterfaces, preview: LabPreview, fabric: FabricDocument
    ) -> tuple[ProfileAction, ...]:
        """Include only the local VLAN and address families that each static interface needs."""
        LOGGER.info("Building independent switch profiles from the reviewed interface maps.")
        prefixes = dict(preview.prefixes)
        translated = interfaces.translate(list(fabric.networks), prefixes)
        actions = []
        for scope, (identifier, addresses) in zip(targets, interfaces.devices, strict=True):
            settings = translated[identifier]
            if not settings or not addresses:
                raise ValueError("Every switch requires an explicit static interface.")
            networks = {}
            for address in addresses:
                fields = {"subnet" + suffix: prefixes[subnet] for suffix, subnet in address.subnets}
                networks[address.name] = {"vlan_id": address.vlan, **fields}
            actions.append(ProfileAction.build(scope, "switch", {"networks": networks, "other_ip_configs": settings}))
        LOGGER.debug("Built %d switch profile bodies.", len(actions))
        return tuple(actions)

    def public(self) -> dict[str, object]:
        """Give both clients one canonical shape for independent comparison."""
        result: dict[str, object] = {
            "request": asdict(self.request),
            "source": list(self.source),
            "destination": list(self.destination),
            "prefixes": [list(item) for item in self.prefixes],
            "bodies": [action.body for action in self.actions],
        }
        if self.templates:
            result["switch"] = asdict(self.templates.switch)
            result["gateway"] = asdict(self.templates.gateway)
        return result
