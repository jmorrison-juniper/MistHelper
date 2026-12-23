"""Generate an infrastructure comparison without requesting storage or switch changes."""

from dataclasses import dataclass

from src.interfaces.campus_clone.planning.evpn_options import EvpnOptionsSchema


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
