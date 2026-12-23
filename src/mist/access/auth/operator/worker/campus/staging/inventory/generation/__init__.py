"""Generate an infrastructure comparison without requesting storage or switch changes."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from src.interfaces.campus_clone.planning.evpn_options import EvpnOptionsSchema

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class PortRoles:
    """Compare direct port roles in private, independently of the generated topology."""

    state: str
    records: tuple[tuple[str, str, int | None, bool | None], ...] = ()
    STATUSES = ("matching", "different", "none reported", "unavailable", "unsupported")

    @classmethod
    def read(cls, device: dict[str, object]) -> PortRoles:
        """Never treat an unverified selector as evidence that a switch has no fabric ports."""
        if "port_config" not in device:
            return cls("unavailable")
        ports = device["port_config"]
        LOGGER.info("Checking direct fabric port roles.")
        if not isinstance(ports, dict) or len(ports) > 256:
            LOGGER.debug("Unsupported direct port map.")
            return cls("unsupported")
        records = []
        for selector, row in ports.items():
            if not cls._supported(selector, row):
                LOGGER.debug("A direct port role cannot be compared.")
                return cls("unsupported")
            usage = row["usage"]
            if row.get("aggregated") or usage in ("evpn_uplink", "evpn_downlink"):
                records.append((selector, usage, row.get("ae_idx"), row.get("esilag")))
        LOGGER.debug("Found %d direct fabric port roles.", len(records))
        return cls("reported", tuple(sorted(records)))

    @staticmethod
    def _supported(selector: object, row: object) -> bool:
        """Exclude ranges, dynamic selection, and ambiguous aggregate settings."""
        if not isinstance(selector, str) or not re.fullmatch(
            r"(?:ge|xe|et)-[0-9]{1,3}/[0-9]{1,3}/[0-9]{1,3}", selector
        ):
            return False
        if not isinstance(row, dict) or "error" in row or row.get("dynamic_usage") is not None:
            return False
        usage = row.get("usage")
        if not isinstance(usage, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", usage):
            return False
        return PortRoles._aggregate(row, usage)

    @staticmethod
    def _aggregate(row: dict[str, object], usage: str) -> bool:
        """Require an explicit aggregate index before comparing aggregate membership."""
        if any(not isinstance(row[key], bool) for key in ("aggregated", "esilag") if key in row):
            return False
        if not row.get("aggregated"):
            return "ae_idx" not in row and not row.get("esilag")
        index = row.get("ae_idx")
        return (
            isinstance(index, int)
            and not isinstance(index, bool)
            and index >= 0
            and usage not in ("evpn_uplink", "evpn_downlink")
        )

    def compare(self, lab: PortRoles) -> str:
        """Return a bounded status, not port names, custom usage names, or private settings."""
        for state in ("unsupported", "unavailable"):
            if state in (self.state, lab.state):
                return state
        if self.records != lab.records:
            return "different"
        return "matching" if self.records else "none reported"


class BuildOptions:
    """Enforce the same infrastructure scope before translation and before approval."""

    @classmethod
    def prefixes(cls, options: dict[str, object]) -> tuple[str, ...]:
        """Count only explicit claims from settings eligible for generation."""
        cls.require(options)
        return EvpnOptionsSchema.explicit_prefixes(options)

    @staticmethod
    def require(options: dict[str, object]) -> None:
        """Exclude unresolved tenant dependencies and changes to management connectivity."""
        underlay, overlay = options.get("underlay"), options.get("overlay")
        if not isinstance(underlay, dict) or not {"subnet", "as_base"} <= underlay.keys():
            raise ValueError("An explicit EVPN underlay is required.")
        if not isinstance(overlay, dict) or "as" not in overlay:
            raise ValueError("An explicit EVPN overlay is required.")
        if not {"routed_at", "auto_router_id_subnet"} <= options.keys():
            raise ValueError("Missing EVPN routing settings.")
        if options.get("vs_instances") or options.get("enable_inband_mgmt") or options.get("enable_inband_ztp"):
            raise ValueError("An infrastructure build cannot resolve tenants or in-band management.")


@dataclass(frozen=True, slots=True)
class BuildResult:
    """Expose only the first verified difference, never an arbitrary Mist response string."""

    status: str
    difference: str | None = None
    CATEGORIES = ("routing settings", "pod names", "membership", "addresses")

    def __post_init__(self) -> None:
        """A comparison category applies only to a verified difference."""
        if self.status == "different":
            if self.difference not in self.CATEGORIES:
                raise ValueError("Invalid EVPN comparison category.")
        elif self.status not in ("blocked", "failed", "generated", "unknown") or self.difference is not None:
            raise ValueError("Invalid EVPN generation status.")

    def public(self) -> dict[str, object]:
        """Keep the stored status independent of the immediate comparison details."""
        reply: dict[str, object] = {"ok": True, "status": self.status}
        if self.difference is not None:
            reply["difference"] = self.difference
        return reply
