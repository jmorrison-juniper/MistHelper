"""Compare explicit site references with derived template IDs inside the private worker."""

import json
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from mistapi import APISession
from mistapi.api.v1.orgs.gatewaytemplates import getOrgGatewayTemplate
from mistapi.api.v1.orgs.networktemplates import getOrgNetworkTemplate
from mistapi.api.v1.sites.gatewaytemplates import listSiteGatewayTemplatesDerived
from mistapi.api.v1.sites.networktemplates import listSiteNetworkTemplatesDerived
from mistapi.api.v1.sites.sites import getSiteInfo
from mistapi.api.v1.sites.sitetemplates import listSiteSiteTemplatesDerived

from src.interfaces.campus_clone.discovery.inventory_pages.composition import (
    NetworkInventoryComposition,
    PolicyDirectory,
)
from src.interfaces.campus_clone.discovery.inventory_pages.resources.service_policy import (
    PolicyLinks,
    ServicePolicyReferenceProjector,
)
from src.interfaces.campus_clone.discovery.site.derived_templates import (
    DerivedTemplateDiscovery,
    DerivedTemplateInventory,
)
from src.interfaces.campus_clone.discovery.site.template_references import (
    DirectAssignments,
    SiteTemplateReference,
    SiteTemplateReferenceProjector,
    SiteTemplateReferences,
)
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.composition import AssignedTemplate
from src.interfaces.campus_clone.planning.composition.names import TemplateNameConflict, TemplateNames
from src.interfaces.campus_clone.planning.composition.services import (
    ApplicationServices,
    ServiceDependencies,
    TemplateServers,
)
from src.interfaces.campus_clone.planning.composition.templates import TemplateFields
from src.interfaces.campus_clone.planning.evpn_options import EvpnOptionsError
from src.interfaces.campus_clone.planning.routing.network import NetworkFields, StaticRoutes
from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames
from src.mist.access.auth.operator.worker.campus.schema import AccessDenied, CampusRequest, CampusRows, TemplateRefusal

LOGGER = logging.getLogger(__name__)


class TemplateChecks:
    """Identify blocked settings or names only after the owner and assignment checks."""

    @staticmethod
    def _unsupported(settings: dict[str, object], switch: bool) -> None:
        """Refuse command text and switch matching rules before validation of the local networks."""
        if "additional_config_cmds" in settings:
            raise TemplateRefusal("source_commands")
        if switch and "switch_matching" in settings:
            raise TemplateRefusal("source_matching")

    @staticmethod
    def _dependencies(settings: dict[str, object], switch: bool) -> None:
        """Check VRF loopback pools with local VLANs only when the switch declares routing instances."""
        if switch and "vrf_instances" in settings:
            TemplateFields.prefixes(settings, switch=True)
        else:
            TemplateFields.networks(settings, switch)

    @classmethod
    def source(cls, settings: dict[str, object], switch: bool) -> None:
        """Keep private keys and parser exceptions outside the public failure."""
        cls._unsupported(settings, switch)
        reason = "source_switch_fields" if switch else "source_gateway_fields"
        try:
            TemplateFields.validate(settings, switch)
            if switch and "port_usages" in settings:
                reason = "source_switch_profiles"  # A profile requires valid local VLAN references.
            cls._dependencies(settings, switch)
        except TemplateServers.RelayError:
            reason = "source_gateway_relay"
        except TemplateFields.SnoopingError:
            reason = "source_switch_snooping"
        except TemplateFields.IsolationError:
            LOGGER.error("The source switch isolation check failed.")
            reason = "source_switch_isolation"
        except EvpnOptionsError:
            LOGGER.error("The source switch VRF loopback check failed.")
            reason = "source_switch_loopbacks"
        except ValueError:
            LOGGER.error("The source template failed the %s check.", reason)
        else:
            return
        raise TemplateRefusal(reason)

    @staticmethod
    def destination(family: str, name: str, inventory: tuple[tuple[str, str], ...]) -> None:
        """Withhold the inventory and the original exception on a name conflict."""
        try:
            TemplateNames.require_free(family, (name,), [existing for _, existing in inventory])
        except TemplateNameConflict:
            LOGGER.error("The destination %s template name is in use.", family)
        else:
            return
        raise TemplateRefusal(f"destination_{family}_name")

    @staticmethod
    @contextmanager
    def policies(*, source: bool = True) -> Iterator[None]:
        """Name a source rule dependency that the Mist contract cannot define. Keep a lab failure generic."""
        try:
            yield  # Run the caller's read or check inside the conversion scope.
        except PolicyLinks.OverrideError as error:
            LOGGER.error("A linked source policy rule has overrides.")
            raise TemplateRefusal("source_policy_override") from error
        except ApplicationServices.TenantError as error:
            LOGGER.error("A source policy rule names a tenant outside the gateway networks.")
            raise TemplateRefusal("source_policy_tenants") from error
        except NetworkInventoryComposition.MissingService as error:
            if not source:
                raise  # The lab must already hold each service, so a lab gap stays a generic failure.
            LOGGER.error("A source policy rule names a service with no organization record.")
            raise TemplateRefusal("source_policy_services") from error


