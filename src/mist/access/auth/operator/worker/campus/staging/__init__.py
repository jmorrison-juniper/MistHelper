"""Stage independent templates or associate both verified creations with a new site."""

import json
import logging
import sqlite3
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
from src.mist.access.auth.operator.worker.campus.staging.inventory import Inventory, PolicyBindings
from src.mist.access.auth.operator.worker.campus.staging.inventory.generation import BuildResult
from src.mist.access.auth.operator.worker.campus.staging.inventory.generation.build import BuildInventory, BuildReview
from src.mist.access.auth.operator.worker.campus.staging.inventory.profile_schema import ProfileReview
from src.mist.access.auth.operator.worker.campus.staging.inventory.profiles import (
    ProfileInventory,
    ProfileRun,
)
from src.mist.access.auth.operator.worker.campus.staging.inventory.site import SiteDirectory, SiteRun
from src.mist.access.auth.operator.worker.campus.staging.schema import (
    BuildRequest,
    PairedReview,
    PolicyPairRequest,
    PolicyRequest,
    ProfileRequest,
    SiteProfileRequest,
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
        self._pending: Snapshot | ProfileRun | BuildReview | None = None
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
            if request.family == "build":
                return self._history.builds.check(request, lookup=True)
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

    def prepare_build(self, request: BuildRequest) -> BuildReview:
        """Start the original deadline before the first observation and replace any previous approval."""
        with self._lock, SettingsRequestGuard(self._inventory.session):
            self._pending = self._gateway = self._site = None
            self._deadline = monotonic() + 300
            self._authorize_result(request)
            self._history.builds.check(request)
            review = BuildInventory(self._inventory, request).collect()
            if monotonic() >= self._deadline:
                raise ValueError("The generation review expired.")
            self._pending = review
            return review

    def apply_build(self, review: BuildReview, answer: str) -> BuildResult:
        """Consume the original review before any check that can reject it."""
        with self._lock, SettingsRequestGuard(self._inventory.session, write=True):
            pending = self._pending
            self._pending = self._gateway = self._site = None
            if pending is not review or answer != "CONFIRM" or monotonic() >= self._deadline:
                return BuildResult("blocked")
            evidence = BuildInventory(self._inventory, review.request)
            try:
                transport = self._transport()
                if evidence.collect() != review or monotonic() >= self._deadline:
                    return BuildResult("blocked")
                attempt = self._history.builds.reserve(review.request)
            except READ_ERRORS + STORE_ERRORS as error:
                LOGGER.error("The generation preflight failed with %s.", type(error).__name__)
                return BuildResult("blocked")
            return self._generate(review, evidence, transport, attempt)

    def _generate(self, review: BuildReview, evidence: BuildInventory, transport: Session, attempt: str) -> BuildResult:
        """Never release an uncertain reservation after a changed lab or an interrupted response."""
        try:
            if monotonic() >= self._deadline:
                return BuildResult(self._history.builds.finish(attempt, "blocked"))
            result = review.submit(self._inventory, transport)
            if evidence.collect() != review:
                raise ValueError("The generation evidence changed.")
            self._history.builds.finish(attempt, result.status)
            return result
        except READ_ERRORS + STORE_ERRORS as error:
            LOGGER.error("The EVPN generation outcome is uncertain after %s.", type(error).__name__)
            return BuildResult("unknown")

    def prepare(self, request: SwitchRequest) -> SwitchReview:
        """Invalidate the previous review even when the replacement request fails."""
        with self._lock:
            self._start(request)
            if isinstance(request, PolicyPairRequest):
                raise ValueError("Review both templates together.")
            self._pending, _ = self._collect(request)
            return self._pending.review

    def prepare_pair(self, request: SwitchRequest, *, new_site: bool = False) -> PairedReview:
        """Publish neither review unless both observations support the same lab plan."""
        with self._lock:
            self._start(request)
            if new_site and isinstance(request, PolicyPairRequest):
                raise ValueError("A policy pair cannot create a site.")
            first, second = self._templates(request)
            self._site = self._new_site(first, second) if new_site else None
            self._pending, self._gateway = first, second
            return self._site.review if self._site else PairedReview(first.review, second.review)

    def _templates(self, request: SwitchRequest) -> tuple[Snapshot, Snapshot]:
        """Reject inconsistent observations before either type of site decision."""
        if request.family != "switch":
            raise ValueError("Start the pair with a switch template.")
        first, second = self._collect(request, paired=True)
        if second is None or first.assignment != second.assignment or first.lab != second.lab:
            raise ValueError("The lab changed during the review.")
        return first, second

    def _new_site(self, first: Snapshot, second: Snapshot) -> SiteRun:
        """Keep only a verified site directory under the original deadline."""
        with SettingsRequestGuard(self._inventory.session):
            directory = SiteDirectory(self._inventory, first.review.request)
            pair = directory.review(first, second)
            self._history.require_free(pair.request)
            if monotonic() >= self._deadline:
                raise ValueError("The site review expired.")
            return SiteRun(directory, pair, (first, second))

    def prepare_profiles(self, request: ProfileRequest) -> ProfileReview:
        """Bind the independent device settings to one fresh decision and deadline."""
        with self._lock:
            self._pending = self._gateway = self._site = None
            self._deadline = monotonic() + 300
            site = None
            if isinstance(request, SiteProfileRequest):
                site = self._new_site(*self._templates(request.template_request()))
            with SettingsRequestGuard(self._inventory.session):
                for scope in request.targets():
                    self._history.require_free(scope)
                run = ProfileRun.prepare(ProfileInventory(self._inventory, request, site.templates if site else ()))
            if monotonic() >= self._deadline:
                raise ValueError("The device profile review expired.")
            if site:
                site.profiles = run
                self._site = site
            self._pending = run
            return run.comparison[0]

    def apply_profiles(self, review: ProfileReview, answer: object) -> list[str]:
        """Consume one decision. Stop after uncertainty but continue after a definite rejection."""
        with self._lock:
            run = self._pending
            self._pending = self._gateway = self._site = None
            results = ["blocked"] + ["skipped"] * (len(review.actions) - 1)
            if review.templates or not isinstance(run, ProfileRun) or run.comparison[0] is not review:
                return results
            if not self._confirmed(answer):
                return results
            try:
                attempts = self._history.begin(*review.actions)
                self._run_profiles(run, attempts, results)
            except STORE_ERRORS + (ValueError,) as error:
                LOGGER.error("Cannot record or activate the device profile actions: %s.", type(error).__name__)
            return results

    def _run_profiles(self, run: ProfileRun, attempts: tuple[str, ...], results: list[str]) -> None:
        """Keep the original numbering after a definite refusal. Stop after uncertainty."""
        for index, (action, attempt) in enumerate(zip(run.comparison[0].actions, attempts, strict=True)):
            if index:
                self._history.activate(attempt)
            run.review = action
            results[index] = self._profile_result(run, attempt)
            if results[index] not in ("created", "failed"):
                break

    def apply_campus(self, review: ProfileReview, answer: object) -> dict[str, object]:
        """Consume one approval and retain all deferred actions if the worker stops."""
        with self._lock:
            run, site = self._pending, self._site
            self._pending = self._gateway = None
            statuses = ["blocked"] + ["skipped"] * (len(review.actions) - 1)
            results = dict.fromkeys(("switch", "gateway", "site"), "skipped")
            try:
                if not isinstance(run, ProfileRun) or not site or site.profiles is not run:
                    raise ValueError("Missing campus review.")
                if run.comparison[0] is not review or not self._confirmed(answer):
                    raise ValueError("The campus confirmation did not match.")
                attempts = self._history.begin(*review.actions, site.review.switch, site.review.gateway, site.review)
                self._run_profiles(run, attempts[:-3], statuses)
                if statuses[-1] in ("created", "failed"):
                    self._history.activate(attempts[-3])
                    self._run_templates(site.templates, attempts[-3:], results)
            except STORE_ERRORS + (ValueError,) as error:
                LOGGER.error("The campus decision stopped with %s.", type(error).__name__)
            finally:
                self._site = None
            return {"ok": True, "statuses": statuses, **results}

    def _profile_result(self, run: ProfileRun, attempt: str) -> str:
        """Repeat both grant and collision checks before each independent submission."""
        try:
            with SettingsRequestGuard(self._inventory.session, write=True):
                transport = self._transport()
                if monotonic() >= self._deadline:
                    raise ValueError("The device profile review expired.")
                self._history.require_free(run.review.request)
                if self._site:
                    self._history.require_free(self._site.review.request)
                    for pending in self._site.templates:
                        self._recheck(pending)
                    self._site.check_directory()
                if run.review is run.comparison[0].actions[0]:
                    for action in run.comparison[0].actions[1:]:
                        self._history.require_free(action.request)
                run.check()
                self._history.reserve(run.review, attempt)
                return self._submit(run, transport, attempt)
        except READ_ERRORS + STORE_ERRORS as error:
            LOGGER.error("The device profile preflight stopped with %s.", type(error).__name__)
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
                peer = self._inventory.source(request.gateway_request()) if paired else None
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
                (attempt,) = self._history.begin(pending.submission())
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
            attempts = self._history.begin(first.submission(), second.submission(), *extra)
        except STORE_ERRORS + (ValueError,) as error:
            LOGGER.error("Cannot record the campus actions: %s.", type(error).__name__)
            return results
        self._run_templates((first, second), attempts, results)
        return results

    def _run_templates(
        self, templates: tuple[Snapshot, Snapshot], attempts: tuple[str, ...], results: dict[str, str]
    ) -> None:
        """Use only the attempts recorded at confirmation, including after a profile batch."""
        first, second = templates
        site = self._site
        results["switch"] = self._execute(first, attempts[0], second)
        if results["switch"] in ("created", "failed"):
            results["gateway"] = self._gateway_result(second, attempts[1])
        if site and results["switch"] == results["gateway"] == "created":
            results["site"] = self._site_result(site, attempts[2])
        LOGGER.debug("Completed the campus actions: %s.", results)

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
                    self._check_site(self._site, pending)
                self._history.reserve(pending.submission(), attempt)
                return self._submit(pending, transport, attempt)
        except READ_ERRORS + STORE_ERRORS as error:
            LOGGER.error("Template operation stopped with %s.", type(error).__name__)
            return "blocked"

    def _check_site(self, site: SiteRun, pending: Snapshot) -> None:
        """Keep the current template collection as the final read before its creation."""
        self._history.require_free(site.review.request)
        if site.profiles:
            site.profiles.check_saved()
            if pending is site.templates[1]:
                first = site.templates[0]
                if "switch" in site.identifiers:
                    site.verify_template(first)
                    if self._inventory.source(first.review.request).snapshot() != first.source:
                        raise ValueError("The source switch template changed.")
                else:
                    self._recheck(first)
        site.check_directory()
        if self._inventory.targets(pending.review.request) != pending.inventory:
            raise ValueError("The template collection changed during the site check.")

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
            body = json.loads(pending.submission().body)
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
        if json.dumps(Record.settings(detail), sort_keys=True, allow_nan=False) != pending.submission().body:
            raise ValueError("The new template settings do not match the review.")
        if isinstance(request, PolicyRequest):
            source = self._inventory.source(request)
            bindings = PolicyBindings.read(self._inventory, request, Record.settings(source.original))
            if source.snapshot() != pending.source or bindings != pending.dependencies:
                raise ValueError("The source gateway or its service references changed during creation.")
