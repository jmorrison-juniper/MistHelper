"""Compare explicit WAN settings with one published example after address translation."""

import json
import logging
from dataclasses import dataclass
from ipaddress import ip_address

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class WanComparison:
    """Report differences from the MX example without modifying the proposal or inferring a device role."""

    local_as: int
    hold_time: int | None
    multiplier: int | None
    disabled: bool

    @classmethod
    def devices(cls, routers: list[dict[str, object]]) -> tuple[str, ...]:
        """Never choose a session by position when a device has several groups."""
        groups = {}
        for router in routers:
            sessions = router["bgp_config"]
            if not isinstance(sessions, dict) or len(sessions) != 1:
                return ("Layer 3 eBGP comparison unavailable. Each gateway must have one LAN group.",)
            group = next(iter(sessions.values()))
            if any(ip_address(peer).version != 4 for peer in group["neighbors"]):
                return ("Layer 3 eBGP comparison unavailable. The MX example requires IPv4 peers.",)
            groups[str(router["router_id"])] = group
        return cls.describe(json.dumps({"gateways": groups}, allow_nan=False))

    @classmethod
    def describe(cls, translated: str) -> tuple[str, ...]:
        """Read only the validated gateway pair, never a template or partial source export."""
        LOGGER.info("Comparing the translated gateway groups with the Layer 3 eBGP example.")
        gateways = json.loads(translated).get("gateways", {})
        if len(gateways) != 2 or any(
            ip_address(address).version != 4 or group["type"] != "external" for address, group in gateways.items()
        ):
            LOGGER.debug("No applicable IPv4 eBGP pair was available.")
            return ("Layer 3 eBGP comparison unavailable. It requires two external IPv4 LAN gateway groups.",)
        notes: list[str] = []
        for address, group in gateways.items():
            settings = cls(
                group["local_as"], group.get("hold_time"), group.get("bfd_multiplier"), group.get("disable_bfd") is True
            )
            notes.extend(f"{address}: {message}" for message in settings.differences())
        LOGGER.debug("Prepared %d advisory observations for two groups.", len(notes))
        return (
            "Layer 3 eBGP: Juniper Campus Fabric WAN Router Integration, MX example (2026-05-22).",
            "The example uses a private WAN AS below 65000, a 90-second group hold time, and a BFD multiplier of 3.",
            *notes,
            "This comparison does not verify device roles, BGP peer state, negotiated timers, or active routes.",
        )

    def differences(self) -> tuple[str, ...]:
        """Report explicit differences separately from unavailable settings."""
        details: list[str] = []
        if not 64512 <= self.local_as < 65000:
            details.append(f"local AS {self.local_as} differs from the example range.")
        checks = [("group hold time", self.hold_time, 90)]
        if self.disabled:
            details.append("BFD is disabled. The example uses BFD.")
        else:
            checks.append(("BFD multiplier", self.multiplier, 3))
        details.extend(self._timing(checks))
        if not details:
            details.append("No difference in the three settings that the comparison checks.")
        return tuple(details)

    @staticmethod
    def _timing(checks: list[tuple[str, int | None, int]]) -> list[str]:
        """Distinguish an absent timer from one that differs from the example."""
        details: list[str] = []
        for label, value, expected in checks:
            if value is None:
                details.append(f"{label} unavailable. The input has no explicit value.")
            elif value != expected:
                details.append(f"{label} {value} differs from {expected}.")
        return details
