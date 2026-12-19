"""Validate bounded MSP organization paging before the SDK follows a link."""

import re
from collections.abc import Mapping
from urllib.parse import urlsplit

from src.interfaces.campus_clone.discovery.msp_orgs.schema.errors import MspOrgDiscoveryError
from src.interfaces.campus_clone.discovery.msp_orgs.schema.records import MspPagingState


class MspPagingRules:
    """Require consistent paging evidence and same-MSP continuation links."""

    @staticmethod
    def _number(headers: Mapping[object, object], name: str) -> int:
        """Read one bounded ASCII integer without accepting signs or whitespace."""
        value = headers.get(name)  # Missing headers cannot establish a complete page walk.
        if not isinstance(value, str) or not value.isascii() or not value.isdigit() or len(value) > 6:
            raise MspOrgDiscoveryError("response paging headers are missing or invalid")
        return int(value)

    @classmethod
    def _frame(cls, response: object, state: MspPagingState) -> tuple[int, int]:
        """Validate the page number and stable size and total for one response."""
        headers = getattr(response, "headers", None)  # The raw response holds the paging evidence.
        if not isinstance(headers, Mapping):
            raise MspOrgDiscoveryError("response paging headers are missing or invalid")
        limit = cls._number(headers, "X-Page-Limit")  # Require an explicit server page size.
        page = cls._number(headers, "X-Page-Page")  # Require exact one-based page progression.
        total = cls._number(headers, "X-Page-Total")  # Bound memory and the number of requests.
        if not 1 <= limit <= 1000 or not 1 <= page <= 1000 or total > 100000:
            raise MspOrgDiscoveryError("response paging headers exceed the supported bounds")
        if (total + limit - 1) // limit > 1000:  # Refuse before requests when the page count is too large.
            raise MspOrgDiscoveryError("response paging headers exceed the supported bounds")
        if page != state.page_number or (state.frame is not None and state.frame != (limit, total)):
            raise MspOrgDiscoveryError("response paging headers changed during discovery")
        state.frame = (limit, total)  # Retain the first page's frame for all later pages.
        return limit, total

    @staticmethod
    def _target(link: object, state: MspPagingState) -> None:
        """Reject a foreign, malformed, or repeated continuation before the SDK reads it."""
        if not isinstance(link, str) or re.fullmatch(r"[\x21-\x7e]+", link) is None:
            raise MspOrgDiscoveryError("response has an invalid paging continuation")
        try:
            parts = urlsplit(link)  # Parse the link without resolving or requesting it.
        except ValueError:
            parts = None  # End the parser exception before raising the public error.
        if parts is None:
            raise MspOrgDiscoveryError("response has an invalid paging continuation")
        if any((parts.scheme, parts.netloc, parts.fragment)) or parts.path != f"/api/v1/msps/{state.msp_id}/orgs":
            raise MspOrgDiscoveryError("response has an invalid paging continuation")
        if not parts.query or link in state.seen_targets:
            raise MspOrgDiscoveryError("response has an invalid or repeated paging continuation")
        state.seen_targets.add(link)  # Prevent a later page from requesting the same target.

    @classmethod
    def check(cls, response: object, row_count: int, state: MspPagingState) -> bool:
        """Require complete row counts and a safe next link when more rows remain."""
        limit, total = cls._frame(response, state)  # Validate the page headers before continuation.
        expected = max(0, min(limit, total - (state.page_number - 1) * limit))  # Derive the page size.
        link = getattr(response, "next", None)  # Read the SDK continuation without logging its contents.
        if row_count != expected or (link is not None and not isinstance(link, str)):
            raise MspOrgDiscoveryError("response paging evidence is incomplete or inconsistent")
        more = state.page_number * limit < total  # Compare the declared total with the current page.
        if more != bool(link) or (more and state.page_number >= 1000):
            raise MspOrgDiscoveryError("response paging evidence is incomplete or inconsistent")
        state.count += row_count  # Count only a page with consistent evidence.
        if more:
            cls._target(link, state)  # Validate before a network request can follow the link.
            state.page_number += 1  # Require the next page to advance exactly once.
        elif state.count != total:
            raise MspOrgDiscoveryError("response paging evidence is incomplete or inconsistent")
        return more
