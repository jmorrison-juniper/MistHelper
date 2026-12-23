"""Resolve site EVPN membership without releasing switch addresses or configuration."""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass

from mistapi import APISession

from src.interfaces.campus_clone.discovery.site.devices.behavior.page_validator import ConfigurationPage
from src.interfaces.campus_clone.discovery.site.devices.behavior.switch_interfaces import SwitchProjection
from src.interfaces.campus_clone.discovery.site.devices.schema.records import DeviceInventoryResult, PageResult
from src.interfaces.campus_clone.discovery.site.site_ownership import VerifiedSite
from src.interfaces.campus_clone.planning.evpn_options import EvpnOptionsSchema

from .factory import EvpnOptionsProjector, OrganizationTopologyReads, SiteTopologyReads
from .schemas.checks.mac import MacRules
from .schemas.records.dependencies import MemberLinks
from .schemas.records.placement import MemberPools
from .schemas.records.topology import EvpnTopologyDetail

LOGGER = logging.getLogger(__name__)


class SwitchIndex(ConfigurationPage):
    """Keep the MAC to ID association local to one fabric request, never in the device inventory."""

    def __init__(self, organization: str, switches: tuple[str, ...] = ()) -> None:
        """Start with no identity evidence from earlier requests."""
        super().__init__(organization)
        self.interfaces = SwitchProjection(switches)
        self._identifiers: dict[str, str] = {}

    def validate_page(self, response: object, site_id: str, page_number: int, page_size: int) -> PageResult:
        """Use the same validated device rows for the switch identity and the model comparison."""
        page = super().validate_page(response, site_id, page_number, page_size)
        entries = getattr(response, "data", None)
        if not isinstance(entries, list) or len(entries) != len(page.records):
            raise ValueError("The site device page changed.")
        for entry, device in zip(entries, page.records, strict=True):
            self.interfaces.capture(device.device_id.lower(), entry, self.organization)
            if device.device_type != "switch" or entry.get("mac") is None:
                continue
            value = entry["mac"]
            if not isinstance(value, str) or len(value) > 17:
                raise ValueError("Invalid site switch address.")
            mac = MacRules.require_mac("switch", value)
            if mac in self._identifiers:
                raise ValueError("Two site switches have the same address.")
            self._identifiers[mac] = device.device_id.lower()
        return page

    def match(self, roles: dict[str, tuple[str, str]]) -> dict[str, tuple[str, str]]:
        """Remove each matched member so the worker can count the unmatched members."""
        return {device: roles.pop(mac) for mac, device in self._identifiers.items() if mac in roles}

    def require_targets(self, switches: tuple[str, ...], details: tuple[EvpnTopologyDetail, ...]) -> None:
        """Compare private MACs only for the selected lab devices, not switches at other sites."""
        LOGGER.info("Checking lab switch identities against organization EVPN members.")
        selected = set(switches)
        addresses = {mac for mac, identifier in self._identifiers.items() if identifier in selected}
        if len(addresses) != len(selected):
            raise ValueError("A selected lab switch has no verified address.")
        if any(member.mac in addresses for detail in details for member in detail.switches):
            raise ValueError("A selected lab switch belongs to an organization topology.")
        LOGGER.debug("Checked %d lab switches against %d organization topologies.", len(selected), len(details))

    def dependencies(
        self, details: tuple[EvpnTopologyDetail, ...], options: dict[str, dict[str, object]]
    ) -> dict[str, list[dict[str, object]]]:
        """Replace private switch addresses before the plan leaves this worker."""
        LOGGER.info("Resolving reported EVPN member links.")
        groups = {}
        for item in details:
            key = item.topology_id.lower()
            groups[key] = MemberLinks.project(item.switches, self._identifiers, MemberPools.read(options[key]))
            for override in item.settings.overrides:
                identifier = self._identifiers.get(override.mac)
                if identifier is not None:
                    self.interfaces.include(identifier, override.origin, json.loads(override.evidence))
        LOGGER.debug("Resolved link evidence for %d topologies.", len(groups))
        return groups

    def rows(self, inventory: DeviceInventoryResult, roles: dict[str, tuple[str, str]]) -> list[dict[str, str | None]]:
        """Keep the switch order from inventory, including switches with no role."""
        matches = self.match(roles)
        rows = []
        for switch in inventory.devices:
            if switch.device_type != "switch":
                continue
            topology, role = matches.get(switch.device_id.lower(), (None, None))
            rows.append({"id": switch.device_id.lower(), "model": switch.model, "topology_id": topology, "role": role})
        return rows


