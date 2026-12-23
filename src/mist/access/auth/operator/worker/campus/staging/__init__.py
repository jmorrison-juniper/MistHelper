"""Stage independent templates or associate both verified creations with a new site."""

import json
import logging
import sqlite3
from dataclasses import replace
from pathlib import Path
from threading import Lock
from time import monotonic

from mistapi import APISession
from mistapi.api.v1.orgs.gatewaytemplates import createOrgGatewayTemplate
from mistapi.api.v1.orgs.networktemplates import createOrgNetworkTemplate
from requests import RequestException, Session

from src.mist.access.auth.operator.identity.errors import OperatorAuthenticationError
from src.mist.access.auth.operator.identity.identity import OperatorIdentity
from src.mist.access.auth.operator.worker.campus.grants import OperatorGrants
from src.mist.access.auth.operator.worker.campus.schema import CampusRequest, TemplateRefusal
from src.mist.access.auth.operator.worker.campus.staging.history import ReservedTemplate, SwitchHistory
from src.mist.access.auth.operator.worker.campus.staging.inventory import Inventory
from src.mist.access.auth.operator.worker.campus.staging.inventory.profile_schema import ProfileReview
from src.mist.access.auth.operator.worker.campus.staging.inventory.profiles import (
    ProfileInventory,
    ProfileRun,
)
from src.mist.access.auth.operator.worker.campus.staging.inventory.site import SiteDirectory, SiteRun
from src.mist.access.auth.operator.worker.campus.staging.schema import (
    PairedReview,
    ProfileRequest,
    SiteReview,
    Snapshot,
    SwitchRequest,
    SwitchReview,
    SwitchScope,
)
from src.mist.access.auth.operator.worker.campus.templates import Record
from src.operations.execution.firmware.org_upgrade_service import OrgUpgradeService
from src.operations.execution.firmware_policy.sdk import PolicyError, SettingsRequestGuard

LOGGER = logging.getLogger(__name__)
READ_ERRORS = (OperatorAuthenticationError, ValueError, OSError, RequestException, TypeError, RecursionError)
STORE_ERRORS = (sqlite3.Error, PolicyError, OSError)


