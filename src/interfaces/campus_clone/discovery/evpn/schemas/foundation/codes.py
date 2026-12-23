"""Hold the fixed codes, identifier pattern, and enums of the EVPN topology schemas."""

from __future__ import annotations

import re  # Build the fixed identifier pattern once

UUID_PATTERN = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")  # Mist ID format: 8-4-4-4-12 hex
HTTP_OK = 200  # The only HTTP status that carries a valid EVPN topology body
HTTP_AUTH_FAILURES = frozenset({401, 403})  # Statuses that mean the token lacks the right to read topologies
FOR_SITE_VALUES = frozenset({"any", "false", "true"})  # Values that the for_site query parameter accepts
SWITCH_ROLES = frozenset(
    {"access", "border", "collapsed-core", "core", "distribution", "esilag-access", "none"}
)  # Roles from the EVPN topology switch enum in the local OpenAPI contract
