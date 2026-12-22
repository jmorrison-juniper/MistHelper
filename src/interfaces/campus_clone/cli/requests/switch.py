"""Keep the selected MSP separate from the aggregate directory for manual previews."""

from __future__ import annotations

import logging
from abc import abstractmethod
from dataclasses import asdict, dataclass
from typing import Protocol, runtime_checkable

from src.interfaces.campus_clone.cli.requests.component_selection import ComponentSelectionCli
from src.interfaces.campus_clone.cli.requests.directory import Choices, DirectoryPage
from src.interfaces.campus_clone.cli.requests.review import SwitchDisplay
from src.interfaces.campus_clone.cli.validation import ChoiceValidator
from src.interfaces.campus_clone.discovery.inventory_pages.resources.fabric import FabricReport, FabricSettings
from src.interfaces.campus_clone.discovery.inventory_pages.resources.selection import CampusScope, DeviceSurvey
from src.interfaces.campus_clone.discovery.inventory_pages.resources.templates import TemplatePrefixes, TemplateReport
from src.interfaces.campus_clone.discovery.site.devices.rules.field_rules import FieldRules
from src.interfaces.campus_clone.domain.device_selection import Device, DeviceRequest, DeviceSelector
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.addressing.placement.preview import FabricPool, PreviewError
from src.interfaces.campus_clone.planning.composition.networks import NetworkReport
from src.mist.access.auth.operator.worker.campus.schema import CampusRequest, CampusRows
from src.mist.access.auth.operator.worker.campus.staging.commands import Decision, SwitchCommand
from src.mist.access.auth.operator.worker.campus.staging.schema import SwitchRequest, SwitchScope

LOGGER = logging.getLogger(__name__)


@runtime_checkable
class CampusService(Protocol):
    """Require a private operator command channel, not a general Mist API client."""

    @abstractmethod
    def run_campus(self, token: str, message: dict[str, object]) -> dict[str, object]:
        """Run one fixed operation in the worker that owns this login."""
        raise NotImplementedError

    @abstractmethod
    def status(self, token: str) -> dict[str, object]:
        """Check the same login before and after each exchange."""
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class SwitchOutcome:
    """Never interpret a processed command as proof of a successful submission."""

    text: str
    successful: bool

    UNKNOWN = "Unknown result. Check the lab and the saved result. Do not submit again."
    MESSAGES = {
        "created": "Created and verified one unattached template. No site or device changed.",
        "failed": "Mist rejected the request. Check the account and settings before a new review.",
        "blocked": "The review expired or a check failed. Check the lab and start a new review.",
        "unknown": UNKNOWN,
        "canceled": "Canceled the review. No template was submitted.",
    }

    @classmethod
    def validate(cls, operation: str, reply: object) -> str | None:
        """A cancellation, a submission, and a history read have different valid results."""
        envelope = SwitchCommand.fields(reply, {"ok", "status"})
        status = envelope["status"]
        if envelope["ok"] is not True:
            raise ValueError("Invalid result.")
        if operation == "result" and status is None:
            return None
        if not isinstance(status, str) or status not in cls.MESSAGES:
            raise ValueError("Invalid status.")
        if (operation == "cancel") != (status == "canceled"):
            raise ValueError("Unexpected status.")
        return status

    @classmethod
    def describe(cls, operation: str, reply: object) -> SwitchOutcome:
        """A lost or inconsistent submission reply must not invite a second attempt."""
        try:
            status = cls.validate(operation, reply)
        except ValueError:
            LOGGER.error("The private template command has no verified result.")
            if operation == "apply" and reply != {"ok": False, "reason": "invalid_switch_review"}:
                return cls(cls.UNKNOWN, False)
            raise PreviewError("Cannot verify the review or result. Check the lab before a new review.") from None
        if status is None:
            return cls("No result exists for this operator, scope, and name. Check the lab before a new review.", False)
        return cls(cls.MESSAGES[status], status in ("created", "canceled"))

    @classmethod
    def paired(cls, reply: object) -> SwitchOutcome:
        """Require a result for each action and a possible sequence before reporting either success."""
        if reply == {"ok": False, "reason": "invalid_switch_review"}:
            raise PreviewError("The paired review expired or was already used. Check both results.")
        try:
            fields = SwitchCommand.fields(reply, {"ok", "switch", "gateway"})
            first, second = fields["switch"], fields["gateway"]
            allowed = ("created", "failed", "unknown", "blocked")
            expected = ("skipped",) if first in ("blocked", "unknown") else allowed
            if fields["ok"] is not True or first not in allowed or second not in expected:
                raise ValueError("Invalid action sequence.")
        except ValueError:
            LOGGER.error("The template pair has no verified result.")
            return cls(cls.UNKNOWN + " Check both saved template results.", False)
        message = "Skipped. Check the switch result first." if second == "skipped" else cls.MESSAGES[second]
        return cls(f"Switch: {cls.MESSAGES[first]} Gateway: {message}", first == second == "created")


