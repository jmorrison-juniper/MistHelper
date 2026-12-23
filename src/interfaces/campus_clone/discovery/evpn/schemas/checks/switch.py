"""Validate optional switch fields in an EVPN topology response."""

from collections.abc import Mapping
from ipaddress import ip_interface

from ..foundation.codes import SWITCH_ROLES
from ..foundation.errors import EvpnDiscoveryError
from ..foundation.limits import MAX_POD, MAX_SWITCHES
from .mac import MacRules


class SwitchFieldRules:
    """Reject malformed switch numbers, roles, and MAC address lists."""

    @staticmethod
    def pod_names(body: Mapping[str, object]) -> tuple[tuple[str, str], ...] | None:
        """Keep missing labels distinct from an explicitly empty map and reject ambiguous pod keys."""
        if "pod_names" not in body:
            return None
        names = body["pod_names"]
        if not isinstance(names, dict):
            raise EvpnDiscoveryError("Invalid EVPN pod labels.")
        keys = {str(number) for number in range(1, MAX_POD + 1)}
        if not names.keys() <= keys:
            raise EvpnDiscoveryError("Invalid EVPN pod key.")
        for label in names.values():
            if not isinstance(label, str) or not label.strip() or not label.isprintable() or len(label) > 128:
                raise EvpnDiscoveryError("Invalid EVPN pod name.")
        return tuple(sorted(names.items()))

    @staticmethod
    def pods(entry: Mapping[str, object]) -> tuple[int, ...] | None:
        """An omitted restriction differs from an explicit empty list."""
        if "pods" not in entry:
            return None
        values = entry["pods"]
        if not isinstance(values, list) or len(values) > MAX_POD:
            raise EvpnDiscoveryError("Invalid EVPN pod list.")
        if any(not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= MAX_POD for value in values):
            raise EvpnDiscoveryError("Invalid EVPN pod number.")
        if len(set(values)) != len(values):
            raise EvpnDiscoveryError("Repeated EVPN pod number.")
        return tuple(values)

    @staticmethod
    def address(value: object, *, router: bool = False) -> str:
        """Keep the host as evidence even if its mask protects a larger downlink subnet."""
        if not isinstance(value, str) or "%" in value or len(value) > 49:
            raise EvpnDiscoveryError("Invalid EVPN member address.")
        try:
            interface = ip_interface(value)
        except ValueError:
            raise EvpnDiscoveryError("Invalid EVPN member address.") from None
        if router and (interface.version != 4 or "/" in value):
            raise EvpnDiscoveryError("Invalid EVPN router address.")
        if value != (str(interface) if "/" in value else str(interface.ip)):
            raise EvpnDiscoveryError("Expected a canonical EVPN member address.")
        return value

    @classmethod
    def downlinks(cls, entry: Mapping[str, object]) -> tuple[str, ...] | None:
        """Distinguish an omitted list from an invalid or empty address list."""
        if "downlink_ips" not in entry:
            return None
        values = entry["downlink_ips"]
        if not isinstance(values, list) or len(values) > MAX_SWITCHES:
            raise EvpnDiscoveryError("Invalid EVPN downlink address list.")
        return tuple(cls.address(value) for value in values)

    @staticmethod
    def optional_int(field_name: str, value: object, minimum: int, maximum: int | None) -> int | None:
        """Return a permitted integer or None."""
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise EvpnDiscoveryError(f"{field_name} must be an integer when present")
        if value < minimum or (maximum is not None and value > maximum):
            raise EvpnDiscoveryError(f"{field_name} is outside the allowed range")
        return value

    @staticmethod
    def optional_mac_list(field_name: str, value: object) -> tuple[str, ...] | None:
        """Return checked MAC addresses or None for an absent list."""
        if value is None:
            return None
        if not isinstance(value, list):
            raise EvpnDiscoveryError(f"{field_name} must be a list when present")
        return tuple(MacRules.require_mac(f"{field_name} item {index}", item) for index, item in enumerate(value, 1))

    @staticmethod
    def require_role(field_name: str, value: object) -> str:
        """Return a role from the EVPN role enum."""
        if not isinstance(value, str) or value not in SWITCH_ROLES:
            raise EvpnDiscoveryError(f"{field_name} must be a known EVPN role")
        return value