class Record:
    """Validate template evidence before either preview or creation."""

    @staticmethod
    def detail(response: object) -> dict[str, object]:
        """Require a single successful object with no continuation."""
        if getattr(response, "status_code", None) != 200 or getattr(response, "proxy_error", None) is not False:
            raise ValueError("The template operation did not return a verified response.")
        data = getattr(response, "data", None)
        if not isinstance(data, dict) or "error" in data or getattr(response, "next", None):
            raise ValueError("The template operation returned an invalid record.")
        return data

    @staticmethod
    def name(value: object) -> str:
        """Do not display an unnamed organization, site, or template for confirmation."""
        if not isinstance(value, str) or not NetworkReferenceNames.label(value):
            raise ValueError("A campus name is missing or invalid.")
        return value

    @staticmethod
    def settings(data: dict[str, object]) -> dict[str, object]:
        """Remove only server identity and timestamps. The planner must check every other field."""
        metadata = {"id", "org_id", "created_time", "modified_time"}
        return {key: value for key, value in data.items() if key not in metadata}

    @classmethod
    def check_derived(cls, derived: dict[str, object], settings: dict[str, object], *, complete: bool = False) -> str:
        """A source without a direct assignment must prove every organization setting."""
        supplied = cls.settings(derived)
        supplied.pop("site_id", None)  # The derived reader already checked the site owner.
        expected = json.dumps(settings, sort_keys=True, allow_nan=False)
        comparison = supplied if complete else {**settings, **supplied}
        if json.dumps(comparison, sort_keys=True, allow_nan=False) != expected:
            raise ValueError("The derived template differs from its organization record.")
        return json.dumps(supplied, sort_keys=True, allow_nan=False)

    @classmethod
    def policy_links(cls, directory: PolicyDirectory, keys: tuple[str, ...], *, by_name: bool) -> PolicyLinks:
        """Require a complete, independently resolved rule with the same owner and identity."""
        records = []
        for row, derived in directory.selected(keys, by_name=by_name):
            identifier = CampusRequest.identifier(row.get("id"))
            if "site_id" in row or derived.get("id") != identifier:
                raise ValueError("The organization and site policy identities differ.")
            ServicePolicyReferenceProjector().project(row, identifier, directory.scope.org_id)
            settings = cls.settings(row)
            definition = cls.check_derived(derived, settings, complete=True)
            records.append((identifier, definition))
        return PolicyLinks(tuple(records))

    @classmethod
    def template(cls, session: APISession, scope: SiteScope, identifier: str, *, switch: bool) -> dict[str, object]:
        """Bind the returned template to the requested organization and identifier."""
        LOGGER.info("Reading the selected organization template.")
        response = (
            getOrgNetworkTemplate(session, scope.org_id, identifier)
            if switch
            else getOrgGatewayTemplate(session, scope.org_id, identifier)
        )
        data = cls.detail(response)
        if data.get("org_id") != scope.org_id or data.get("id") != identifier:
            raise AccessDenied
        LOGGER.debug("Verified the template owner and identifier.")
        return data


