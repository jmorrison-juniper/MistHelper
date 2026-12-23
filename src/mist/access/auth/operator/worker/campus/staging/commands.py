"""Bind a limited JSON review to the original evidence in one authenticated worker."""

import logging
import re
import secrets
from dataclasses import asdict, dataclass
from threading import Lock
from typing import Any

from src.interfaces.campus_clone.domain.plan.source import SourceEvidence, SwitchIds
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.mist.access.auth.operator.worker.campus.schema import CampusRows, TemplateRefusal
from src.mist.access.auth.operator.worker.campus.staging import READ_ERRORS, STORE_ERRORS, SwitchStaging
from src.mist.access.auth.operator.worker.campus.staging.history import ReservedTemplate
from src.mist.access.auth.operator.worker.campus.staging.inventory.generation.build import BuildReview
from src.mist.access.auth.operator.worker.campus.staging.inventory.profile_schema import ProfileReview
from src.mist.access.auth.operator.worker.campus.staging.schema import (
    Allocation,
    BuildRequest,
    PairedReview,
    PolicyPairRequest,
    PolicyRequest,
    ProfileRequest,
    SiteProfileRequest,
    SiteReview,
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
        if set(args) != fields or not isinstance(reference, str):
            raise ValueError("Invalid decision fields.")
        prefix = r"(?:build-|pair-|site-|profiles-|switches-[1-5]-|(?:combined|campus)-[3-7]-)?"
        if not re.fullmatch(prefix + r"[0-9a-f]{64}", reference):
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


@dataclass(frozen=True, slots=True, repr=False)
class PairRequest:
    """Use one set of address inputs and never accept a second target from a client."""

    switch: SwitchRequest
    new_site: bool = False

    def __post_init__(self) -> None:
        """Reject an ambiguous first action before a worker reads either organization."""
        if self.switch.family != "switch":
            raise ValueError("Start a paired review with the switch request.")


class SwitchCommand:
    """Use the same strict request parser at both ends of the private pipe."""

    @staticmethod
    def fields(value: object, expected: set[str]) -> dict[str, Any]:
        """Reject missing or additional fields before the first API call."""
        if not isinstance(value, dict) or set(value) != expected:
            raise ValueError("Invalid switch command fields.")
        return value

    @classmethod
    def _build(cls, args: dict[str, Any]) -> BuildRequest:
        """Never accept a persistence flag, raw address, or caller-supplied topology settings."""
        cls.fields(args, {"msp", "source", "destination", "name", "pool", "protected", "members", "targets"})
        return BuildRequest(
            args["msp"],
            SiteScope(**cls.fields(args["source"], {"org_id", "site_id"})),
            SiteScope(**cls.fields(args["destination"], {"org_id", "site_id"})),
            args["name"],
            Allocation("auto", args["pool"], args["protected"]),
            SwitchIds.required(args["members"]),
            SwitchIds.required(args["targets"]),
            family="build",
        )

    @classmethod
    def parse(cls, message: object) -> SwitchScope | Decision | PairRequest:
        """Permit only the named template operations."""
        command = cls.fields(message, {"op", "name", "args"})
        name, args = command["name"], command["args"]
        if command["op"] != "campus_switch" or not isinstance(args, dict):
            raise ValueError("Invalid switch command.")
        if name in ("apply", "cancel"):
            return Decision.parse(name, args)
        if name == "build_review":
            return cls._build(args)
        return cls._resource(name, args)

    @classmethod
    def _resource(cls, name: str, args: dict[str, Any]) -> SwitchScope | PairRequest:
        """Keep the common resource and saved result fields separate from build inputs."""
        profiles = {"profile_review": ProfileRequest, "site_profiles_review": SiteProfileRequest}
        policies = ("policy_review", "policy_pair_review")
        if name not in ("review", *policies, "pair_review", "site_review", *profiles, "result"):
            raise ValueError("Unknown switch command.")
        fields = {"msp", "source", "destination", "name", "family"}
        if name in policies:
            fields.update(("service_digest", "gateways"))
        if name == "policy_pair_review":
            fields.add("members")
        if name in profiles:
            fields.update(("topology", "members"))
        cls.fields(args, fields if name == "result" else fields | {"allocation"})
        source = SiteScope(**cls.fields(args["source"], {"org_id", "site_id"}))
        target = SiteScope(**cls.fields(args["destination"], {"org_id", "site_id"}))
        if name == "result":
            return SwitchScope(args["msp"], source, target, args["name"], family=args["family"])
        inputs = cls.fields(args["allocation"], {"sources", "pool", "protected", "evidence"})
        allocation = Allocation(
            inputs["sources"], inputs["pool"], inputs["protected"], SourceEvidence.parse(inputs["evidence"])
        )
        if name in profiles:
            return profiles[name](
                args["msp"],
                source,
                target,
                args["name"],
                allocation,
                args["topology"],
                SwitchIds.required(args["members"]),
                family=args["family"],
            )
        request = SwitchRequest(args["msp"], source, target, args["name"], allocation, family=args["family"])
        if name in policies:
            return cls._policy(request, args)
        return request if name == "review" else PairRequest(request, new_site=name == "site_review")

    @staticmethod
    def _policy(request: SwitchRequest, args: dict[str, Any]) -> PolicyRequest | PairRequest:
        """Only the strict pair envelope admits a switch selection."""
        common = (request.msp, request.source, request.destination, request.name, request.allocation)
        gateways = SwitchIds.required(args["gateways"])
        if "members" not in args:
            return PolicyRequest(*common, args["service_digest"], gateways, family=request.family)
        members = SwitchIds.required(args["members"])
        return PairRequest(PolicyPairRequest(*common, args["service_digest"], gateways, members, family=request.family))


class PendingReview:
    """Keep the reference and the worker snapshot together under the command lock."""

    def __init__(self, staging: SwitchStaging) -> None:
        """Bind the reference and the pending review to the same login lifetime."""
        self._staging = staging
        self._pending: tuple[str, SwitchReview | PairedReview | ProfileReview | BuildReview] | None = None

    def discard(self) -> None:
        """Invalidate both copies when the caller abandons a review."""
        self._pending = None
        self._staging.discard()

    def prepare(self, command: SwitchRequest | PairRequest | ProfileRequest | BuildRequest) -> dict[str, object]:
        """Publish a reference only when the entire translated review fits in one reply."""
        self._pending = None
        review: SwitchReview | PairedReview | ProfileReview
        fields: dict[str, object]
        reference = secrets.token_hex(32)
        if isinstance(command, BuildRequest):
            build = self._staging.prepare_build(command)
            reference = "build-" + reference
            reply = CampusRows.bounded({"ok": True, "reference": reference, "build": build.public()})
            self._pending = reference, build
            return reply
        if isinstance(command, ProfileRequest):
            review = self._staging.prepare_profiles(command)
            reference = command.reference_prefix + reference
            fields = {"profiles": review.public()}
        elif isinstance(command, PairRequest):
            review = self._staging.prepare_pair(command.switch, new_site=command.new_site)
            reference = ("site-" if isinstance(review, SiteReview) else "pair-") + reference
            fields = {"review": asdict(review.switch), "gateway": asdict(review.gateway)}
        else:
            review = self._staging.prepare(command)
            fields = {"review": asdict(review)}
        reply = CampusRows.bounded({"ok": True, "reference": reference, "warning": review.warning, **fields})
        self._pending = reference, review
        return reply

    def decide(self, command: Decision) -> dict[str, object]:
        """A stale form, a cancellation, or a wrong answer cannot authorize a later request."""
        pending, self._pending = self._pending, None
        if pending is None or not command.matches(pending[0]):
            self._staging.discard()
            LOGGER.error("Rejected a stale template review reference.")
            return {"ok": False, "reason": "invalid_switch_review"}
        if command.answer is None:
            self._staging.discard()
            LOGGER.info("Canceled the pending template review.")
            return {"ok": True, "status": "canceled"}
        if isinstance(pending[1], BuildReview):
            return self._staging.apply_build(pending[1], command.answer).public()
        if isinstance(pending[1], ProfileReview):
            return self._profiles(pending[1], command.answer)
        if isinstance(pending[1], PairedReview):
            return {"ok": True, **self._staging.apply_pair(pending[1], command.answer)}
        return {"ok": True, "status": self._staging.apply(pending[1], command.answer)}

    def _profiles(self, review: ProfileReview, answer: str) -> dict[str, object]:
        """Keep the original two-router result separate from numbered profile decisions."""
        if review.templates is not None:
            return self._staging.apply_campus(review, answer)
        results = self._staging.apply_profiles(review, answer)
        if review.request.kind == "gateway":
            return {"ok": True, "first": results[0], "second": results[1]}
        return {"ok": True, "statuses": results}


class SwitchCommands:
    """Serialize commands for one login and exclude diagnostics from submission results."""

    def __init__(self, staging: SwitchStaging) -> None:
        """Give each login its own approval state."""
        self._staging = staging
        self._review = PendingReview(staging)
        self._lock = Lock()
        self._closed = False

    def close(self) -> None:
        """Invalidate the reference and remove the private snapshot at logout."""
        with self._lock:
            self._closed = True
            self._review.discard()

    def run(self, message: object) -> dict[str, object]:
        """Discard stale state on malformed commands and unverified results."""
        with self._lock:
            if self._closed:
                return {"ok": False, "reason": "worker_closed"}
            try:
                command = SwitchCommand.parse(message)
            except ValueError:
                self._review.discard()
                LOGGER.error("Rejected a malformed template command.")
                return {"ok": False, "reason": "invalid_switch_request"}
            try:
                return self._dispatch(command)
            except READ_ERRORS + STORE_ERRORS as error:
                self._review.discard()
                LOGGER.error("The template command failed with %s.", type(error).__name__)
                return {"ok": False, "reason": "switch_unavailable"}

    def _dispatch(self, command: SwitchScope | Decision | PairRequest) -> dict[str, object]:
        """Only a new review can return a specific reason for refusal."""
        if isinstance(command, Decision):
            return self._review.decide(command)
        if isinstance(command, (SwitchRequest, PairRequest, ProfileRequest, BuildRequest)):
            try:
                return self._review.prepare(command)
            except ReservedTemplate:
                self._review.discard()
                LOGGER.error("A prior template submission requires inspection.")
                return {"ok": False, "reason": "switch_reserved"}
            except TemplateRefusal as refusal:
                self._review.discard()
                LOGGER.error("The template review failed the %s check.", refusal.reason)
                return refusal.reply()
        status = self._staging.result(command)
        reply: dict[str, object] = {"ok": True, "status": status}
        if status == "unknown" and command.family in ("switch", "gateway"):
            reply["observation"] = self._staging.observe(command)
        return reply
