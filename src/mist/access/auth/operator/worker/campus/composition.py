"""Compose bounded campus GET requests inside the authenticated worker."""

import logging
from dataclasses import dataclass

from mistapi import APISession
from mistapi.api.v1.orgs.sites import listOrgSites
from mistapi.api.v1.sites.devices import listSiteDevices
from mistapi.api.v1.sites.setting import getSiteSetting
from mistapi.api.v1.sites.sites import getSiteInfo
from requests import RequestException

from src.interfaces.campus_clone.discovery.evpn.site import FabricPools, SiteFabric, SwitchIndex
from src.interfaces.campus_clone.discovery.inventory_pages.composition import NetworkInventoryComposition
from src.interfaces.campus_clone.discovery.msp_orgs.composition import MspOrgDiscoveryComposition
from src.interfaces.campus_clone.discovery.site.devices.behavior.inventory import (
    DeviceListFunction,
    DeviceQuery,
    SiteDeviceInventory,
)
from src.interfaces.campus_clone.discovery.site.devices.behavior.page_validator import (
    ConfigurationPage,
    ManagementIndex,
    RouterIndex,
)
from src.interfaces.campus_clone.discovery.site.devices.rules.management import ServerRanges
from src.interfaces.campus_clone.discovery.site.devices.schema.inputs import DeviceInventoryBounds
from src.interfaces.campus_clone.discovery.site.devices.schema.routers import RouterPair
from src.interfaces.campus_clone.discovery.site.site_list.composition import SiteDiscoveryComposition
from src.interfaces.campus_clone.discovery.site.site_ownership import SiteOwnershipVerifier, VerifiedSite
from src.interfaces.campus_clone.discovery.site.template_references import DirectAssignments
from src.interfaces.campus_clone.planning.composition.networks import NetworkObservation
from src.mist.access.auth.operator.identity.errors import OperatorAuthenticationError
from src.mist.access.auth.operator.identity.identity import OperatorIdentity
from src.mist.access.auth.operator.worker.campus.grants import OperatorGrants
from src.mist.access.auth.operator.worker.campus.schema import AccessDenied, CampusRequest, CampusRows, TemplateRefusal
from src.mist.access.auth.operator.worker.campus.templates import Record, TemplateReads

LOGGER = logging.getLogger(__name__)


