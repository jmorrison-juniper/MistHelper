"""Compose the read-only EVPN topology discovery from its SDK read functions and validators.

This module is the composition root of the package. It is the only module that imports both the
Mist SDK read functions and the response validators. The discovery class receives those behaviors
as explicit typed callables, so `discovery.py` imports no validator. The factory builds a discovery
with no write function, and it does not register a menu operation or a portal route.
"""

from __future__ import annotations

import json  # Store a validated copy without mutable response objects
import logging  # Record each composition step for operators
from typing import Final

from mistapi import APISession
from mistapi.api.v1.orgs import evpn_topologies as org_evpn_api  # Mist SDK organization calls, read-only
from mistapi.api.v1.sites import evpn_topologies as site_evpn_api  # Mist SDK site calls, read-only

from src.interfaces.campus_clone.discovery.site.derived_templates import DerivedTemplatePage
from src.interfaces.campus_clone.discovery.site.site_ownership import VerifiedSite
from src.interfaces.campus_clone.planning.evpn_options import EvpnOptionsError, EvpnOptionsSchema

from .discovery import EvpnTopologyDiscovery
from .schemas.interfaces import EvpnGetFunction, EvpnListFunction, EvpnSiteGetFunction
from .schemas.records.scope import EvpnTopologyScope
from .schemas.records.topology import EvpnOptionsProjection, EvpnTopologyDetail
from .validation import TopologyDetailValidator, TopologyListValidator

LOGGER = logging.getLogger(__name__)  # Module logger for composition steps
READ_ONLY_SDK_FUNCTIONS: Final = (
    "listOrgEvpnTopologies",
    "getOrgEvpnTopology",
    "getSiteEvpnTopology",
    "listSiteEvpnTopologies",
)  # The only SDK calls that may run, and each one is a GET


class EvpnOptionsProjector:
    """Project supported options without recording unsupported response content."""

    @staticmethod
    def project(raw: object) -> EvpnOptionsProjection:
        """Return immutable options or mark the field unsupported."""
        LOGGER.info("Validating EVPN options for discovery.")  # Record the start without response content
        try:
            validated = EvpnOptionsSchema.validate(raw, "options")  # Exclude every unsupported field
        except EvpnOptionsError:
            LOGGER.error("EVPN options cannot be used for a preview.")  # Do not log response content
            return EvpnOptionsProjection("unsupported", None)  # Preserve other valid topology information
        encoded = json.dumps(validated, sort_keys=True, separators=(",", ":")).encode("ascii")  # Ignore key order.
        LOGGER.debug("Validated EVPN options for an incomplete preview.")  # Do not report the configuration
        return EvpnOptionsProjection("available", encoded)  # This projection cannot authorize a write

    @staticmethod
    def settings(options: EvpnOptionsProjection) -> dict[str, object]:
        """Reject missing evidence instead of using an empty configuration with default pools."""
        if options.status != "available" or options.configuration is None:
            raise ValueError("Cannot verify the EVPN address pools.")
        settings: dict[str, object] = json.loads(options.configuration)
        return settings


class TopologyResponses:
    """Apply the same completeness and ownership checks to both EVPN collections."""

    @staticmethod
    def complete(response: object, count: int) -> None:
        """Do not follow a continuation or accept missing transport evidence."""
        if getattr(response, "proxy_error", None) is not False or getattr(response, "next", False) not in (None, ""):
            raise ValueError("The EVPN response is incomplete.")
        DerivedTemplatePage.require_single(response, count)

    @classmethod
    def scopes(cls, response: object, org_id: str, require_paging: bool) -> tuple[EvpnTopologyScope, ...]:
        """Reject a sixth row, incomplete totals, or ambiguous topology identifiers."""
        summaries = TopologyListValidator().validate_page(response, org_id, 1, 6)
        cls.complete(response, len(summaries))
        if len(summaries) > 5:
            raise ValueError("The EVPN list exceeds five topologies.")
        if require_paging and not DerivedTemplatePage.has_metadata(getattr(response, "headers", None)):
            raise ValueError("Cannot verify the lab EVPN topology count.")
        scopes = tuple(EvpnTopologyScope.from_summary(item, org_id) for item in summaries)
        if len({item.topology_id.lower() for item in scopes}) != len(scopes):
            raise ValueError("An EVPN identifier occurs more than once.")
        return scopes

    @classmethod
    def detail(cls, response: object, scope: EvpnTopologyScope) -> EvpnTopologyDetail:
        """Require the exact identity and scope that the list supplied."""
        cls.complete(response, 1)
        return TopologyDetailValidator(EvpnOptionsProjector.project).validate(response, scope)


