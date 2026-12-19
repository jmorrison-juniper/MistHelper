"""Connect read-only identity and discovery records to the CLI selection."""

from __future__ import annotations

import logging

from mistapi import APISession
from mistapi.api.v1.sites import sites as site_api

from src.interfaces.campus_clone.cli.models import CloneSelection, OperatorContext, SelectionOutcome, SelectionStatus
from src.interfaces.campus_clone.cli.requests.component_selection import ComponentSelectionCli
from src.interfaces.campus_clone.cli.requests.device_selection import DeviceSelectionCli
from src.interfaces.campus_clone.cli.selector import CloneSelectionCli, DiscoveryProviders, SelectionConsole
from src.interfaces.campus_clone.discovery.identity.composition import IdentityDiscoveryComposition
from src.interfaces.campus_clone.discovery.identity.schema.errors import IdentityDiscoveryError
from src.interfaces.campus_clone.discovery.identity.schema.records import MspGrant
from src.interfaces.campus_clone.discovery.msp_orgs.composition import MspOrgDiscoveryComposition
from src.interfaces.campus_clone.discovery.site.devices.schema.errors import SiteDeviceInventoryError
from src.interfaces.campus_clone.discovery.site.devices.schema.inputs import DeviceInventoryBounds
from src.interfaces.campus_clone.discovery.site.devices.wiring import build_site_device_inventory
from src.interfaces.campus_clone.discovery.site.site_list.composition import SiteDiscoveryComposition
from src.interfaces.campus_clone.discovery.site.site_ownership import SiteOwnershipError, SiteOwnershipVerifier
from src.interfaces.campus_clone.domain.device_selection import Device, DeviceSelector

LOGGER = logging.getLogger(__name__)


class ReadOnlySelection:
    """Compose the SDK readers and the selector without authorizing any write."""

    def __init__(self, session: APISession, console: SelectionConsole) -> None:
        """Store the session and console for a single selection."""
        self._session = session
        self._console = console

    def run(self) -> SelectionOutcome:
        """Read identity evidence, then select scopes through read-only SDK calls."""
        LOGGER.info("Starting read-only identity and scope discovery")
        try:
            identity = IdentityDiscoveryComposition().discovery().discover(self._session)
            msps = self._msp_rows(identity.grants)
        except IdentityDiscoveryError:
            LOGGER.error("Identity evidence could not be validated")
            return SelectionOutcome(status=SelectionStatus.FAILED, reason="Mist identity could not be validated.")
        context = OperatorContext(operator_identity=identity.admin_id, mist_session=self._session)
        providers = DiscoveryProviders(list_msp_orgs=self._org_rows, list_org_sites=self._site_rows)
        outcome = CloneSelectionCli(context, msps, providers, self._console).run()
        if outcome.selection is not None:
            selection = outcome.selection
            verifier = SiteOwnershipVerifier(lambda site_id: site_api.getSiteInfo(self._session, site_id))
            try:
                verifier.verify_pair(
                    (selection.source_site.scope_id, selection.source_org.scope_id),
                    (selection.destination_site.scope_id, selection.destination_org.scope_id),
                )
            except SiteOwnershipError:
                LOGGER.error("The selected site ownership could not be verified")
                self._console.show("The selected site ownership could not be verified. No selection was accepted.")
                return SelectionOutcome(
                    status=SelectionStatus.FAILED, reason="Selected site ownership is not verified."
                )
            return ReadOnlyDeviceSelection(self._session, self._console).run(selection)
        LOGGER.debug("Read-only selection ended with status %s", outcome.status.value)
        return outcome

    @staticmethod
    def _msp_rows(grants: tuple[MspGrant, ...]) -> list[dict[str, str]]:
        """Group roles by MSP and reject conflicting reported names."""
        names: dict[str, str | None] = {}
        for grant in grants:
            key = grant.msp_id.lower()
            previous = names.get(key)
            if previous is not None and grant.name is not None and previous != grant.name:
                raise IdentityDiscoveryError("Mist identity has conflicting MSP names")
            names[key] = previous if previous is not None else grant.name
        return [{"id": key, "name": name if name is not None else "[Name not reported]"} for key, name in names.items()]

    def _require_session(self, session: object) -> None:
        """Reject a provider call that substitutes another session."""
        if session is not self._session:
            raise ValueError("The selection session changed")

    def _org_rows(self, session: object, msp_id: str) -> list[dict[str, str]]:
        """Convert validated organization records to selector rows."""
        self._require_session(session)
        result = MspOrgDiscoveryComposition().discovery().discover(self._session, msp_id)
        return [{"id": org.org_id, "name": org.name} for org in result.orgs]

    def _site_rows(self, session: object, org_id: str) -> list[dict[str, str]]:
        """Convert validated site records without inventing a missing name."""
        self._require_session(session)
        result = SiteDiscoveryComposition().discovery().discover(self._session, org_id)
        return [
            {"id": site.site_id, "org_id": site.org_id, "name": site.name if site.name else "[Name not reported]"}
            for site in result.sites
        ]


