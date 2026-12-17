"""Read Mist license data through the portal's existing authenticated session."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from functools import partial
from typing import Any, TypeGuard
from urllib.parse import urlsplit

import mistapi
import mistapi.api.v1.const.license_types as license_types_api
import mistapi.api.v1.msps.orgs as msp_orgs_api
import mistapi.api.v1.orgs.inventory as inventory_api
import mistapi.api.v1.orgs.licenses as licenses_api
import mistapi.api.v1.self.self as self_api

from src.foundation.runtime.config import runtime_settings
from src.foundation.support.utils.rate_limiting import RateLimitingUtils

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ServiceContext:
    """Hold the portal session and the organization settings for one request."""

    api_session: object | None
    organization_id: str | None
    organization_name: str | None
    api_usage_cache: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ApiOutcome:
    """Keep Mist status, response data, and failure state distinct."""

    operation: str
    status_code: int | None
    data: Any = None
    error: str | None = None
    has_more: bool = False

    @property
    def succeeded(self) -> bool:
        """Report only a completed HTTP 2xx response as success."""
        return self.status_code is not None and 200 <= self.status_code < 300 and self.error is None

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible response record."""
        return asdict(self)


class MistApiRequester:
    """Apply shared request pacing and report explicit Mist API outcomes."""

    def __init__(self, context: ServiceContext) -> None:
        """Retain the portal session and its shared rate-limit state."""
        self.context = context
        self._smoothed_delay: float | None = None

    def _pace(self) -> None:
        """Apply shared request pacing before the SDK sends a request."""
        self._smoothed_delay, delay = RateLimitingUtils.get_rate_limited_delay(
            self._smoothed_delay,
            self.context.api_session,
            self.context.api_usage_cache,
        )
        if delay > 0:
            time.sleep(delay)

    def request(self, operation: str, target: str, request_call: Callable[[], Any]) -> ApiOutcome:
        """Retry one rate-limited request and return its final outcome."""
        # Drop the raw SDK response for callers that need only the outcome.
        outcome, _response = self.request_with_response(operation, target, request_call)
        return outcome

    def request_with_response(
        self, operation: str, target: str, request_call: Callable[[], Any]
    ) -> tuple[ApiOutcome, Any]:
        """Retry one rate-limited request and return its outcome with the raw SDK response."""
        if self.context.api_session is None:
            return ApiOutcome(operation, None, error="The Mist API session is unavailable."), None
        for attempt in range(2):
            outcome, response = self._request_once(operation, target, request_call)  # Send one paced request.
            # A single retry respects the Mist rate limit without an unbounded loop.
            if outcome.status_code != 429 or attempt != 0:
                return outcome, response
            logger.warning("Mist limited %s for %s. Waiting 60 seconds before one retry.", operation, target)
            time.sleep(60)  # Wait out the Mist rate-limit window before the single retry.
        return ApiOutcome(operation, 429, error=f"{operation} still returned HTTP 429 after one retry."), None

    def _request_once(self, operation: str, target: str, request_call: Callable[[], Any]) -> tuple[ApiOutcome, Any]:
        """Send one SDK request and classify its response or exception."""
        self._pace()
        logger.info("Reading Mist data with %s for %s.", operation, target)
        try:
            response = request_call()
        except Exception as error:
            logger.error("Mist request %s for %s failed with %s.", operation, target, type(error).__name__)
            return ApiOutcome(operation, None, error=f"{operation} could not reach Mist."), None
        status = getattr(response, "status_code", None)
        # Reject malformed SDK responses before status comparisons.
        if type(status) is not int:
            return ApiOutcome(operation, None, error=f"{operation} returned no valid HTTP status."), None
        if not 200 <= status < 300:
            logger.error("Mist request %s for %s returned HTTP %d.", operation, target, status)
            return ApiOutcome(operation, status, error=f"{operation} returned HTTP {status}."), None
        logger.debug("Mist request %s for %s succeeded with HTTP %d.", operation, target, status)
        outcome = ApiOutcome(
            operation,
            status,
            getattr(response, "data", None),
            has_more=bool(getattr(response, "next", None)),
        )
        return outcome, response  # Return the raw response only to the caller that needs its continuation link.


