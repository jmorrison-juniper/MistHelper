"""Check the MAC address format that the EVPN switch members carry."""

from __future__ import annotations

import re  # Build the fixed MAC patterns once

from ..foundation.errors import EvpnDiscoveryError

MAC_SEPARATOR_PATTERN = re.compile(r"[:.-]")  # Separators that MAC text may carry and that the check removes
MAC_HEX_PATTERN = re.compile(r"[0-9a-fA-F]{12}")  # A MAC address is twelve hex digits after separators are removed


class MacRules:
    """Check one MAC address. The check raises EvpnDiscoveryError on failure."""

    @staticmethod
    def require_mac(field_name: str, value: object) -> str:
        """Return the MAC address in lowercase hex without separators. Reject any other text."""
        if not isinstance(value, str):  # Reject every value that is not text
            raise EvpnDiscoveryError(f"{field_name} must be a MAC address string")
        compact = MAC_SEPARATOR_PATTERN.sub("", value)  # Remove separators before the format check
        if MAC_HEX_PATTERN.fullmatch(compact) is None:  # Require exactly twelve hex digits
            raise EvpnDiscoveryError(f"{field_name} must be a MAC address")
        return compact.lower()  # Normalize the case so that duplicate checks compare equal values