class ScopeReads:
    """Recheck the complete parent chain for each organization or device page."""

    def __init__(self, session: APISession, grants: OperatorGrants) -> None:
        """Retain no prior discovery result between requests."""
        self._session = session
        self._grants = grants

    def organizations(self, msp: str) -> CampusRows:
        """Use only the selected MSP list, even when another grant permits the organization."""
        self._grants.require_msp(msp)
        result = MspOrgDiscoveryComposition().discovery().discover(self._session, msp)
        return CampusRows(tuple((org.org_id.lower(), org.name) for org in result.orgs))

    def sites(self, msp: str, organization: str, *assignments: DirectAssignments) -> CampusRows:
        """Require a current MSP membership check before each organization GET."""

        def page_read(
            mist_session: APISession, org_id: str, limit: int | None = None, page: int | None = None
        ) -> object:
            """Do not reuse a previous page's permission."""
            if mist_session is not self._session or org_id != organization:
                raise AccessDenied
            if organization not in dict(self.organizations(msp).entries):
                raise AccessDenied
            response = listOrgSites(mist_session, org_id, limit=limit, page=page)
            for family in assignments:
                family.capture(response)  # Both lab families must describe the same page.
            return response

        result = SiteDiscoveryComposition(page_read).discovery().discover(self._session, organization)
        return CampusRows(tuple((site.site_id.lower(), site.name) for site in result.sites))

    def verify_site(self, msp: str, organization: str, site: str) -> VerifiedSite:
        """Require the current MSP grant, organization membership, site list, and site owner."""
        if site not in dict(self.sites(msp, organization).entries):
            raise AccessDenied
        detail = getSiteInfo(self._session, site)
        if detail.proxy_error is not False or detail.next:
            raise AccessDenied
        return SiteOwnershipVerifier(lambda _: detail).verify(site, organization)

    def networks(self, request: CampusRequest) -> dict[str, object]:
        """Release only supported comparison fields after a final check of the selected site."""
        msp, organization, site = request.scope

        def authorize(org_id: str) -> None:
            """Do not use organization access from another site or MSP."""
            if org_id != organization:
                raise AccessDenied
            self.verify_site(msp, organization, site)

        reader = NetworkInventoryComposition(self._session).discovery(authorize)
        result = reader.discover(organization, page_size=100, max_pages=2, max_networks=200)
        authorize(organization)
        rows = [NetworkObservation.project(item.resource_id, item.configuration()) for item in result.networks]
        return request.site_report({"rows": rows, "blocked": list(result.blocked_network_ids)})

    def _device_reader(self, scope: tuple[str, ...], *, admin: bool) -> DeviceListFunction:
        """Require the original site and the correct permission before each page."""
        msp, organization, site = scope

        def page_read(mist_session: APISession, site_id: str, query: DeviceQuery) -> object:
            """A caller-supplied site UUID alone cannot establish ownership."""
            if mist_session is not self._session or site_id != site or query["type"] != "all":
                raise AccessDenied
            self.verify_site(msp, organization, site)
            if admin:
                self._grants.current(admin_msp=msp)
            return listSiteDevices(mist_session, site_id, type="all", limit=query["limit"], page=query["page"])

        return page_read

    def check_switches(self, scope: tuple[str, ...], index: SwitchIndex) -> None:
        """Give a private build the same complete device pages under a fresh administrator grant."""
        reader = SiteDeviceInventory(self._device_reader(scope, admin=True), index.validate_page)
        reader.discover(self._session, scope[2], DeviceInventoryBounds())

    def management(self, scope: tuple[str, ...], *, admin: bool) -> frozenset[str]:
        """Require current access on both sides of the site settings read."""
        msp, organization, site = scope

        def authorize() -> None:
            """A device page does not prove that the operator still holds the selected grant."""
            self.verify_site(msp, organization, site)
            if admin:
                self._grants.current(admin_msp=msp)

        index = ManagementIndex(organization)
        reader = SiteDeviceInventory(self._device_reader(scope, admin=admin), index.validate_page)
        reader.discover(self._session, site, DeviceInventoryBounds())
        authorize()
        LOGGER.info("Checking the lab site DNS and NTP addresses.")
        settings = Record.detail(getSiteSetting(self._session, site))
        if settings.get("site_id") != site or settings.get("org_id") != organization:
            raise AccessDenied
        index.prefixes.update(ServerRanges.collect(settings))
        authorize()
        LOGGER.debug("Checked %d distinct lab management and server ranges.", len(index.prefixes))
        return frozenset(index.prefixes)

    def routers(self, request: CampusRequest) -> dict[str, object]:
        """Release the two requested gateway projections only after the final site check."""
        scope, identifiers = request.scope[:3], request.scope[3:]
        msp, organization, site = scope
        index = RouterIndex(organization, identifiers)
        reader = SiteDeviceInventory(self._device_reader(scope, admin=False), index.validate_page)
        reader.discover(self._session, site, DeviceInventoryBounds())
        self.verify_site(msp, organization, site)
        rows = [index.rows.get(identifier) for identifier in identifiers]
        try:
            pair = RouterPair.checked(rows, identifiers)
        except (TypeError, RecursionError):
            raise ValueError("Invalid source gateway settings.") from None
        return request.site_report({"routers": pair.rows()})

    def devices(self, request: CampusRequest) -> dict[str, object]:
        """Check the site list and detail before each all-device GET."""
        if request.name == "router_plan":
            return self.routers(request)
        if request.name == "management_prefixes":
            return request.site_report({"prefixes": sorted(self.management(request.scope, admin=False))})
        msp, organization, site = request.scope
        if request.name == "fabric_prefixes":
            pools = FabricPools.laboratory(self._session, lambda: self.verify_site(msp, organization, site))
            return request.site_report({"prefixes": sorted(pools.protected_prefixes())})
        page_read = self._device_reader(request.scope, admin=False)
        if request.name in {"fabric", "fabric_plan", "fabric_interfaces", "fabric_targets"}:
            return self._fabric(request, page_read)
        reader = SiteDeviceInventory(page_read, ConfigurationPage(organization).validate_page)
        result = reader.discover(self._session, site, DeviceInventoryBounds())
        rows = [
            {"id": item.device_id.lower(), "type": item.device_type, "model": item.model} for item in result.devices
        ]
        return CampusRows.bounded({"ok": True, "rows": rows})

    def _fabric(self, request: CampusRequest, page_read: DeviceListFunction) -> dict[str, object]:
        """Use one device inventory for selected addresses, models, and EVPN membership."""
        msp, organization, site = request.scope
        interfaces = request.switches if request.name == "fabric_interfaces" else ()
        index = SwitchIndex(organization, interfaces)
        reader = SiteDeviceInventory(page_read, index.validate_page)
        result = reader.discover(self._session, site, DeviceInventoryBounds())
        fabric = SiteFabric.read(
            self._session, lambda: self.verify_site(msp, organization, site), require_paging=request.name != "fabric"
        )
        reply = fabric.project(result, index)
        if request.name == "fabric_targets":
            pools = FabricPools.organization(self._session, lambda: self.verify_site(msp, organization, site))
            index.require_targets(request.switches, pools.details)
            reply.update(targets=list(request.switches), org_id=organization)
        elif request.name != "fabric":
            options = FabricPools(fabric.details).options()
            reply["options"] = options
            reply["dependencies"] = index.dependencies(fabric.details, options)
        if interfaces:
            reply.update(index.interfaces.verified(reply["rows"]))
        return CampusRows.bounded(reply)