@dataclass(frozen=True, repr=False)
class LabTemplates:
    """Keep the full records private even when a preview needs both address families."""

    evidence: tuple[tuple[str, str, str], ...]
    prefixes: frozenset[str]

    @staticmethod
    def settings(
        derived: dict[str, object], detail: dict[str, object], switch: bool
    ) -> tuple[dict[str, object], set[str]]:
        """Accept only network settings whose address use the lab planner can verify."""
        settings = Record.settings(detail)
        specific = TemplateFields.SWITCH_CONTROLS if switch else {"type", "router_id", "ip_configs", "dhcpd_config"}
        allowed = {"name", "networks", *specific}
        allowed.update(("vrf_config", "vrf_instances", *TemplateServers.LISTS, *TemplateServers.OVERRIDES))
        if "name" not in settings or set(settings) - allowed - StaticRoutes.FAMILIES.keys():
            raise ValueError("The lab template has unsupported settings.")
        _, instances, servers = TemplateFields.validate(settings, switch)
        Record.check_derived(derived, settings)
        return settings, instances.exclusions() | StaticRoutes.read(settings).exclusions() | servers.exclusions()

    @staticmethod
    def records(
        session: APISession, scope: SiteScope, assignment: SiteTemplateReference
    ) -> tuple[tuple[str, dict[str, object]], ...]:
        """Keep the two derived endpoints separate. A router assignment is not a gateway assignment."""
        if assignment.field_name == "networktemplate_id":
            response = listSiteNetworkTemplatesDerived(session, scope.site_id)
        elif assignment.field_name == "gatewaytemplate_id":
            response = listSiteGatewayTemplatesDerived(session, scope.site_id)
        else:
            raise AccessDenied
        identifiers = DerivedTemplateDiscovery.validate_response(response, scope.site_id, scope.org_id)
        if len(identifiers) > 5 or (assignment.template_id and assignment.template_id not in identifiers):
            raise ValueError("Cannot verify all destination templates.")
        return tuple(zip(identifiers, response.data, strict=True))

    @classmethod
    def verify_source(
        cls, session: APISession, scope: SiteScope, assignment: SiteTemplateReference, original: dict[str, object]
    ) -> None:
        """A second null direct field cannot prove that the site still inherits the same template."""
        LOGGER.info("Checking the derived source after the organization template read.")
        rows = cls.records(session, scope, assignment)
        identifier = assignment.resolve(tuple(key for key, _ in rows))
        if identifier != original["id"]:
            raise AccessDenied
        Record.check_derived(rows[0][1], Record.settings(original), complete=True)
        LOGGER.debug("Verified the single derived source and all its settings.")

    @classmethod
    def pair(
        cls,
        session: APISession,
        scope: SiteScope,
        initial: SiteTemplateReferences,
        refresh: Callable[[], SiteTemplateReferences],
    ) -> tuple[LabTemplates, LabTemplates]:
        """Discard both inventories if any assignment changes between the two families."""

        def verify(field: str) -> SiteTemplateReference:
            """Use current site access for every read and compare all four assignment states."""
            if refresh() != initial:
                raise AccessDenied
            return next(item for item in initial.references if item.field_name == field)

        switches = cls._read(session, scope, lambda: verify("networktemplate_id"))
        gateways = cls._read(session, scope, lambda: verify("gatewaytemplate_id"))
        return switches, gateways

    @classmethod
    def _read(cls, session: APISession, scope: SiteScope, verify: Callable[[], SiteTemplateReference]) -> LabTemplates:
        """Require the caller's original grant and assignment before each read and after the last one."""
        assignment = verify()
        LOGGER.info("Checking the destination template assignments.")
        switch = assignment.field_name == "networktemplate_id"
        evidence = []
        prefixes: set[str] = set()
        for key, row in cls.records(session, scope, assignment):
            if verify() != assignment:
                raise AccessDenied
            settings, routes = cls.settings(row, Record.template(session, scope, key, switch=switch), switch)
            prefixes.update(TemplateFields.prefixes(settings, switch=switch))
            prefixes.update(routes)
            if "router_id" in settings:
                prefixes.add(f"{NetworkFields.address(settings['router_id'], 4)}/32")
            evidence.append((key, Record.name(settings["name"]), json.dumps(settings, sort_keys=True, allow_nan=False)))
        if verify() != assignment:
            raise AccessDenied
        LOGGER.debug("Checked %d destination templates.", len(evidence))
        return cls(tuple(evidence), frozenset(prefixes))