class OrganizationAccess:
    """Discover direct and MSP organizations visible to the active session."""

    class DiscoveryRows:
        """Validate grant and organization rows before any row reaches the operator."""

        @staticmethod
        def is_identifier(value: Any) -> TypeGuard[str]:
            """Accept only string identifiers that are safe in a Mist URL path."""
            return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", value) is not None

        @staticmethod
        def choice(org_id: Any, name: Any, source: str) -> dict[str, str] | None:
            """Build a valid organization choice from a Mist response row."""
            if not isinstance(org_id, str) or not org_id.strip():
                return None
            return {"org_id": org_id, "name": name if isinstance(name, str) and name else org_id, "source": source}

        @staticmethod
        def granted_msp_ids(privileges: Any) -> list[str] | None:
            """Return valid MSP grants or report an invalid grant shape."""
            if not isinstance(privileges, list):
                return None
            return sorted(
                {
                    row["msp_id"]
                    for row in privileges
                    if isinstance(row, dict)
                    and row.get("scope") == "msp"
                    and isinstance(row.get("msp_id"), str)
                    and row["msp_id"]
                }
            )

        @classmethod
        def msp_choice(cls, row: Any, seen_org_ids: set[str]) -> dict[str, str] | None:
            """Build one MSP organization choice, or None for a malformed or duplicate row."""
            if not isinstance(row, dict):  # Reject any row that is not a JSON object.
                return None
            org_id = row.get("id")
            if not cls.is_identifier(org_id) or org_id in seen_org_ids:  # Reject bad or repeated identifiers.
                return None
            seen_org_ids.add(org_id)  # Remember the ID so a later page cannot repeat it.
            name = row.get("name")
            return {"org_id": org_id, "name": name if isinstance(name, str) and name else org_id, "source": "msp"}

        @classmethod
        def msp_page(
            cls, outcome: ApiOutcome, seen_org_ids: set[str]
        ) -> tuple[list[dict[str, str]], ApiOutcome | None]:
            """Validate one MSP page and return its choices, or one explicit error for the whole page."""
            rows = outcome.data
            if not isinstance(rows, list):  # Require a list of organization rows.
                return [], ApiOutcome(
                    "listMspOrgs", outcome.status_code, error="Mist returned an invalid organization list."
                )
            choices: list[dict[str, str]] = []
            for row in rows:
                choice = cls.msp_choice(row, seen_org_ids)  # Validate one row at a time.
                if choice is None:
                    return [], ApiOutcome(
                        "listMspOrgs",
                        outcome.status_code,
                        error="Mist returned an invalid or duplicate organization row.",
                    )
                choices.append(choice)  # Keep the valid row for the snapshot.
            return choices, None

    class MspPages:
        """Read every page of one MSP grant through validated SDK continuations."""

        @dataclass
        class PageState:
            """Hold the state of one MSP organization read across its pages."""

            msp_id: str  # The MSP grant whose pages this read follows.
            seen_targets: set[str]  # Every path and query already requested, including the initial URL.
            seen_org_ids: set[str] = field(default_factory=set)  # Every organization ID in this snapshot.
            choices: list[dict[str, str]] = field(default_factory=list)  # Valid rows accumulated so far.
            page_number: int = 1  # The one-based page that the read is on.

        class ContinuationLinks:
            """Validate each continuation link before the SDK requests it."""

            @staticmethod
            def path(msp_id: str) -> str:
                """Return the only URL path that lists organizations for one MSP."""
                return f"/api/v1/msps/{msp_id}/orgs"

            @staticmethod
            def plain(next_link: Any) -> str | None:
                """Return a continuation link that is printable ASCII without spaces, or None."""
                if not isinstance(next_link, str) or not next_link.isascii() or not next_link.isprintable():
                    return None  # Reject empty, non-ASCII, and control-character links.
                if " " in next_link:  # Reject spaces because a valid Mist link never contains one.
                    return None
                return next_link

            @classmethod
            def target(cls, msp_id: str, next_link: Any) -> str | None:
                """Return the path and query of a same-MSP continuation link, or None when unsafe."""
                plain_link = cls.plain(next_link)  # Screen the characters before any parsing.
                if plain_link is None:
                    return None
                try:
                    parts = urlsplit(plain_link)  # Split the link locally without sending a request.
                except ValueError:  # Refuse a malformed link such as an invalid bracketed host.
                    return None
                if parts.scheme or parts.netloc or parts.fragment:  # Reject foreign schemes, hosts, and fragments.
                    return None
                if parts.path != cls.path(msp_id):  # Require the exact orgs path of this MSP.
                    return None
                return f"{parts.path}?{parts.query}" if parts.query else parts.path  # Key the link by path and query.

            @staticmethod
            def failure(message: str, status_code: int | None = None) -> ApiOutcome:
                """Report a later-page failure and state that the MSP data is incomplete."""
                return ApiOutcome(
                    "listMspOrgs", status_code, error=f"{message} MSP organization data may be incomplete."
                )

        def __init__(self, context: ServiceContext, requester: MistApiRequester) -> None:
            """Reuse the request-scoped session and API requester."""
            self.context = context
            self.requester = requester

        def read(self, msp_id: str) -> tuple[list[dict[str, str]], list[ApiOutcome]]:
            """Read every page of one MSP grant, or return one explicit error with no partial choices."""
            if not OrganizationAccess.DiscoveryRows.is_identifier(msp_id):  # Reject a grant ID before any URL path.
                return [], [ApiOutcome("listMspOrgs", None, error="The MSP grant has an invalid identifier.")]
            logger.info("Reading the first MSP organization page for %s.", msp_id)  # Log before the first request.
            outcome, response = self.requester.request_with_response(
                "listMspOrgs", msp_id, lambda: msp_orgs_api.listMspOrgs(self.context.api_session, msp_id)
            )
            if not outcome.succeeded:  # A failed first page has no rows to keep.
                return [], [outcome]
            walk = OrganizationAccess.MspPages.PageState(
                msp_id, {self.ContinuationLinks.path(msp_id)}
            )  # Record the first URL.
            while True:
                page_choices, problem = OrganizationAccess.DiscoveryRows.msp_page(outcome, walk.seen_org_ids)
                if problem is not None:  # Discard every earlier page when this page is malformed.
                    return [], [problem]
                walk.choices.extend(page_choices)  # Keep the valid rows from this page.
                if not outcome.has_more:  # Stop only when Mist reports no further page.
                    logger.debug("Read %d MSP organizations for %s.", len(walk.choices), msp_id)
                    return walk.choices, []
                outcome, response = self._next_page(walk, response)  # Request the next validated link.
                if not outcome.succeeded:  # Fail the whole MSP snapshot instead of keeping earlier pages.
                    return [], [outcome]

        def _next_page(self, walk: OrganizationAccess.MspPages.PageState, response: Any) -> tuple[ApiOutcome, Any]:
            """Validate one continuation link, then request that page through the SDK."""
            target = self.ContinuationLinks.target(walk.msp_id, getattr(response, "next", None))  # Validate first.
            if target is None or target in walk.seen_targets:  # Refuse an unsafe or repeated link.
                return (
                    self.ContinuationLinks.failure("listMspOrgs returned an invalid or repeated continuation link."),
                    None,
                )
            walk.seen_targets.add(target)  # Record the link so a later page cannot repeat it.
            walk.page_number += 1
            logger.info(
                "Reading MSP organization page %d for %s.", walk.page_number, walk.msp_id
            )  # Log before request.
            next_outcome, next_response = self.requester.request_with_response(
                "listMspOrgs",
                walk.msp_id,
                partial(mistapi.get_next, self.context.api_session, response),  # Retry from the same prior response.
            )
            if not next_outcome.succeeded:  # Report the later-page status without keeping earlier rows.
                failure = self.ContinuationLinks.failure(
                    next_outcome.error or "listMspOrgs failed.", next_outcome.status_code
                )
                return failure, None
            return next_outcome, next_response

    def __init__(self, context: ServiceContext, requester: MistApiRequester) -> None:
        """Reuse the request-scoped session and API requester."""
        self.context = context
        self.requester = requester

    def discover(self) -> tuple[list[dict[str, str]], list[ApiOutcome]]:
        """Return unique direct and MSP organizations available to the session."""
        profile_call = partial(self_api.getSelf, self.context.api_session)
        profile = self.requester.request("getSelf", "active session", profile_call)
        if not profile.succeeded:
            return [], [profile]
        if not isinstance(profile.data, dict):
            return [], [ApiOutcome("getSelf", profile.status_code, error="Mist returned an invalid profile.")]
        choices: dict[str, dict[str, str]] = {}
        direct = self.DiscoveryRows.choice(self.context.organization_id, self.context.organization_name, "direct")
        if direct is not None:
            choices[direct["org_id"]] = direct
        # MSP access must come from the active profile, not from submitted IDs.
        msp_ids = self.DiscoveryRows.granted_msp_ids(profile.data.get("privileges", []))
        if msp_ids is None:
            return list(choices.values()), [
                ApiOutcome("getSelf", profile.status_code, error="Mist returned invalid access grants.")
            ]
        errors: list[ApiOutcome] = []
        for msp_id in msp_ids:
            msp_choices, msp_errors = self.MspPages(self.context, self.requester).read(msp_id)
            errors.extend(msp_errors)
            for choice in msp_choices:
                choices.setdefault(choice["org_id"], choice)
        logger.debug("Discovered %d accessible organizations with %d errors.", len(choices), len(errors))
        return list(choices.values()), errors