@dataclass(frozen=True, slots=True, repr=False)
class SwitchFlow:
    """Bind every list and decision to the original operator."""

    service: CampusService
    token: str

    def _require_login(self) -> None:
        """Reject stale replies and sessions without a verified MSP grant."""
        state = self.service.status(self.token)
        if state.get("signed_in") is not True or state.get("msp_operator") is not True:
            raise PreviewError("The MSP session ended. Sign in again.")

    def _send(self, message: dict[str, object]) -> dict[str, object]:
        """Use fixed operation names only and never repeat an uncertain submission."""
        self._require_login()
        LOGGER.info("Requesting a private campus operation.")
        try:
            reply = self.service.run_campus(self.token, message)
        except (OSError, EOFError) as error:
            LOGGER.error("The campus worker connection failed with %s.", type(error).__name__)
            if message["name"] == "apply":
                raise PreviewError(SwitchOutcome.UNKNOWN) from None
            raise PreviewError("The campus worker did not respond. Check your login.") from None
        try:
            self._require_login()
        except PreviewError:
            if message["name"] == "apply":
                raise PreviewError(SwitchOutcome.UNKNOWN) from None
            raise
        LOGGER.debug("Received the campus reply for the original login.")
        return reply

    def _rows(self, name: str, scope: dict[str, str]) -> list[object]:
        """Do not show a partial inventory when a worker refuses a page."""
        message: dict[str, object] = {"op": "campus", "name": name, "args": scope}
        CampusRequest.parse(message)
        received = self._send(message)
        if received.get("ok") is not True:
            raise PreviewError("Mist could not verify the complete list. Check access and the selected scope.")
        reply = SwitchCommand.fields(received, {"ok", "rows"})
        CampusRows.bounded(reply)
        rows = reply["rows"]
        if not isinstance(rows, list):
            raise PreviewError("Mist could not verify the complete list.")
        return rows

    def choices(self, **scope: str) -> Choices:
        """Use the explicit MSP grant for organization and site selection."""
        if len(scope) > 2:
            raise PreviewError("Select one MSP and at most one organization per site list.")
        name = ("msps", "organizations", "sites")[len(scope)]
        rows = self._rows(name, scope)
        records = [SwitchCommand.fields(row, {"id", "name"}) for row in rows]
        validator = ChoiceValidator()
        if name == "msps":
            return validator.msp_choices(
                [{**row, "name": "Name unavailable" if row["name"] is None else row["name"]} for row in records]
            )
        if name == "sites":
            org = scope["org_id"]
            return validator.site_choices([{**row, "org_id": org} for row in records], org)
        return validator.org_choices(records)

    def inventory(self, scope: CampusScope) -> DeviceSurvey:
        """Use one verified MSP for both lists. Do not use the aggregate preview directory."""
        source = self._devices(scope.msp, scope.source)
        lab = self._devices(scope.msp, scope.destination)
        return DeviceSurvey(scope, source, lab)

    def compare(
        self, survey: DeviceSurvey, request: DeviceRequest, components: tuple[str, ...], pool: FabricPool | None
    ) -> tuple[str, ...]:
        """Validate the choices before requesting any additional private observations."""
        labels = dict(ComponentSelectionCli.CATEGORIES)
        counts = survey.report(request, components, labels)
        scope = survey.scope
        counts = (*counts, *self._unavailable(components, labels))
        networks = None
        if "networks" in components:
            networks, observations = self._networks(scope)
            counts = (*counts, *observations)
        if "fabric_topology" in components:
            selected = DeviceSelector().resolve(request, survey.source)
            production = self._fabric(survey, "Source", pool is not None)
            destination = self._fabric(survey, "Lab", pool is not None)
            counts = (*counts, *production.compare(destination, selected))
            if pool and networks:
                counts = (
                    *counts,
                    *FabricSettings(production, destination, self._template_prefixes(scope)).preview(
                        selected, networks, pool
                    ),
                )
        if not {"switch_templates", "gateway_templates"}.intersection(components):
            return counts
        source = self._templates(scope.msp, scope.source, "Source")
        lab = self._templates(scope.msp, scope.destination, "Lab")
        return (*counts, *source, *lab, "These IDs do not establish inheritance order or complete settings.")

    @staticmethod
    def _unavailable(components: tuple[str, ...], labels: dict[str, str]) -> tuple[str, ...]:
        """Do not treat a requested component label as a verified inventory."""
        supported = {"fabric_topology", "switch_templates", "gateway_templates", "networks"}
        return tuple(
            f"Settings unavailable in this comparison: {labels[key]}" for key in components if key not in supported
        )

    def _networks(self, scope: CampusScope) -> tuple[tuple[NetworkReport, NetworkReport], tuple[str, ...]]:
        """Require both inventories and their routing references before showing either one."""
        reports = []
        try:
            for site in (scope.source, scope.destination):
                args = {"msp_id": scope.msp, "org_id": site.org_id, "site_id": site.site_id}
                message: dict[str, object] = {"op": "campus", "name": "networks", "args": args}
                CampusRequest.parse(message)
                reply = CampusRows.bounded(self._send(message))
                reports.append(NetworkReport.parse(reply, site))
            return (reports[0], reports[1]), reports[0].compare(reports[1])
        except (ValueError, TypeError, RecursionError):
            LOGGER.error("Cannot verify both organization network inventories.")
            raise PreviewError(
                "Network comparison unavailable. Check access, page counts, and network names."
            ) from None

    def _fabric(self, survey: DeviceSurvey, side: str, planning: bool) -> FabricReport:
        """Do not display partial or stale fabric observations."""
        site = survey.scope.source if side == "Source" else survey.scope.destination
        devices = survey.source if side == "Source" else survey.lab
        scope = {"msp_id": survey.scope.msp, "org_id": site.org_id, "site_id": site.site_id}
        message: dict[str, object] = {"op": "campus", "name": "fabric_plan" if planning else "fabric", "args": scope}
        CampusRequest.parse(message)
        reply = self._send(message)
        LOGGER.info("Checking the %s site EVPN membership.", side)
        try:
            report = FabricReport.parse(reply, site.site_id, devices, planning)
        except (ValueError, TypeError, RecursionError):
            LOGGER.error("Cannot verify the %s site EVPN evidence.", side)
            raise PreviewError(
                f"{side} EVPN roles are unavailable. Check access, topology options, and paging."
            ) from None
        LOGGER.debug("Checked %d %s site topologies.", report.count, side)
        return report

    def _template_prefixes(self, scope: CampusScope) -> frozenset[str]:
        """Require verified lab protections even if the operator did not select template comparison."""
        site = scope.destination
        args = {"msp_id": scope.msp, "org_id": site.org_id, "site_id": site.site_id}
        message: dict[str, object] = {"op": "campus", "name": "template_prefixes", "args": args}
        CampusRequest.parse(message)
        LOGGER.info("Checking direct and inherited switch and gateway templates in the lab.")
        reply = self._send(message)
        try:
            result = TemplatePrefixes.parse(reply, site)
        except (ValueError, TypeError, RecursionError):
            LOGGER.error("Cannot verify the lab template prefixes.")
            raise PreviewError("Check switch and gateway assignments, network settings, and MSP access.") from None
        LOGGER.debug("Checked %d distinct lab template prefixes.", len(result.prefixes))
        return result.prefixes

    def _templates(self, msp: str, site: SiteScope, side: str) -> tuple[str, ...]:
        """Do not release either site's references if the other read fails."""
        scope = {"msp_id": msp, "org_id": site.org_id, "site_id": site.site_id}
        message: dict[str, object] = {"op": "campus", "name": "templates", "args": scope}
        CampusRequest.parse(message)
        reply = self._send(message)
        try:
            return TemplateReport.parse(reply).lines(side)
        except (ValueError, TypeError, RecursionError):
            LOGGER.error("Cannot verify the %s template evidence.", side)
            raise PreviewError(f"{side} template references are unavailable. Check the site and MSP access.") from None

    def _devices(self, msp: str, site: SiteScope) -> tuple[Device, ...]:
        """Validate the bounded projection again before displaying worker data."""
        rows = self._rows("devices", {"msp_id": msp, "org_id": site.org_id, "site_id": site.site_id})
        if len(rows) > 200:
            raise PreviewError("The device list exceeds 200 entries. No partial selection is available.")
        devices = []
        for row in rows:
            record = SwitchCommand.fields(row, {"id", "type", "model"})
            identifier = CampusRequest.identifier(record["id"])
            kind = FieldRules.require_device_type("device type", record["type"])
            devices.append(Device(identifier, kind, site.site_id, FieldRules.optional_model(record["model"])))
        return tuple(devices)

    def sites(self, msp: str, source: str, destination: str) -> DirectoryPage:
        """Show only the sites of two different organizations in this MSP."""
        choices = self.choices(msp_id=msp)
        selected = tuple(item for key in (source, destination) for item in choices if item.scope_id == key)
        if len(selected) != 2:
            raise PreviewError("An organization is no longer available under this MSP.")
        ChoiceValidator.require_distinct("organization", *selected)
        return DirectoryPage(selected, tuple(self.choices(msp_id=msp, org_id=item.scope_id) for item in selected))

    @staticmethod
    def _operation(scope: SwitchScope, paired: bool) -> str:
        """A paired request must supply a complete switch allocation, not a result scope."""
        if paired:
            if not isinstance(scope, SwitchRequest) or scope.family != "switch":
                raise PreviewError("Use the switch request for a paired review.")
            return "pair_review"
        return "review" if isinstance(scope, SwitchRequest) else "result"

    def inspect(self, scope: SwitchScope, *, paired: bool = False) -> SwitchDisplay | str:
        """Only a complete allocation can request a new review. A result never authorizes a submission."""
        operation = self._operation(scope, paired)
        reply = self._send({"op": "campus_switch", "name": operation, "args": asdict(scope)})
        if not isinstance(scope, SwitchRequest):
            status = SwitchOutcome.describe(operation, reply)
            return f"Saved {scope.family} template result for {scope.name}: {status.text}"
        if reply == {"ok": False, "reason": "switch_reserved"}:
            raise PreviewError("A previous submission reserves this name. Check the saved result and the lab.")
        if paired and reply == {"ok": False, "reason": "switch_unavailable"}:
            raise PreviewError(
                "Check both source assignments, the standalone gateway, and both lab names. "
                "If the explicit subnets differ, enter the complete source list instead of auto."
            )
        if reply == {"ok": False, "reason": "switch_unavailable"} and scope.family == "gateway":
            raise PreviewError(
                "Cannot verify the gateway review. Check the MSP grant, direct standalone assignment, and lab name. "
                "Check the pool, subnets, and routing references. External services are preview only."
            )
        return SwitchDisplay.parse(scope, reply, paired=paired)

    def decide(self, reference: str, answer: str) -> str:
        """Only the worker can resolve the reference or use its original settings."""
        message = SwitchDisplay.decision(reference, answer)
        return self.submit(message).text

    def submit(self, message: dict[str, object]) -> SwitchOutcome:
        """Accept only terminal or browser decisions and interpret the private outcome."""
        if message.get("name") not in ("apply", "cancel"):
            raise PreviewError("Submit only a template decision.")
        command = SwitchCommand.parse(message)
        if not isinstance(command, Decision):
            raise PreviewError("A template decision is required.")
        reply = self._send(message)
        if command.answer is not None and command.reference.startswith("pair-"):
            return SwitchOutcome.paired(reply)
        return SwitchOutcome.describe(str(message["name"]), reply)