class OrganizationTopologyReads:
    """Use only organization GETs for explicitly organization-wide topologies."""

    @staticmethod
    def scopes(session: APISession, org_id: str) -> tuple[EvpnTopologyScope, ...]:
        """A Boolean false would omit the SDK filter and request both scopes."""
        LOGGER.info("Reading organization EVPN topology identifiers.")
        response = org_evpn_api.listOrgEvpnTopologies(session, org_id, for_site="false", limit=6, page=1)
        scopes = TopologyResponses.scopes(response, org_id, True)
        if any(scope.for_site for scope in scopes):
            raise ValueError("The organization EVPN list contains a site topology.")
        LOGGER.debug("Read %d organization EVPN identifiers.", len(scopes))
        return scopes

    @staticmethod
    def detail(session: APISession, org_id: str, scope: EvpnTopologyScope) -> EvpnTopologyDetail:
        """Reject any scope change before using the organization detail endpoint."""
        if scope.for_site or scope.org_id != org_id:
            raise ValueError("The EVPN topology does not belong to the selected organization.")
        LOGGER.info("Reading the selected organization EVPN topology.")
        response = org_evpn_api.getOrgEvpnTopology(session, org_id, scope.topology_id)
        detail = TopologyResponses.detail(response, scope)
        LOGGER.debug("Read %d organization EVPN members.", len(detail.switches))
        return detail


class SiteTopologyReads:
    """Use only site GET methods for the verified site. Never follow a continuation or switch scopes."""

    @staticmethod
    def scopes(session: APISession, site: VerifiedSite, require_paging: bool) -> tuple[EvpnTopologyScope, ...]:
        """Request one extra row so a full page cannot masquerade as five complete records."""
        LOGGER.info("Reading site EVPN topology identifiers.")
        response = site_evpn_api.listSiteEvpnTopologies(session, site.site_id, limit=6, page=1)
        scopes = TopologyResponses.scopes(response, site.org_id, require_paging)
        LOGGER.debug("Read %d site EVPN identifiers.", len(scopes))
        return scopes

    @staticmethod
    def detail(session: APISession, site: VerifiedSite, scope: EvpnTopologyScope) -> EvpnTopologyDetail:
        """Reject an organization scope or foreign site before a detail request."""
        if not scope.for_site or not scope.site_id or scope.site_id.lower() != site.site_id:
            raise ValueError("The EVPN topology does not belong to the selected site.")
        if scope.org_id != site.org_id:
            raise ValueError("The EVPN topology does not belong to the selected site.")
        LOGGER.info("Reading the selected site EVPN membership.")
        response = site_evpn_api.getSiteEvpnTopology(session, site.site_id, scope.topology_id)
        detail = TopologyResponses.detail(response, scope)
        LOGGER.debug("Read %d site EVPN members.", len(detail.switches))
        return detail


class EvpnDiscoveryFactory:
    """Build a read-only EVPN topology discovery from explicit read and validation behaviors."""

    @staticmethod
    def build_read_only() -> EvpnTopologyDiscovery:
        """Return a discovery wired to the Mist SDK read functions and the package validators."""
        LOGGER.info("Building read-only EVPN topology discovery from %s", ", ".join(READ_ONLY_SDK_FUNCTIONS))
        return EvpnDiscoveryFactory.build(
            org_evpn_api.listOrgEvpnTopologies,
            org_evpn_api.getOrgEvpnTopology,
            site_evpn_api.getSiteEvpnTopology,
        )

    @staticmethod
    def build(
        list_function: EvpnListFunction,
        get_function: EvpnGetFunction,
        get_site_function: EvpnSiteGetFunction,
    ) -> EvpnTopologyDiscovery:
        """Return a discovery that uses the given read functions and the package validators."""
        list_validator = TopologyListValidator()  # Validator for status, body, and list entries
        detail_validator = TopologyDetailValidator(EvpnOptionsProjector.project)  # Keep the schema at this boundary
        return EvpnTopologyDiscovery(
            list_function=list_function,
            get_function=get_function,
            get_site_function=get_site_function,
            validate_list_page=list_validator.validate_page,
            validate_detail=detail_validator.validate,
        )
