"""Compose a bounded address preview from operator input, not from verified inventory."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from ipaddress import ip_network

from src.interfaces.campus_clone.planning.addressing.placement.advisory import WanComparison
from src.interfaces.campus_clone.planning.addressing.rules import AddressPoolExhaustedError
from src.interfaces.campus_clone.planning.addressing.schemas import LabAddressRequest, ProtectedPrefix
from src.interfaces.campus_clone.planning.composition import AddressPlanningComposition, GatewayPairComposition
from src.interfaces.campus_clone.planning.routing.gateway.schema import TemplateReferenceError

LOGGER = logging.getLogger(__name__)


class PreviewError(ValueError):
    """Report a fixed input error without including an address or an exception chain."""


@dataclass(frozen=True, repr=False)
class LabPreview:
    """Keep the proposed translations for one manual routing domain."""

    prefixes: tuple[tuple[str, str], ...]
    hosts: tuple[tuple[str, str], ...]
    routing: str = ""
    advisories: tuple[str, ...] = ()

    def with_routing(self, text: str) -> LabPreview:
        """Translate the supplied fabric and routing settings without partial results."""
        if text == "":
            return self
        try:
            routing = GatewayPairComposition(self.prefixes).preview(text)
        except TemplateReferenceError as error:
            message = str(error)
            LOGGER.error("A campus device or policy reference failed validation.")
        except (ValueError, RecursionError):
            LOGGER.error("The campus configuration failed validation or address translation.")
            message = (
                "Check the EVPN options, network references, LAN gateway pair, BGP and BFD settings, "
                "named policies, templates, application services, and source prefixes."
            )
        else:
            return LabPreview(self.prefixes, self.hosts, routing, WanComparison.describe(routing))
        raise PreviewError(message)

    @classmethod
    def build(cls, sources: str, pool: str, protected: str, hosts: str) -> LabPreview:
        """Return all translations or refuse the entire preview."""
        LOGGER.info("Checking the supplied source prefixes and protected lab routes.")
        try:
            requests = cls._requests(sources, pool, protected)
            planner = AddressPlanningComposition.batch_mapping_planner()
            mappings = planner.plan(requests, "operator-supplied")
            prefixes = tuple((item.source, item.destination) for item in mappings)
            translated = cls._hosts(hosts, prefixes)
        except AddressPoolExhaustedError:
            message = "The lab pool has no free block for a source prefix. Select a larger pool."
        except PreviewError:
            raise
        except ValueError:
            message = "Check the CIDR values, prefix sizes, source overlaps, and host addresses."
        else:
            LOGGER.debug("Prepared %d prefix pairs and %d host pairs.", len(prefixes), len(translated))
            return cls(prefixes, translated)
        LOGGER.error("The manual lab address preview failed validation.")
        raise PreviewError(message)

    @staticmethod
    def _items(text: str, limit: int) -> tuple[str, ...]:
        """Reject empty entries and bound work before the allocator runs."""
        if not isinstance(text, str) or len(text) > 8192 or text.count(",") >= limit:
            raise PreviewError(f"Supply at most {limit} entries and 8192 characters per field.")
        entries = tuple(item.strip() for item in text.split(","))
        if not all(entries):
            raise PreviewError("Supply each required value. Do not leave empty entries between commas.")
        return entries

    @classmethod
    def _requests(cls, sources: str, pool: str, protected: str) -> tuple[LabAddressRequest, ...]:
        """Use one family so that the allocator never ignores an entered exclusion."""
        pool = cls._items(pool, 1)[0]
        exclusions = tuple(ProtectedPrefix(item, "lab") for item in cls._items(protected, 128))
        family = ip_network(pool).version
        if any(ip_network(item.cidr).version != family for item in exclusions):
            raise PreviewError("Use the same address family for the lab pool and all protected routes.")
        return tuple(LabAddressRequest(item, pool, "lab", exclusions) for item in cls._items(sources, 32))

    @classmethod
    def _hosts(cls, hosts: str, prefixes: tuple[tuple[str, str], ...]) -> tuple[tuple[str, str], ...]:
        """Preserve address order and use the unique mapping that contains each host."""
        if hosts == "":
            return ()
        routes = GatewayPairComposition(prefixes)
        try:
            return tuple((host, routes.translate_host(host)) for host in cls._items(hosts, 128))
        except PreviewError:
            raise
        except ValueError:
            LOGGER.error("A host address has no valid source mapping.")
        raise PreviewError("Each host address must belong to a supplied source prefix.")