class SwitchStaging:
    """Keep a single expiring review inside the process that owns the operator login."""

    def __init__(self, session: APISession, operator: OperatorIdentity, data: Path) -> None:
        """Never accept a replacement session or a caller-supplied write body."""
        self._inventory = Inventory(session, OperatorGrants(session, operator))
        self._lock = Lock()
        self._pending: Snapshot | ProfileRun | None = None
        self._gateway: Snapshot | None = None
        self._site: SiteRun | None = None
        self._deadline = 0.0
        self._history = SwitchHistory(data, operator.mist_user_id)

    def discard(self) -> None:
        """Release private source evidence when the operator cancels or the login ends."""
        with self._lock:
            self._pending = None
            self._gateway = None
            self._site = None

    def result(self, request: SwitchScope) -> str | None:
        """Recheck both scopes and the administrator grant before reporting a previous result."""
        with self._lock, SettingsRequestGuard(self._inventory.session):
            self._authorize_result(request)
            return self._history.result(request)

    def _authorize_result(self, request: SwitchScope) -> None:
        """Require the original site pair and an active administrator grant."""
        self._inventory.site(request.msp, request.source)
        self._inventory.site(request.msp, request.destination)
        self._inventory.grants.current(admin_msp=request.msp)

    def observe(self, request: SwitchScope) -> str:
        """Separate the saved uncertainty from an authorized, read-only destination observation."""
        with self._lock, SettingsRequestGuard(self._inventory.session):
            self._authorize_result(request)
            fingerprint = self._history.fingerprint(request)
            if request.family in ("site", "profile") or not fingerprint:
                return "unavailable"
            LOGGER.info("Checking the current lab template for an uncertain submission.")
            try:
                observation = self._inventory.observe(request, fingerprint)
            except READ_ERRORS as error:
                LOGGER.error("Cannot compare the lab template: %s.", type(error).__name__)
                observation = "unavailable"
            self._authorize_result(request)
            LOGGER.debug("Completed the lab template comparison: %s.", observation)
            return observation

    def prepare(self, request: SwitchRequest) -> SwitchReview:
        """Invalidate the previous review even when the replacement request fails."""
        with self._lock:
            self._start(request)
            self._pending, _ = self._collect(request)
            return self._pending.review

    def prepare_pair(self, request: SwitchRequest, *, new_site: bool = False) -> PairedReview:
        """Publish neither review unless both observations support the same lab plan."""
        with self._lock:
            self._start(request)
            if request.family != "switch":
                raise ValueError("Start the pair with a switch template.")
            first, second = self._collect(request, paired=True)
            if second is None or first.assignment != second.assignment or first.lab != second.lab:
                raise ValueError("The lab changed during the review.")
            pair: PairedReview
            if new_site:
                with SettingsRequestGuard(self._inventory.session):
                    directory = SiteDirectory(self._inventory, request)
                    pair = directory.review(first, second)
                    self._history.require_free(pair.request)
                    if monotonic() >= self._deadline:
                        raise ValueError("The site review expired.")
                    self._site = SiteRun(directory, pair, (first, second))
            else:
                pair = PairedReview(first.review, second.review)
            self._pending, self._gateway = first, second
            return pair

    def prepare_profiles(self, request: ProfileRequest) -> ProfileReview:
        """Bind the independent router settings to one fresh decision and deadline."""
        with self._lock, SettingsRequestGuard(self._inventory.session):
            self._pending = self._gateway = self._site = None
            self._deadline = monotonic() + 300
            for scope in request.targets():
                self._history.require_free(scope)
            run = ProfileRun.prepare(ProfileInventory(self._inventory, request))
            if monotonic() >= self._deadline:
                raise ValueError("The gateway profile review expired.")
            self._pending = run
            return run.comparison[0]

    def apply_profiles(self, review: ProfileReview, answer: object) -> dict[str, str]:
        """Consume the pair once. Refuse a second request after an uncertain first result."""
        with self._lock:
            run = self._pending
            self._pending = self._gateway = self._site = None
            results = {"first": "blocked", "second": "skipped"}
            if not isinstance(run, ProfileRun) or run.comparison[0] is not review or not self._confirmed(answer):
                return results
            try:
                first, second = self._history.begin(*review.actions)
            except STORE_ERRORS + (ValueError,) as error:
                LOGGER.error("Cannot record the gateway profile actions: %s.", type(error).__name__)
                return results
            results["first"] = self._profile_result(run, first)
            if results["first"] in ("created", "failed"):
                try:
                    self._history.activate(second)
                except STORE_ERRORS + (ValueError,) as error:
                    LOGGER.error("Cannot start the second profile: %s.", type(error).__name__)
                    return results
                run.review = review.actions[1]
                results["second"] = self._profile_result(run, second)
            return results

    def _profile_result(self, run: ProfileRun, attempt: str) -> str:
        """Repeat both grant and collision checks before each independent submission."""
        try:
            with SettingsRequestGuard(self._inventory.session, write=True):
                transport = self._transport()
                if monotonic() >= self._deadline:
                    raise ValueError("The gateway profile review expired.")
                self._history.require_free(run.review.request)
                if run.review is run.comparison[0].actions[0]:
                    self._history.require_free(run.comparison[0].actions[1].request)
                run.check()
                self._history.reserve(run.review, attempt)
                return self._submit(run, transport, attempt)
        except READ_ERRORS + STORE_ERRORS as error:
            LOGGER.error("The gateway profile preflight stopped with %s.", type(error).__name__)
            return "blocked"

    def _start(self, request: SwitchRequest) -> None:
        """Keep the age of the first observation as the limit for both actions."""
        self._pending = self._gateway = None
        self._site = None
        if not isinstance(request, SwitchRequest):
            raise ValueError("Supply a template request.")
        self._deadline = monotonic() + 300

    def _collect(self, request: SwitchRequest, *, paired: bool = False) -> tuple[Snapshot, Snapshot | None]:
        """Do not retain a partial inventory after an expired or failed read."""
        LOGGER.info("Checking the source %s template and the lab inventory.", request.family)
        try:
            with SettingsRequestGuard(self._inventory.session):
                self._inventory.verify_comparison(request)
                source = self._inventory.source(request)
                peer = self._inventory.source(replace(request, family="gateway")) if paired else None
                reserve_check = self._history.require_free
                first = self._inventory.collect(source, reserve_check, peer or ())
                second = self._inventory.collect(peer, reserve_check, source.prefixes()) if peer else None
        except (ReservedTemplate, TemplateRefusal) as refusal:
            LOGGER.error("The template review stopped with %s.", type(refusal).__name__)
            raise
        except READ_ERRORS + STORE_ERRORS as error:
            LOGGER.error("Template review failed with %s.", type(error).__name__)
        else:
            if monotonic() < self._deadline:
                LOGGER.debug("Prepared %d unattached templates for review.", 2 if second else 1)
                return first, second
        raise ValueError("Check the MSP grant, site assignments, template fields, address pool, and lab name.")

    def apply(self, review: SwitchReview, answer: object) -> str:
        """Consume the exact displayed review once, even if preflight or confirmation fails."""
        with self._lock:
            pending = self._pending if self._gateway is None else None
            self._pending = self._gateway = None
            self._site = None
            if not isinstance(pending, Snapshot) or pending.review is not review or not self._confirmed(answer):
                LOGGER.error("The template review or confirmation did not match.")
                return "blocked"
            try:
                (attempt,) = self._history.begin(review)
            except STORE_ERRORS + (ValueError,) as error:
                LOGGER.error("Cannot record the confirmed template action: %s.", type(error).__name__)
                return "blocked"
            return self._execute(pending, attempt)

    def apply_pair(self, pair: PairedReview, answer: object) -> dict[str, str]:
        """Consume both objects together. Do not continue after uncertainty or a failed preflight."""
        with self._lock:
            first, second = self._pending, self._gateway
            self._pending = self._gateway = None
            blocked = {"switch": "blocked", "gateway": "skipped"}
            if isinstance(pair, SiteReview):
                blocked["site"] = "skipped"
            try:
                if not isinstance(first, Snapshot) or second is None or not self._confirmed(answer):
                    return blocked
                if first.review is not pair.switch or second.review is not pair.gateway:
                    return blocked
                if self._site is not None and self._site.review is not pair:
                    return blocked
                if isinstance(pair, SiteReview) != (self._site is not None):
                    return blocked
                return self._run_pair(first, second, blocked)
            finally:
                self._site = None  # Never reuse IDs after an interruption or a rejected decision.

    def _run_pair(self, first: Snapshot, second: Snapshot, results: dict[str, str]) -> dict[str, str]:
        """Record every dependent action before the first creation can interrupt the worker."""
        site = self._site
        try:
            extra = (site.review,) if site else ()
            attempts = self._history.begin(first.review, second.review, *extra)
        except STORE_ERRORS + (ValueError,) as error:
            LOGGER.error("Cannot record the campus actions: %s.", type(error).__name__)
            return results
        results["switch"] = self._execute(first, attempts[0], second)
        if results["switch"] in ("created", "failed"):
            results["gateway"] = self._gateway_result(second, attempts[1])
        if site and results["switch"] == results["gateway"] == "created":
            results["site"] = self._site_result(site, attempts[2])
        LOGGER.debug("Completed the campus actions: %s.", results)
        return results

    def _site_result(self, site: SiteRun, attempt: str) -> str:
        """Require a fresh site preflight under the original deadline and transport policy."""
        try:
            self._history.activate(attempt)
        except STORE_ERRORS + (ValueError,) as error:
            LOGGER.error("Cannot activate the deferred site action: %s.", type(error).__name__)
            return "skipped"
        try:
            with SettingsRequestGuard(self._inventory.session, write=True):
                transport = self._transport()
                if monotonic() >= self._deadline or set(site.identifiers) != {"switch", "gateway"}:
                    raise ValueError("The site approval expired or lacks verified templates.")
                self._history.require_free(site.review.request)
                site.preflight()
                self._history.reserve(site.review, attempt)
                return self._submit(site, transport, attempt)
        except READ_ERRORS + STORE_ERRORS as error:
            LOGGER.error("The site preflight stopped with %s.", type(error).__name__)
            return "blocked"

    @staticmethod
    def _confirmed(answer: object) -> bool:
        """Use the same exact terminal or portal answer for either review size."""
        return isinstance(answer, str) and answer == "CONFIRM"

    def _gateway_result(self, pending: Snapshot, attempt: str) -> str:
        """Keep the first action's outcome if private storage fails between actions."""
        try:
            self._history.activate(attempt)
        except STORE_ERRORS + (ValueError,) as error:
            LOGGER.error("Cannot start the deferred gateway action: %s.", type(error).__name__)
            return "skipped"
        return self._execute(pending, attempt)

    def _execute(self, pending: Snapshot, attempt: str, companion: Snapshot | None = None) -> str:
        """Check the companion first so the final GET always checks the name about to be created."""
        request = pending.review.request
        LOGGER.info("Checking the current %s template and destination before creation.", request.family)
        try:
            with SettingsRequestGuard(self._inventory.session, write=True):
                transport = self._transport()
                if request.allocation.evidence is not None and monotonic() >= self._deadline:
                    raise ValueError("The review expired before the source check.")
                self._inventory.verify_comparison(request)
                if companion is not None:
                    self._recheck(companion)
                self._recheck(pending)
                if self._site is not None:
                    self._history.require_free(self._site.review.request)
                    self._site.check_directory()
                    if self._inventory.targets(request) != pending.inventory:
                        raise ValueError("The template collection changed during the site check.")
                self._history.reserve(pending.review, attempt)
                return self._submit(pending, transport, attempt)
        except READ_ERRORS + STORE_ERRORS as error:
            LOGGER.error("Template operation stopped with %s.", type(error).__name__)
            return "blocked"

    def _recheck(self, pending: Snapshot) -> None:
        """Check the original deadline on both sides of each template refresh."""
        if monotonic() >= self._deadline:
            raise ValueError("The review expired.")
        source = self._inventory.source(pending.review.request)
        current = self._inventory.collect(source, self._history.require_free, pending.peer_prefixes)
        if current != pending or monotonic() >= self._deadline:
            raise ValueError("The review expired or the inventory changed.")

    def _transport(self) -> Session:
        """Verify the pinned SDK transport before applying the redirect limit."""
        session = self._inventory.session
        transport = getattr(session, "_session", None)
        if not isinstance(transport, Session) or "https://" not in transport.adapters:
            raise ValueError("The SDK transport cannot verify the retry limit.")
        OrgUpgradeService.check_write_session(session)
        return transport

    def _submit(self, pending: Snapshot | SiteRun | ProfileRun, transport: Session, attempt: str) -> str:
        """After the commit, keep uncertainty if a separate read cannot verify the reservation."""
        try:
            if self._history.result(pending.review.request) != "unknown":
                raise ValueError("Cannot verify the campus reservation.")
            if monotonic() >= self._deadline:
                self._history.finish(attempt, "blocked")
                return "blocked"
            result = self._create(pending, transport) if isinstance(pending, Snapshot) else pending.create(transport)
            self._history.finish(attempt, result)
            return result
        except READ_ERRORS + STORE_ERRORS as error:
            LOGGER.error("The campus outcome is uncertain after %s.", type(error).__name__)
            return "unknown"

    def _create(self, pending: Snapshot, transport: Session) -> str:
        """Do not follow a redirect or repeat a POST after any ambiguous response."""
        session = self._inventory.session
        previous = transport.max_redirects
        target = pending.review.request.destination.org_id
        family = pending.review.request.family
        LOGGER.info("Submitting one unattached %s template to the lab.", family)
        try:
            transport.max_redirects = 0
            body = json.loads(pending.review.body)
            if family == "gateway":
                reply = createOrgGatewayTemplate(session, target, body)
            else:
                reply = createOrgNetworkTemplate(session, target, body)
        finally:
            transport.max_redirects = previous
        LOGGER.debug("Received the %s template submission response.", family)
        status = getattr(reply, "status_code", None)
        if getattr(reply, "proxy_error", None) is False and status in (400, 401, 403, 404):
            LOGGER.error("Mist rejected the %s template with HTTP %d.", family, reply.status_code)
            return "failed"
        self._verify(pending, Record.detail(reply))
        return "created"

    def _verify(self, pending: Snapshot, created: dict[str, object]) -> None:
        """Require one new ID, no competing name, unchanged neighbors, and identical settings."""
        review = pending.review
        request = review.request
        target = request.destination
        identifier = CampusRequest.identifier(created.get("id"))
        if created.get("org_id") != target.org_id or created.get("name") != request.name:
            raise ValueError("Unexpected template owner or name.")
        if identifier in dict(pending.inventory):
            raise ValueError("The template identifier was already present.")
        LOGGER.info("Verifying the new template and the destination inventory.")
        if self._inventory.lab_sites(request) != (review.destination, pending.assignment):
            raise ValueError("The destination changed.")
        expected = tuple(sorted((*pending.inventory, (identifier, request.name))))
        if self._inventory.targets(request) != expected:
            raise ValueError("The destination inventory changed.")
        self._verify_settings(pending, identifier)
        # Direct site fields can stay unchanged when the lab inherits a template during the detail read.
        if self._inventory.lab_evidence(request, pending.assignment) != pending.lab:
            raise ValueError("The destination templates, addresses, or site EVPN evidence changed.")
        if self._inventory.lab_sites(request) != (review.destination, pending.assignment):
            raise ValueError("The destination changed during verification.")
        if self._site is not None:
            self._site.identifiers[request.family] = identifier  # Only a verified creation can supply a site ID field.
        LOGGER.debug("Verified one new %s template.", request.family)

    def _verify_settings(self, pending: Snapshot, identifier: str) -> None:
        """Compare the independent template detail with the exact settings that the operator approved."""
        review = pending.review
        request = review.request
        switch = request.family == "switch"
        detail = Record.template(self._inventory.session, request.destination, identifier, switch=switch)
        if json.dumps(Record.settings(detail), sort_keys=True, allow_nan=False) != review.body:
            raise ValueError("The new template settings do not match the review.")