@dataclass(frozen=True, repr=False)
class CampusReads:
    """Project one validated request or return a fixed reason without partial data."""

    _session: APISession
    _operator: OperatorIdentity

    def run(self, message: object) -> dict[str, object]:
        """Reject unknown fields before the first GET and withhold failed results."""
        try:
            request = CampusRequest.parse(message)
        except ValueError:
            LOGGER.error("Rejected an invalid campus selection request.")
            return {"ok": False, "reason": "invalid_campus_request"}
        LOGGER.info("Reading campus selection choices for %s.", request.name)
        try:
            reply = self._read(request)
        except (AccessDenied, OperatorAuthenticationError):
            LOGGER.error("Campus operator or selected scope no longer matches.")
            return {"ok": False, "reason": "campus_access_denied"}
        except TemplateRefusal as refusal:
            LOGGER.error("The selected template failed the %s check.", refusal.reason)
            return refusal.reply()
        except (ValueError, OSError, RequestException) as error:
            LOGGER.error("Campus selection read failed with %s.", type(error).__name__)
            return {"ok": False, "reason": "campus_read_failed"}
        LOGGER.debug("Prepared the bounded campus reply for %s.", request.name)
        return reply

    def _read(self, request: CampusRequest) -> dict[str, object]:
        """Dispatch only command shapes checked by the request schema."""
        grants = OperatorGrants(self._session, self._operator)
        if request.name == "msps":
            return grants.current().reply()
        scope = ScopeReads(self._session, grants)
        if request.name == "organizations":
            return scope.organizations(request.scope[0]).reply()
        if request.name == "sites":
            return scope.sites(request.scope[0], request.scope[1]).reply()
        if request.name in {"templates", "template_prefixes", "switch_plan", "gateway_plan", "service_check"}:
            return TemplateReads(self._session, scope.sites).project(request)
        if request.name == "networks":
            return scope.networks(request)
        if request.name in {
            "devices",
            "fabric",
            "fabric_plan",
            "fabric_interfaces",
            "fabric_targets",
            "management_prefixes",
            "fabric_prefixes",
            "router_plan",
        }:
            return scope.devices(request)
        raise ValueError("Unsupported campus read.")