class OrganizationDataReader:
    """Read license catalog, license use, and paginated inventory data."""

    def __init__(self, context: ServiceContext, requester: MistApiRequester) -> None:
        """Reuse the active session and the shared request pacing policy."""
        self.context = context
        self.requester = requester

    def read_license_catalog(self) -> ApiOutcome:
        """Read bundle definitions from the installed Mist API catalog."""
        result = self.requester.request(
            "listLicenseTypes",
            "license catalog",
            lambda: license_types_api.listLicenseTypes(self.context.api_session),
        )
        if result.succeeded and not isinstance(result.data, list):
            return ApiOutcome("listLicenseTypes", result.status_code, error="Mist returned an invalid license catalog.")
        return result

    def _inventory_page(self, org_id: str, page_size: int, page_number: int) -> ApiOutcome:
        """Read one explicit page through the installed Mist SDK."""
        request_call: Callable[[], Any] = partial(
            inventory_api.getOrgInventory,
            self.context.api_session,
            org_id,
            limit=page_size,
            page=page_number,
            vc=True,
        )
        return self.requester.request("getOrgInventory", org_id, request_call)

    def read_inventory(self, org_id: str) -> ApiOutcome:
        """Read inventory pages in order and preserve partial data on failure."""
        page_size = int(runtime_settings.DEFAULT_API_PAGE_LIMIT)
        page_number = 1
        records: list[Any] = []
        while True:
            result = self._inventory_page(org_id, page_size, page_number)
            if not result.succeeded:
                return ApiOutcome(
                    result.operation,
                    result.status_code,
                    records,
                    f"{result.error} Inventory data may be incomplete.",
                )
            if not isinstance(result.data, list):
                return ApiOutcome(
                    "getOrgInventory",
                    result.status_code,
                    records,
                    "Mist returned invalid inventory data.",
                )
            records.extend(result.data)
            # Continue after a full page or an explicit SDK next link.
            if not result.has_more and len(result.data) < page_size:
                return ApiOutcome("getOrgInventory", result.status_code, records)
            page_number += 1

    def read_organization(self, org_id: str) -> tuple[ApiOutcome, ApiOutcome, ApiOutcome]:
        """Read and validate the three Mist data groups for one organization."""
        summary = self.requester.request(
            "getOrgLicensesSummary",
            org_id,
            lambda: licenses_api.getOrgLicensesSummary(self.context.api_session, org_id),
        )
        site_use = self.requester.request(
            "getOrgLicensesBySite",
            org_id,
            lambda: licenses_api.getOrgLicensesBySite(self.context.api_session, org_id),
        )
        inventory = self.read_inventory(org_id)
        if site_use.succeeded and not isinstance(site_use.data, list):
            site_use = ApiOutcome(
                "getOrgLicensesBySite",
                site_use.status_code,
                error="Mist returned invalid site license use.",
            )
        if inventory.succeeded and not isinstance(inventory.data, list):
            inventory = ApiOutcome("getOrgInventory", inventory.status_code, error="Mist returned invalid inventory.")
        return summary, site_use, inventory
