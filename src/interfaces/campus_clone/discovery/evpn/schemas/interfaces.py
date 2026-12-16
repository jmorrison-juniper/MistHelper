"""Hold the typed callable interfaces through which the discovery receives its reads and validators."""

from __future__ import annotations

from collections.abc import Callable

from mistapi import APISession

from .records.scope import EvpnTopologyScope
from .records.topology import EvpnTopologyDetail, EvpnTopologySummary

# Read function for one list page, with the SDK's positional order: session, organization, scope, limit, page.
EvpnListFunction = Callable[[APISession, str, str | None, int | None, int | None], object]
# Read function for one organization-scoped topology: session, organization, topology.
EvpnGetFunction = Callable[[APISession, str, str], object]
# Read function for one site-scoped topology: session, site, topology.
EvpnSiteGetFunction = Callable[[APISession, str, str], object]
# Check one list page and return its summaries: response, organization, page number, page size.
ListPageValidation = Callable[[object, str, int, int], tuple[EvpnTopologySummary, ...]]
# Check one detail response against its scope and return its record: response, scope.
DetailValidation = Callable[[object, EvpnTopologyScope], EvpnTopologyDetail]