@dataclass(frozen=True, repr=False)
class TemplateEvidence:
    """Distinguish an empty list from a family that has no verified discovery path."""

    explicit: SiteTemplateReferences
    derived: DerivedTemplateInventory

    def reply(self) -> dict[str, object]:
        """Never present the observed lists as complete or as permission to attach a template."""
        families = {
            "gatewaytemplate_id": list(self.derived.gateway_template_ids),
            "networktemplate_id": list(self.derived.network_template_ids),
            "routertemplate_id": None,  # The router field is not an alias for a gateway template.
            "sitetemplate_id": list(self.derived.site_template_ids),
        }
        if sum(len(ids) for ids in families.values() if ids is not None) > 2000:
            raise ValueError("Too many derived template records.")
        rows = [
            {
                "field": item.field_name,
                "state": item.state,
                "id": item.template_id,
                "derived_ids": families[item.field_name],
            }
            for item in self.explicit.references
        ]
        return CampusRows.bounded({"ok": True, "complete": False, "rows": rows})


@dataclass(frozen=True, repr=False)
class TemplateReads:
    """Repeat the scope check before each derived GET and before releasing its result."""

    session: APISession
    sites: Callable[[str, str, *tuple[DirectAssignments, ...]], CampusRows]

    def project(self, request: CampusRequest) -> dict[str, object]:
        """Only explicit source plan commands may return supported settings."""
        if request.name == "templates":
            return self.read(request).reply()
        if request.name == "template_prefixes":
            return self.template_prefixes(request)
        if request.name not in ("switch_plan", "gateway_plan", "service_check"):
            raise AccessDenied
        try:
            if request.name == "service_check":
                return self._compare_services(request)
            return self._assigned(request)
        except (TypeError, RecursionError):
            LOGGER.error("Invalid nested template settings.")
        raise ValueError("Cannot project the assigned template.")

    def _compare_services(self, request: CampusRequest) -> dict[str, object]:
        """Return only the proposed matches and the observations for the authorized lab."""
        matches = request.matches
        if matches is None:
            raise ValueError("Missing proposed services.")
        _, organization, site = request.scope
        initial = self._references(request)
        names = tuple(name for name, _ in matches.pairs)
        inventory = NetworkInventoryComposition(self.session)
        index = inventory.service_index(SiteScope(organization, site), names)
        if self._references(request) != initial:
            raise AccessDenied
        results = []
        for pair in matches.pairs:
            records = [Record.settings(row) for row in index[TemplateNames.key(pair[0])]]
            results.append([*pair, matches.status(pair, records)])
        return request.site_report({"results": results})

    def _assigned(self, request: CampusRequest) -> dict[str, object]:
        """Reject inherited ambiguity and changed assignments before returning a fixed projection."""
        switch = request.name == "switch_plan"
        field = "networktemplate_id" if switch else "gatewaytemplate_id"
        before, after = DirectAssignments(field), DirectAssignments(field)
        initial = self._references(request, before)
        assignment = before.verify(initial)
        identifier, settings, projection = self._settings(request, initial, assignment)
        with TemplateChecks.policies():  # A plan reads only the selected source site.
            links = self._policy_links(request, initial, settings)
            settings = links.expand(settings)
            services = self._services(request, initial, settings)
            if services and self._settings(request, initial, assignment)[2] != projection:
                raise AccessDenied
            if self._references(request, after) != initial or before != after:
                raise AccessDenied
            TemplateChecks.source(settings, switch)
            plan = AssignedTemplate.checked(
                identifier, "network_templates" if switch else "gateway_templates", settings, services
            )
        fields = {"id": identifier, "collection": plan.collection, "settings": plan.record(), "services": services}
        if links.records:
            fields["linked"] = list(links.names)
        return request.site_report({**fields, "derived_only": assignment.state == "null"})

    def _policy_links(
        self, request: CampusRequest, initial: SiteTemplateReferences, settings: dict[str, object]
    ) -> PolicyLinks:
        """Only the selected gateway can request organization policy definitions."""
        if request.name != "gateway_plan":
            return PolicyLinks()

        def authorize() -> None:
            """Check the same source assignment on both sides of the read."""
            if self._references(request) != initial:
                raise AccessDenied

        _, organization, site = request.scope
        directory = PolicyDirectory(self.session, SiteScope(organization, site), authorize)
        return Record.policy_links(directory, PolicyLinks.identifiers(settings), by_name=False)

    def _settings(
        self, request: CampusRequest, initial: SiteTemplateReferences, assignment: SiteTemplateReference
    ) -> tuple[str, dict[str, object], str]:
        """Check both template records against the original assignment on each side of the service read."""
        _, organization, site = request.scope
        scope = SiteScope(organization, site)
        rows = LabTemplates.records(self.session, scope, assignment)
        identifier = assignment.resolve(tuple(key for key, _ in rows))
        if self._references(request) != initial:
            raise AccessDenied
        original = Record.template(self.session, scope, identifier, switch=request.name == "switch_plan")
        settings = Record.settings(original)
        derived = Record.check_derived(rows[0][1], settings, complete=assignment.state == "null")
        if assignment.state == "null":
            if self._references(request) != initial:
                raise AccessDenied
            LabTemplates.verify_source(self.session, scope, assignment, original)
        projection = json.dumps((identifier, settings, derived), sort_keys=True, allow_nan=False)
        return identifier, settings, projection

    def _services(
        self, request: CampusRequest, initial: SiteTemplateReferences, settings: dict[str, object]
    ) -> list[dict[str, object]]:
        """Avoid an organization lookup until the assigned gateway requires a dependency."""
        names = ServiceDependencies.references(settings)
        if not names:
            return []
        _, organization, site = request.scope
        if request.name != "gateway_plan" or self._references(request) != initial:
            raise AccessDenied
        inventory = NetworkInventoryComposition(self.session)
        records = inventory.services(SiteScope(organization, site), names)
        if self._references(request) != initial:
            raise AccessDenied
        return [Record.settings(row) for row in records]

    def template_prefixes(self, request: CampusRequest) -> dict[str, object]:
        """Release only the validated lab prefixes under the selected MSP grant."""
        _, organization, site = request.scope

        def refresh() -> SiteTemplateReferences:
            """Require current read access to the selected lab, not an administrator grant."""
            return self._references(request)

        switches, gateways = LabTemplates.pair(self.session, SiteScope(organization, site), refresh(), refresh)
        return request.site_report({"prefixes": sorted(switches.prefixes | gateways.prefixes)})

    def read(self, request: CampusRequest) -> TemplateEvidence:
        """Discard all three lists if an assignment or parent grant changes."""
        _, organization, site = request.scope
        initial = self._references(request)

        def checked(key: str) -> str:
            """Recheck ownership without relying on the first site response."""
            if key != site or self._references(request) != initial:
                raise AccessDenied
            return key

        discovery = DerivedTemplateDiscovery(
            lambda key: listSiteGatewayTemplatesDerived(self.session, key),
            lambda key: listSiteNetworkTemplatesDerived(self.session, checked(key)),
            lambda key: listSiteSiteTemplatesDerived(self.session, checked(key)),
        )
        inventory = discovery.read(site, organization)
        checked(site)
        return TemplateEvidence(initial, inventory)

    def _references(self, request: CampusRequest, *assignments: DirectAssignments) -> SiteTemplateReferences:
        """Require both a current site list entry and matching site detail identifiers."""
        msp, organization, site = request.scope
        if site not in dict(self.sites(msp, organization, *assignments).entries):
            raise AccessDenied
        LOGGER.info("Reading the selected site template assignments.")
        detail = getSiteInfo(self.session, site)
        if detail.status_code != 200 or detail.proxy_error is not False or detail.next:
            raise AccessDenied
        refs = SiteTemplateReferenceProjector().project(detail.data, site, organization)
        LOGGER.debug("Checked %d site template fields.", len(refs.references))
        return refs
