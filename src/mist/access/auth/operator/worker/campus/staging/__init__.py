"""Stage independent templates without assigning them to any site or device."""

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
from src.mist.access.auth.operator.worker.campus.staging.schema import (
    PairedReview,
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
        self._pending: Snapshot | None = None
        self._gateway: Snapshot | None = None
        self._deadline = 0.0
        self._history = SwitchHistory(data, operator.mist_user_id)

    def discard(self) -> None:
        """Release private source evidence when the operator cancels or the login ends."""
        with self._lock:
            self._pending = None
            self._gateway = None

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
            if not fingerprint:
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

    def prepare_pair(self, request: SwitchRequest) -> PairedReview:
        """Publish neither review unless both observations support the same lab plan."""
        with self._lock:
            self._start(request)
            if request.family != "switch":
                raise ValueError("Start the pair with a switch template.")
            first, second = self._collect(request, paired=True)
            if second is None or first.assignment != second.assignment or first.lab != second.lab:
                raise ValueError("The lab changed during the review.")
            pair = PairedReview(first.review, second.review)
            self._pending, self._gateway = first, second
            return pair

    def _start(self, request: SwitchRequest) -> None:
        """Keep the age of the first observation as the limit for both actions."""
        self._pending = self._gateway = None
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
            if pending is None or pending.review is not review or not self._confirmed(answer):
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
            if first is None or second is None or not self._confirmed(answer):
                LOGGER.error("The paired review or confirmation did not match.")
                return {"switch": "blocked", "gateway": "skipped"}
            if first.review is not pair.switch or second.review is not pair.gateway:
                LOGGER.error("The paired template evidence changed.")
                return {"switch": "blocked", "gateway": "skipped"}
            try:
                attempts = self._history.begin(pair.switch, pair.gateway)
            except STORE_ERRORS + (ValueError,) as error:
                LOGGER.error("Cannot record both confirmed template actions: %s.", type(error).__name__)
                return {"switch": "blocked", "gateway": "skipped"}
            switch = self._execute(first, attempts[0], second)
            gateway = self._gateway_result(second, attempts[1]) if switch in ("created", "failed") else "skipped"
            LOGGER.debug("Completed the template pair. Switch: %s. Gateway: %s.", switch, gateway)
            return {"switch": switch, "gateway": gateway}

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

    def _submit(self, pending: Snapshot, transport: Session, attempt: str) -> str:
        """After the commit, keep uncertainty if a separate read cannot verify the reservation."""
        try:
            if self._history.result(pending.review.request) != "unknown":
                raise ValueError("Cannot verify the template reservation.")
            if monotonic() >= self._deadline:
                self._history.finish(attempt, "blocked")
                return "blocked"
            result = self._create(pending, transport)
            self._history.finish(attempt, result)
            return result
        except READ_ERRORS + STORE_ERRORS as error:
            LOGGER.error("The template outcome is uncertain after %s.", type(error).__name__)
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
        LOGGER.debug("Verified one new %s template.", request.family)

    def _verify_settings(self, pending: Snapshot, identifier: str) -> None:
        """Compare the independent template detail with the exact settings that the operator approved."""
        review = pending.review
        request = review.request
        switch = request.family == "switch"
        detail = Record.template(self._inventory.session, request.destination, identifier, switch=switch)
        if json.dumps(Record.settings(detail), sort_keys=True, allow_nan=False) != review.body:
            raise ValueError("The new template settings do not match the review.")
