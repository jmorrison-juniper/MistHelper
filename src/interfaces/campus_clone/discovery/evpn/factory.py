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

from mistapi.api.v1.orgs import evpn_topologies as org_evpn_api  # Mist SDK organization calls, read-only
from mistapi.api.v1.sites import evpn_topologies as site_evpn_api  # Mist SDK site calls, read-only

from src.interfaces.campus_clone.planning.evpn_options import EvpnOptionsError, EvpnOptionsSchema

from .discovery import EvpnTopologyDiscovery
from .schemas.interfaces import EvpnGetFunction, EvpnListFunction, EvpnSiteGetFunction
from .schemas.records.topology import EvpnOptionsProjection
from .validation import TopologyDetailValidator, TopologyListValidator

LOGGER = logging.getLogger(__name__)  # Module logger for composition steps
READ_ONLY_SDK_FUNCTIONS: Final = (
    "listOrgEvpnTopologies",
    "getOrgEvpnTopology",
    "getSiteEvpnTopology",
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
        encoded = json.dumps(validated, ensure_ascii=True, separators=(",", ":")).encode("ascii")  # Freeze the copy
        LOGGER.debug("Validated EVPN options for an incomplete preview.")  # Do not report the configuration
        return EvpnOptionsProjection("available", encoded)  # This projection cannot authorize a write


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