class ReadOnlyDeviceSelection:
    """Connect source device discovery and selection without permitting writes."""

    def __init__(self, session: APISession, console: SelectionConsole) -> None:
        """Store the session and console for this selection."""
        self._session = session
        self._console = console

    def run(self, selection: CloneSelection) -> SelectionOutcome:
        """Read source device candidates and return the operator's selection."""
        try:
            inventory = build_site_device_inventory().discover(
                self._session, selection.source_site.scope_id, DeviceInventoryBounds()
            )
        except SiteDeviceInventoryError:
            LOGGER.error("The source device inventory could not be read")
            self._console.show("The source device inventory could not be read. No selection was accepted.")
            return SelectionOutcome(status=SelectionStatus.FAILED, reason="Source device inventory is unavailable.")
        devices = tuple(Device(record.device_id, record.device_type, record.site_id) for record in inventory.devices)
        outcome = DeviceSelectionCli(self._console, DeviceSelector().resolve).run(
            selection.source_site.scope_id, devices
        )
        if outcome.status is not SelectionStatus.SELECTED:
            return SelectionOutcome(status=outcome.status, reason=outcome.reason)
        components = ComponentSelectionCli(self._console).run()
        if components.status is SelectionStatus.SELECTED:
            self._show_summary(selection, outcome.device_ids, components.components)
        return SelectionOutcome(
            status=components.status,
            reason=components.reason,
            selection=selection if components.status is SelectionStatus.SELECTED else None,
            selected_devices=outcome.device_ids if components.status is SelectionStatus.SELECTED else (),
            selected_components=components.components,
        )

    def _show_summary(self, selection: CloneSelection, devices: tuple[str, ...], components: tuple[str, ...]) -> None:
        """Show the combined selection without presenting it as an approved plan."""
        LOGGER.info("Displaying the read-only selection summary")
        self._console.show("Selection summary:")
        self._console.show(f"MSP: {selection.msp.name} ({selection.msp.scope_id})")
        self._console.show(f"Source organization: {selection.source_org.name} ({selection.source_org.scope_id})")
        self._console.show(f"Source site: {selection.source_site.name} ({selection.source_site.scope_id})")
        self._console.show(
            f"Destination organization: {selection.destination_org.name} ({selection.destination_org.scope_id})"
        )
        self._console.show(
            f"Destination site: {selection.destination_site.name} ({selection.destination_site.scope_id})"
        )
        for device in devices:
            self._console.show(f"Selected device: {device}")
        self._console.show(f"Requested components: {', '.join(components)}")
        self._console.show("This selection is not a clone plan and does not authorize writes.")
        LOGGER.debug("Displayed %d devices and %d requested components", len(devices), len(components))
