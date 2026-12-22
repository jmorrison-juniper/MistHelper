"""Bind a limited JSON review to the original evidence in one authenticated worker."""

import logging
import re
import secrets
from dataclasses import asdict, dataclass
from threading import Lock
from typing import Any

from src.interfaces.campus_clone.domain.selection import SiteScope
from src.mist.access.auth.operator.worker.campus.schema import CampusRows
from src.mist.access.auth.operator.worker.campus.staging import READ_ERRORS, STORE_ERRORS, SwitchStaging
from src.mist.access.auth.operator.worker.campus.staging.history import ReservedTemplate
from src.mist.access.auth.operator.worker.campus.staging.schema import (
    Allocation,
    SwitchRequest,
    SwitchReview,
    SwitchScope,
)

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class Decision:
    """Identify one prior review without accepting replacement settings."""

    reference: str
    answer: str | None

    @classmethod
    def parse(cls, name: str, args: dict[str, object]) -> Decision:
        """Keep the exact answer, including spaces, for the final confirmation check."""
        fields = {"reference", "answer"} if name == "apply" else {"reference"}
        reference = args.get("reference")
        if set(args) != fields or not isinstance(reference, str) or not re.fullmatch("[0-9a-f]{64}", reference):
            raise ValueError("Invalid switch review reference.")
        if name == "cancel":
            return cls(reference, None)
        answer = args["answer"]
        if not isinstance(answer, str) or len(answer) > 128:
            raise ValueError("Invalid switch confirmation.")
        return cls(reference, answer)

    def matches(self, reference: str) -> bool:
        """Compare only validated ASCII references."""
        return secrets.compare_digest(self.reference, reference)


class SwitchCommand:
    """Use the same strict request parser at both ends of the private pipe."""

    @staticmethod
    def fields(value: object, expected: set[str]) -> dict[str, Any]:
        """Reject missing or additional fields before the first API call."""
        if not isinstance(value, dict) or set(value) != expected:
            raise ValueError("Invalid switch command fields.")
        return value

    @classmethod
    def parse(cls, message: object) -> SwitchScope | Decision:
        """Permit only the four private switch operations."""
        command = cls.fields(message, {"op", "name", "args"})
        name, args = command["name"], command["args"]
        if command["op"] != "campus_switch" or not isinstance(args, dict):
            raise ValueError("Invalid switch command.")
        if name in ("apply", "cancel"):
            return Decision.parse(name, args)
        if name not in ("review", "result"):
            raise ValueError("Unknown switch command.")
        fields = {"msp", "source", "destination", "name", "family"}
        cls.fields(args, fields | {"allocation"} if name == "review" else fields)
        source = SiteScope(**cls.fields(args["source"], {"org_id", "site_id"}))
        target = SiteScope(**cls.fields(args["destination"], {"org_id", "site_id"}))
        if name == "result":
            return SwitchScope(args["msp"], source, target, args["name"], family=args["family"])
        allocation = Allocation(**cls.fields(args["allocation"], {"sources", "pool", "protected"}))
        return SwitchRequest(args["msp"], source, target, args["name"], allocation, family=args["family"])


class SwitchCommands:
    """Keep one single-use reference per worker, never a process-wide review table."""

    def __init__(self, staging: SwitchStaging) -> None:
        """Bind the reference and the pending review to the same login lifetime."""
        self._staging = staging
        self._pending: tuple[str, SwitchReview] | None = None
        self._lock = Lock()
        self._closed = False

    def close(self) -> None:
        """Invalidate the reference and remove the private snapshot at logout."""
        with self._lock:
            self._closed = True
            self._pending = None
            self._staging.discard()

    def run(self, message: object) -> dict[str, object]:
        """Consume a pending decision before dispatch and return only fixed errors."""
        with self._lock:
            if self._closed:
                return {"ok": False, "reason": "worker_closed"}
            try:
                command = SwitchCommand.parse(message)
            except ValueError:
                self._pending = None
                self._staging.discard()
                LOGGER.error("Rejected a malformed template command.")
                return {"ok": False, "reason": "invalid_switch_request"}
            try:
                if isinstance(command, Decision):
                    reply = self._decide(command)
                elif isinstance(command, SwitchRequest):
                    reply = self._prepare(command)
                else:
                    reply = {"ok": True, "status": self._staging.result(command)}
                return reply
            except ReservedTemplate:
                LOGGER.error("A prior template submission requires inspection.")
                return {"ok": False, "reason": "switch_reserved"}
            except READ_ERRORS + STORE_ERRORS as error:
                self._pending = None
                self._staging.discard()
                LOGGER.error("The template command failed with %s.", type(error).__name__)
                return {"ok": False, "reason": "switch_unavailable"}

    def _prepare(self, command: SwitchRequest) -> dict[str, object]:
        """Publish a reference only when the entire translated review fits in one reply."""
        self._pending = None
        review = self._staging.prepare(command)
        reference = secrets.token_hex(32)
        reply = CampusRows.bounded(
            {"ok": True, "reference": reference, "warning": review.warning, "review": asdict(review)}
        )
        self._pending = reference, review
        return reply

    def _decide(self, command: Decision) -> dict[str, object]:
        """A stale form, a cancellation, or a wrong answer cannot authorize a later request."""
        pending, self._pending = self._pending, None
        if pending is None or not command.matches(pending[0]):
            self._staging.discard()
            LOGGER.error("Rejected a stale template review reference.")
            return {"ok": False, "reason": "invalid_switch_review"}
        if command.answer is None:
            self._staging.discard()
            LOGGER.info("Canceled the pending %s review.", pending[1].request.family)
            return {"ok": True, "status": "canceled"}
        return {"ok": True, "status": self._staging.apply(pending[1], command.answer)}