@dataclass(frozen=True, slots=True, repr=False)
class SiteFabric:
    """Keep the details private until every site and switch check succeeds."""

    site_id: str
    details: tuple[EvpnTopologyDetail, ...]

    def __post_init__(self) -> None:
        """Refuse conflicting membership for allocation and role comparison alike."""
        addresses = [member.mac for detail in self.details for member in detail.switches]
        if len(addresses) != len(set(addresses)):
            raise ValueError("A switch belongs to multiple site topologies.")

    @classmethod
    def read(
        cls, session: APISession, verify: Callable[[], VerifiedSite], *, require_paging: bool = False
    ) -> SiteFabric:
        """Require fresh site evidence before every request and before releasing results."""
        site = verify()
        scopes = SiteTopologyReads.scopes(session, site, require_paging)
        details = []
        for scope in scopes:
            if verify() != site:
                raise ValueError("The EVPN site changed.")
            details.append(SiteTopologyReads.detail(session, site, scope))
        if verify() != site:
            raise ValueError("The EVPN site changed.")
        return cls(site.site_id, tuple(details))

    def project(self, inventory: DeviceInventoryResult, index: SwitchIndex) -> dict[str, object]:
        """Match exact normalized addresses only. A missing address cannot establish a role."""
        LOGGER.info("Checking site switches against EVPN membership.")
        if self.site_id != inventory.site_id:
            raise ValueError("The site inventory and EVPN topology differ.")
        roles = {
            member.mac: (detail.topology_id.lower(), member.role)
            for detail in self.details
            for member in detail.switches
        }
        rows = index.rows(inventory, roles)
        LOGGER.debug("Checked %d switches. Unmatched members: %d.", len(rows), len(roles))
        return {
            "ok": True,
            "complete": False,
            "site_id": inventory.site_id,
            "topologies": [detail.topology_id.lower() for detail in self.details],
            "unmatched": len(roles),
            "rows": rows,
        }


@dataclass(frozen=True, slots=True, repr=False)
class FabricPools:
    """Protect addresses across scopes without mixing organization members into site roles."""

    details: tuple[EvpnTopologyDetail, ...]

    @classmethod
    def organization(cls, session: APISession, verify: Callable[[], VerifiedSite]) -> FabricPools:
        """Recheck the selected site and grant before each GET and before releasing evidence."""
        site = verify()
        scopes = OrganizationTopologyReads.scopes(session, site.org_id)
        details = []
        for scope in scopes:
            if verify() != site:
                raise ValueError("The lab EVPN scope changed.")
            details.append(OrganizationTopologyReads.detail(session, site.org_id, scope))
        if verify() != site:
            raise ValueError("The lab EVPN scope changed.")
        return cls(tuple(details))

    @classmethod
    def laboratory(cls, session: APISession, verify: Callable[[], VerifiedSite]) -> FabricPools:
        """Keep both sets of private records for preflight and independent verification."""
        site = SiteFabric.read(session, verify, require_paging=True)
        organization = cls.organization(session, verify)
        return cls(site.details + organization.details)

    def protected_prefixes(self) -> set[str]:
        """Protect explicit member addresses, reported pools, and possible defaults."""
        LOGGER.info("Checking EVPN pools and member addresses in the lab.")
        prefixes: set[str] = set()
        for options in self.options().values():
            prefixes.update(EvpnOptionsSchema.protected_prefixes(options))
        for detail in self.details:
            for override in detail.settings.overrides:
                prefixes.update(override.protected_prefixes())
            for member in detail.switches:
                prefixes.update(member.protected_prefixes())
        LOGGER.debug("Checked %d distinct lab EVPN prefixes.", len(prefixes))
        return prefixes

    def options(self) -> dict[str, dict[str, object]]:
        """Exclude raw responses and private member addresses from an address preview."""
        result = {}
        for detail in self.details:
            key = detail.topology_id.lower()
            if key in result:
                raise ValueError("An EVPN identifier occurs in both scopes.")
            result[key] = EvpnOptionsProjector.settings(detail.options)
        return result
