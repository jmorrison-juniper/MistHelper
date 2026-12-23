"""Keep the selected MSP separate from the aggregate directory for manual previews."""

from __future__ import annotations

import logging
from abc import abstractmethod
from dataclasses import asdict, dataclass, replace
from typing import Protocol, runtime_checkable

from src.interfaces.campus_clone.cli.requests.component_selection import ComponentSelectionCli
from src.interfaces.campus_clone.cli.requests.device_selection import DeviceMap
from src.interfaces.campus_clone.cli.requests.directory import Choices, DirectoryPage
from src.interfaces.campus_clone.cli.requests.review import (
    BuildDisplay,
    PolicyPlan,
    ProfileDisplay,
    ProfilePlan,
    SelectedPlan,
    SwitchDisplay,
)
from src.interfaces.campus_clone.cli.validation import ChoiceValidator
from src.interfaces.campus_clone.discovery.inventory_pages.resources.fabric import (
    DeviceRouting,
    FabricReport,
    FabricSettings,
)
from src.interfaces.campus_clone.discovery.inventory_pages.resources.selection import (
    CampusScope,
    DeviceChoices,
    DeviceSurvey,
    SelectedDevices,
)
from src.interfaces.campus_clone.discovery.inventory_pages.resources.templates import (
    LabPrefixes,
    LabServices,
    SitePrefixes,
    TemplateReport,
)
from src.interfaces.campus_clone.discovery.site.devices.behavior.switch_interfaces import SwitchInterfaces
from src.interfaces.campus_clone.discovery.site.devices.rules.field_rules import FieldRules
from src.interfaces.campus_clone.discovery.site.devices.schema.routers import RouterPair
from src.interfaces.campus_clone.domain.device_selection import Device
from src.interfaces.campus_clone.domain.plan.source import RouterEvidence, SourceEvidence
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.addressing.placement.preview import FabricPool, PreviewError
from src.interfaces.campus_clone.planning.composition import AssignedTemplate
from src.interfaces.campus_clone.planning.composition.networks import NetworkReport
from src.interfaces.campus_clone.planning.composition.services import ServiceMatches
from src.mist.access.auth.operator.worker.campus.schema import CampusRequest, CampusRows, TemplateRefusal
from src.mist.access.auth.operator.worker.campus.staging.commands import Decision, SwitchCommand
from src.mist.access.auth.operator.worker.campus.staging.inventory.generation import BuildResult
from src.mist.access.auth.operator.worker.campus.staging.inventory.generation.report import BuildReport
from src.mist.access.auth.operator.worker.campus.staging.inventory.profile_schema import ProfileDevices
from src.mist.access.auth.operator.worker.campus.staging.schema import (
    BuildRequest,
    PolicyPairRequest,
    PolicyRequest,
    SwitchRequest,
    SwitchScope,
)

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
    SITE_CREATED = "Created and verified the new site and both template assignments. No device moved."
    SITE_SKIPPED = "Skipped the site. Check both template results and private storage."
    SKIPPED = "Skipped. Check the switch result first."
    PROFILE_CREATED = "Created and verified the device profile. No device assignment occurred."
    PROFILE_SKIPPED = "Skipped. Check earlier profile results and private storage."
    MESSAGES = {
        "created": "Created and verified one unattached template. No site or device changed.",
        "failed": "Mist rejected the request. Check the account and settings before a new review.",
        "blocked": "The review expired or a check failed. Check the source and lab before a new review.",
        "unknown": UNKNOWN,
        "canceled": "Canceled the review. No template was submitted.",
    }

    @classmethod
    def build(cls, operation: str, reply: object) -> SwitchOutcome:
        """Never present a generated comparison as a stored or active topology."""
        messages = {
            "generated": "Mist generated matching EVPN infrastructure. The lab checks found no change. "
            "This result does not verify port roles or connectivity.",
            "different": "Mist generated different EVPN settings or member addresses. "
            "Check the roles, links, pods, and address pools. The lab checks found no change.",
            "blocked": cls.MESSAGES["blocked"],
            "failed": cls.MESSAGES["failed"],
            "unknown": cls.UNKNOWN + " The worker reserves this lab site across logins.",
        }
        if operation == "cancel":
            cls.validate("cancel", reply)
            return cls("Canceled the EVPN build. No generation request was sent.", True)
        status, detail = cls._build_status(operation, reply)
        if operation == "result" and status is None:
            return cls("No saved build for this name and site pair.", True)
        if not isinstance(status, str) or status not in messages:
            raise PreviewError(cls.UNKNOWN)
        return cls(messages[status] + detail, status == "generated")

    @classmethod
    def _build_status(cls, operation: str, reply: object) -> tuple[object, str]:
        """Accept only fixed comparison categories on a fresh generation response."""
        if not isinstance(reply, dict) or reply.get("ok") is not True:
            raise PreviewError(cls.UNKNOWN)
        status = reply.get("status")
        if operation == "apply" and status == "different":
            reason = reply.get("difference")
            if set(reply) != {"ok", "status", "difference"} or reason not in BuildResult.CATEGORIES:
                raise PreviewError(cls.UNKNOWN)
            return status, f" First difference: {reason}."
        if set(reply) != {"ok", "status"}:
            raise PreviewError(cls.UNKNOWN)
        return status, ""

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
    def _pair(cls, reply: object) -> SwitchOutcome:
        """Reject impossible ordering before interpreting any dependent site result."""
        fields = SwitchCommand.fields(reply, {"ok", "switch", "gateway"})
        first, second = fields["switch"], fields["gateway"]
        allowed = ("created", "failed", "unknown", "blocked")
        expected = ("skipped",) if first in ("blocked", "unknown") else (*allowed, "skipped")
        if fields["ok"] is not True or first not in allowed or second not in expected:
            raise ValueError("Invalid action sequence.")
        message = cls.SKIPPED if second == "skipped" else cls.MESSAGES[second]
        return cls(f"Switch: {cls.MESSAGES[first]} Gateway: {message}", first == second == "created")

    @classmethod
    def paired(cls, reply: object) -> SwitchOutcome:
        """Report uncertainty for the entire pair if either result is invalid."""
        if reply == {"ok": False, "reason": "invalid_switch_review"}:
            raise PreviewError("The paired review expired or was already used. Check both results.")
        try:
            return cls._pair(reply)
        except ValueError:
            LOGGER.error("The template pair has no verified result.")
            return cls(cls.UNKNOWN + " Check both saved template results.", False)

    @classmethod
    def profiles(cls, reply: object) -> SwitchOutcome:
        """Never convert an invalid pair or an interrupted reply into success."""
        try:
            fields = SwitchCommand.fields(reply, {"ok", "first", "second"})
            first, second = fields["first"], fields["second"]
            allowed = ("created", "failed", "unknown", "blocked")
            expected = ("skipped",) if first in ("blocked", "unknown") else (*allowed, "skipped")
            if fields["ok"] is not True or first not in allowed or second not in expected:
                raise ValueError("Invalid gateway profile sequence.")
        except ValueError:
            LOGGER.error("Cannot verify both gateway profile outcomes.")
            return cls(cls.UNKNOWN + " Check both saved profile results.", False)
        messages = {**cls.MESSAGES, "created": cls.PROFILE_CREATED, "skipped": cls.PROFILE_SKIPPED}
        return cls(f"Profile 1: {messages[first]} Profile 2: {messages[second]}", first == second == "created")

    @classmethod
    def numbered_profiles(cls, reply: object, count: int) -> SwitchOutcome:
        """Refuse missing outcomes or a submission after an uncertain result."""
        try:
            fields = SwitchCommand.fields(reply, {"ok", "statuses"})
            return cls._numbered(fields, count)
        except ValueError:
            LOGGER.error("Cannot verify the device profile results.")
            return cls(cls.UNKNOWN + " Check each saved profile result.", False)

    @classmethod
    def _numbered(cls, fields: dict[str, object], count: int) -> SwitchOutcome:
        """Validate the full profile sequence before interpreting dependent results."""
        statuses = fields["statuses"]
        if fields["ok"] is not True or not isinstance(statuses, list) or len(statuses) != count:
            raise ValueError("The device profile count changed.")
        messages = {**cls.MESSAGES, "created": cls.PROFILE_CREATED, "skipped": cls.PROFILE_SKIPPED}
        lines = []
        stopped = False
        for index, status in enumerate(statuses, 1):
            allowed = ("skipped",) if stopped else ("created", "failed", "unknown", "blocked", "skipped")
            if status not in allowed or (index == 1 and status == "skipped"):
                raise ValueError("Invalid device profile sequence.")
            stopped = status not in ("created", "failed")
            lines.append(f"Profile {index}: {messages[status]}")
        return cls(" ".join(lines), statuses == ["created"] * count)

    @classmethod
    def campus(cls, reply: object, count: int) -> SwitchOutcome:
        """Do not report a site success after a stopped profile batch or a missing dependency."""
        try:
            fields = SwitchCommand.fields(reply, {"ok", "statuses", "switch", "gateway", "site"})
            profiles = cls._numbered(fields, count)
            if fields["switch"] == fields["gateway"] == fields["site"] == "skipped":
                return cls(profiles.text + " Skipped both templates and the new site.", False)
            if fields["statuses"][-1] not in ("failed", "created"):
                raise ValueError("Unexpected submission after the profiles stopped.")
            site = cls.site({key: fields[key] for key in ("ok", "switch", "gateway", "site")})
            return cls(f"{profiles.text} {site.text}", profiles.successful and site.successful)
        except ValueError:
            LOGGER.error("Cannot verify the campus results.")
            return cls(cls.UNKNOWN + " Check each profile, template, and site result.", False)

    @classmethod
    def site(cls, reply: object) -> SwitchOutcome:
        """Reject an impossible site result and report partial success without implying a rollback."""
        if reply == {"ok": False, "reason": "invalid_switch_review"}:
            raise PreviewError("The site review expired or was already used. Check all three results.")
        try:
            fields = SwitchCommand.fields(reply, {"ok", "switch", "gateway", "site"})
            pair = cls._pair({key: fields[key] for key in ("ok", "switch", "gateway")})
            status = fields["site"]
            if status == "skipped":
                return cls(f"{pair.text} {cls.SITE_SKIPPED}", False)
            if not pair.successful or status not in ("created", "failed", "blocked", "unknown"):
                raise ValueError("The site requires both templates.")
        except ValueError:
            LOGGER.error("Cannot verify the three campus results.")
            return cls(cls.UNKNOWN + " Check all three saved results.", False)
        message = cls.SITE_CREATED if status == "created" else cls.MESSAGES[status]
        return cls(f"Switch and gateway templates: created and verified. Site: {message}", status == "created")


class SavedTemplate:
    """Keep recovery observations separate from immediate creation replies."""

    OBSERVATIONS = {
        "matching": "The current lab settings match. This does not prove who created the template.",
        "different": "The current lab settings differ. Check the name and settings with the lab administrator.",
        "absent": "No matching name appears in the current lab list. A request can still be in progress.",
        "unavailable": "Cannot compare current lab settings. Check access and the lab inventory.",
    }

    @classmethod
    def validate(cls, family: str, reply: object) -> tuple[str | None, str | None]:
        """A deferred template can be skipped, but only an uncertain template has an observation."""
        if not isinstance(reply, dict) or reply.get("ok") is not True:
            raise ValueError("Invalid saved result.")
        if family in ("switch", "gateway") and reply.get("status") == "unknown":
            observation = SwitchCommand.fields(reply, {"ok", "status", "observation"})["observation"]
            if not isinstance(observation, str) or observation not in cls.OBSERVATIONS:
                raise ValueError("Invalid destination observation.")
            return "unknown", observation
        if reply == {"ok": True, "status": "skipped"}:
            return "skipped", None
        return SwitchOutcome.validate("result", reply), None

    @classmethod
    def describe(cls, scope: SwitchScope, reply: object) -> str:
        """Keep all private evidence out of the recovery message."""
        try:
            status, observation = cls.validate(scope.family, reply)
        except ValueError:
            LOGGER.error("Cannot verify the private template result.")
            raise PreviewError("Cannot verify the saved result. Check the lab. Do not submit again.") from None
        resource = scope.family if scope.family in ("site", "profile") else f"{scope.family} template"
        label = f"Saved {resource} result for {scope.name}: "
        if scope.family == "switch" and status == "skipped":
            return label + "Skipped. Check the profile results and private storage."
        if scope.family == "profile" and status in ("created", "skipped"):
            return label + (SwitchOutcome.PROFILE_CREATED if status == "created" else SwitchOutcome.PROFILE_SKIPPED)
        if observation is not None:
            return f"{label}{SwitchOutcome.UNKNOWN} {cls.OBSERVATIONS[observation]}"
        return label + cls._message(status, scope.family == "site")

    @staticmethod
    def _message(status: str | None, site: bool) -> str:
        """A completed template can have a later site assignment."""
        if status == "skipped":
            return SwitchOutcome.SITE_SKIPPED if site else SwitchOutcome.SKIPPED
        if status is None:
            return "No result exists for this operator, scope, and name. Check the lab before a new review."
        if status == "created":
            if site:
                return SwitchOutcome.SITE_CREATED
            return "Created and verified the template. Check the site result for any later assignment."
        return SwitchOutcome.MESSAGES[status]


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

    def device_map(self, survey: DeviceSurvey, text: str) -> tuple[str, ...]:
        """Return a read-only hardware map only while both numbered lists remain current."""
        mapping = DeviceMap.parse(survey, text)
        links: tuple[str, ...] = ()
        if mapping.switches:
            source_report = self._fabric(survey, "Source", True)
            links = mapping.links(source_report, self._lab_targets(survey, tuple(mapping.switches.values())))
        scope = survey.scope
        if self.inventory(scope) != survey:
            raise PreviewError("The device inventory changed. Select the sites and devices again.")
        return (
            f"MSP: {scope.msp}",
            f"Source organization: {scope.source.org_id} / site: {scope.source.site_id}",
            f"Lab organization: {scope.destination.org_id} / site: {scope.destination.site_id}",
            "Proposed device map only. No device or topology changed.",
            *(
                f"{source.device_type} {source.model}: {source.identifier} -> {lab.identifier}"
                for source, lab in mapping.pairs
            ),
            *links,
            "Check device use, ports, cabling, and management connectivity separately.",
        )

    def build_review(self, survey: DeviceSurvey, pairs: str, name: str, pool: FabricPool) -> BuildDisplay:
        """Resolve the displayed switch numbers before the worker checks their private hardware identities."""
        mapping = DeviceMap.parse(survey, pairs)
        switches = mapping.switches
        if len(switches) != len(mapping.pairs) or not 2 <= len(switches) <= 100:
            raise PreviewError("Map two to 100 switches only.")
        args = {
            **asdict(survey.scope),
            "name": name,
            "pool": pool.pool,
            "protected": pool.protected,
            "members": list(switches),
            "targets": list(switches.values()),
        }
        message: dict[str, object] = {"op": "campus_switch", "name": "build_review", "args": args}
        request = SwitchCommand.parse(message)
        if not isinstance(request, BuildRequest) or self.inventory(survey.scope) != survey:
            raise PreviewError("The device inventory changed. Select both sites again.")
        report = BuildReport(request, tuple(str(source.model) for source, _ in mapping.pairs))
        return BuildDisplay.parse(report, self._send(message))

    def _lab_targets(self, survey: DeviceSurvey, switches: tuple[str, ...]) -> FabricReport:
        """Require an explicit organization check in addition to site role evidence."""
        scope = survey.scope.destination
        args = {
            "msp_id": survey.scope.msp,
            "org_id": scope.org_id,
            "site_id": scope.site_id,
            "switches": list(switches),
        }
        message: dict[str, object] = {"op": "campus", "name": "fabric_targets", "args": args}
        LOGGER.info("Checking site and organization EVPN membership for lab switches.")
        try:
            CampusRequest.parse(message)
            response = self._send(message)
            if not isinstance(response, dict):
                raise ValueError("Invalid lab membership report.")
            reply = response.copy()
            if reply.pop("targets", None) != list(switches) or reply.pop("org_id", None) != scope.org_id:
                raise ValueError("Missing lab membership evidence.")
            report = FabricReport.parse(reply, scope.site_id, survey.lab)
        except PreviewError:
            raise
        except (ValueError, TypeError, RecursionError):
            LOGGER.error("Cannot verify the selected lab switches.")
            raise PreviewError("Check lab switch identities, access, and organization EVPN membership.") from None
        LOGGER.debug("Verified membership evidence for %d lab switches.", len(switches))
        return report

    def compare(
        self, survey: DeviceSurvey, choices: DeviceChoices
    ) -> tuple[tuple[str, ...], SelectedPlan | ProfilePlan | None]:
        """Validate the choices before requesting any additional private observations."""
        components = choices.components
        labels = dict(ComponentSelectionCli.CATEGORIES)
        selection = choices.resolve(survey.source)
        counts = survey.report(selection, labels)
        scope = survey.scope
        templates, references = self._selected_templates(scope, components, choices.pool is not None)
        unavailable = self._unavailable(selection, labels, templates)
        counts = (*counts, *unavailable)
        networks = None
        if "networks" in components:
            networks, observations = self._networks(scope)
            counts = (*counts, *observations)
        if "fabric_topology" not in components:
            return (*counts, *references), None
        fabric, plan = self._fabric_plan(survey, selection, networks, templates)
        if isinstance(plan, SelectedPlan):
            fabric, plan = self._review_scope(plan, selection, fabric, complete=not unavailable)
        return (*counts, *fabric, *references), plan

    def _fabric_plan(
        self,
        survey: DeviceSurvey,
        selection: SelectedDevices,
        networks: tuple[NetworkReport, NetworkReport] | None,
        templates: tuple[AssignedTemplate, ...],
    ) -> tuple[tuple[str, ...], SelectedPlan | ProfilePlan | None]:
        """Use one verified topology for the full comparison and any separate review."""
        selected = selection.selected
        pool = selection.choices.pool
        production = self._fabric(survey, "Source", pool is not None, selection.interface_switches)
        destination = self._fabric(survey, "Lab", pool is not None)
        counts = production.compare(destination, selected)
        if not pool or not networks:
            return counts, None
        exclusions = LabPrefixes(
            self._lab_prefixes(survey.scope, "template_prefixes"),
            self._lab_prefixes(survey.scope, "management_prefixes"),
            self._lab_prefixes(survey.scope, "fabric_prefixes"),
        )
        settings = FabricSettings(production, destination, exclusions, templates)
        lines, plan = self._translated(survey, selection, settings, networks)
        return (*counts, *lines), plan

    def _translated(
        self,
        survey: DeviceSurvey,
        selection: SelectedDevices,
        settings: FabricSettings,
        networks: tuple[NetworkReport, NetworkReport],
    ) -> tuple[tuple[str, ...], SelectedPlan | ProfilePlan | None]:
        """Only a translated plan with the original source evidence can enter review."""
        pool = selection.choices.pool
        if pool is None:
            raise PreviewError("Supply a lab pool for the fabric map.")
        routers, pair = self._router_plan(survey.scope, selection)
        preview, lines = settings.preview(selection.selected, networks, pool, routers)
        if routers:
            lines = (*lines, *DeviceRouting.lines(routers, preview))
        evidence = SourceEvidence(
            survey.source_fingerprint(),
            networks[0].fingerprint,
            settings.source.fingerprint,
            pair,
            selection.interface_switches,
        )
        plan = SelectedPlan(survey.scope, pool, preview, settings.templates, evidence)
        if settings.templates:
            return self._site_profiles(plan, selection, settings, routers, lines)
        devices, message = self._profile_devices(selection, settings.source.interfaces, routers)
        if devices is None:
            return (*lines, *message), None
        members = tuple(item.identifier for item in selection.selected if item.device_type == "switch")
        return lines, ProfilePlan(plan, settings.selected_topology(selection.selected), members, devices)

    @staticmethod
    def _site_profiles(
        plan: SelectedPlan,
        selection: SelectedDevices,
        settings: FabricSettings,
        routers: RouterPair | None,
        lines: tuple[str, ...],
    ) -> tuple[tuple[str, ...], SelectedPlan]:
        """Keep the existing template choices separate from the larger optional decision."""
        components = {
            "fabric_topology",
            "device_configuration",
            "switch_templates",
            "gateway_templates",
            "networks",
            "routing",
            "routing_policies",
        }
        if not plan.site_eligible or set(selection.choices.components) != components or not routers:
            return lines, plan
        devices, message = SwitchFlow._interface_profiles(selection, settings.source.interfaces, routers)
        if not devices:
            return (*lines, *message), plan
        topology = settings.selected_topology(selection.selected)
        profiles = ProfilePlan(plan, topology, selection.interface_switches, devices)
        return lines, replace(plan, profiles=profiles)

    @staticmethod
    def _profile_devices(
        selection: SelectedDevices, interfaces: SwitchInterfaces, routers: RouterPair | None
    ) -> tuple[ProfileDevices | None, tuple[str, ...]]:
        """Never silently omit another selected device type from a switch profile decision."""
        components = set(selection.choices.components)
        routing = {"fabric_topology", "networks", "routing", "routing_policies"}
        if components == routing:
            return ProfileDevices(None, routers) if routers else None, ()
        combined = components == routing | {"device_configuration"}
        if not combined and components != {"fabric_topology", "networks", "device_configuration"}:
            return None, ()
        if combined and not routers:
            return None, ("For combined profiles, select one to five switches and two gateways only.",)
        return SwitchFlow._interface_profiles(selection, interfaces, routers)

    @staticmethod
    def _interface_profiles(
        selection: SelectedDevices, interfaces: SwitchInterfaces, routers: RouterPair | None
    ) -> tuple[ProfileDevices | None, tuple[str, ...]]:
        """Require an interface for every selected switch and no unaccounted device."""
        count = len(selection.interface_switches)
        if not 1 <= count <= 5 or len(selection.selected) != count + (2 if routers else 0):
            if routers:
                return None, ("For combined profiles, select one to five switches and two gateways only.",)
            return None, ("For profiles, select only one to five switches.",)
        if not interfaces.devices or not all(addresses for _, addresses in interfaces.devices):
            return None, ("Each profile needs an explicit additional static interface.",)
        return ProfileDevices(interfaces, routers), ()

    def _review_scope(
        self, plan: SelectedPlan, selection: SelectedDevices, lines: tuple[str, ...], *, complete: bool
    ) -> tuple[tuple[str, ...], SelectedPlan | None]:
        """Require the full comparison before offering an independent switch decision."""
        supported = plan.supported(selection.selected)
        if not any(item.services for item in plan.templates):
            if supported:
                return lines, plan
            reason = "For review, select matching source device types and a standalone gateway if applicable."
            return (*lines, reason), None
        services = self._service_report(plan.scope, plan.preview.routing)
        eligible = complete and supported and "application_policies" in selection.choices.components
        if eligible and services.permits_review(selection.choices.components):
            return (*lines, *services.lines(review=True)), PolicyPlan.select(plan, selection.selected)
        report = services.lines()
        switch = plan.independent_switch() if eligible else None
        if switch is None:
            return (*lines, *report, "No service or template will change."), None
        LOGGER.info("Offering a separate switch review. The gateway service dependencies remain unresolved.")
        return (*lines, *report, SwitchDisplay.BLOCKED_GATEWAY), switch

    def _router_plan(
        self, scope: CampusScope, selection: SelectedDevices
    ) -> tuple[RouterPair | None, RouterEvidence | None]:
        """Do not request settings for other gateways or display either half of an invalid pair."""
        if not selection.device_routing:
            return None, None
        routers = selection.gateways
        site = scope.source
        args = {"msp_id": scope.msp, "org_id": site.org_id, "site_id": site.site_id}
        args.update(first=routers[0].identifier, second=routers[1].identifier)
        message: dict[str, object] = {"op": "campus", "name": "router_plan", "args": args}
        try:
            CampusRequest.parse(message)
            reply = self._send(message)
            pair = DeviceRouting(site, routers).parse(reply)
            return pair, RouterEvidence(args["first"], args["second"], SourceEvidence.fingerprint(reply))
        except PreviewError:
            raise
        except (ValueError, TypeError, RecursionError):
            LOGGER.error("Cannot verify the selected gateway routing settings.")
        raise PreviewError("Check both gateway router IDs, LAN peers, static routes, policies, and address ranges.")

    def _service_report(self, scope: CampusScope, routing: str) -> LabServices:
        """Compare only dependencies of the translated gateway, never the raw source subnet."""
        site = scope.destination
        matches = ServiceMatches.proposed(routing)
        args = {"msp_id": scope.msp, "org_id": site.org_id, "site_id": site.site_id, "matches": matches}
        message: dict[str, object] = {"op": "campus", "name": "service_check", "args": args}
        try:
            CampusRequest.parse(message)
            return LabServices.parse(self._send(message), site, matches)
        except PreviewError:
            raise
        except (ValueError, TypeError, RecursionError):
            LOGGER.error("Cannot verify the lab application service comparison.")
        raise PreviewError("Check lab service access and the complete service list. Repeat the comparison.")

    def profile_review(self, plan: ProfilePlan, name: str) -> ProfileDisplay:
        """Cancel a changed routing proposal before the operator can confirm it."""
        request = plan.request(name)
        args = asdict(request)
        args["members"] = list(request.members)  # The parent validates the wire schema before JSON serialization.
        operation = "site_profiles_review" if plan.comparison.templates else "profile_review"
        reply = self._send({"op": "campus_switch", "name": operation, "args": args})
        if reply.get("reason") == "switch_reserved":
            if plan.comparison.templates:
                raise PreviewError("A previous submission reserves a campus name. Check each saved result.")
            raise PreviewError("A previous submission reserves a profile name. Check each saved result.")
        reference = None
        try:
            reference = Decision.parse("cancel", {"reference": reply.get("reference")}).reference
            if reference[:-64] != request.reference_prefix:
                raise ValueError("The profile type or count changed.")
            return ProfileDisplay(reference, plan.verify(request, reply))
        except (ValueError, TypeError, RecursionError):
            LOGGER.error("Cannot verify the selected device profiles.")
            if reference is not None:
                self.decide(reference, "")
        if plan.comparison.templates:
            raise PreviewError(
                "Check MSP access, source settings, lab protections, and site, template, and profile names."
            )
        raise PreviewError("Check MSP access, source devices, lab protections, and names across all profile types.")

    def selected_review(self, plan: SelectedPlan, name: str, *, new_site: bool = False) -> SwitchDisplay:
        """Cancel any worker reference that would change the displayed allocation or template."""
        if new_site and not plan.site_eligible:
            raise PreviewError("A new site requires both eligible templates. Repeat the device comparison.")
        result = self.inspect(plan.request(name), paired=len(plan.templates) == 2, new_site=new_site)
        if isinstance(result, str):
            raise PreviewError("The selected templates require a new review.")
        if not plan.matches(result.review, result.gateway):
            LOGGER.error("The template review differs from the selected fabric preview.")
            self.decide(result.reference, "")
            raise PreviewError("The template or address map changed. Repeat the device comparison.")
        return replace(result, gateway_blocked=plan.blocked_gateway is not None)

    def _selected_templates(
        self, scope: CampusScope, components: tuple[str, ...], planning: bool
    ) -> tuple[tuple[AssignedTemplate, ...], tuple[str, ...]]:
        """Read selected settings only for a translation, never for a comparison of identifiers."""
        families = tuple(kind for kind in ("switch", "gateway") if f"{kind}_templates" in components)
        if not families:
            return (), ()
        source = self._templates(scope.msp, scope.source, "Source")
        lab = self._templates(scope.msp, scope.destination, "Lab")
        lines = (
            *source.lines("Source"),
            *lab.lines("Lab"),
            "These IDs do not establish inheritance order or complete settings.",
        )
        if not planning:
            return (), lines
        templates = tuple(self._assigned(scope, source, family) for family in families)
        return templates, lines

    def _assigned(self, scope: CampusScope, evidence: TemplateReport, family: str) -> AssignedTemplate:
        """Do not include a template that differs from the original source comparison."""
        site = scope.source
        args = {"msp_id": scope.msp, "org_id": site.org_id, "site_id": site.site_id}
        message: dict[str, object] = {"op": "campus", "name": f"{family}_plan", "args": args}
        CampusRequest.parse(message)
        reply = self._send(message)
        if guidance := TemplateRefusal.guidance(TemplateRefusal.code(reply), family, selected=True):
            raise PreviewError(guidance)
        try:
            return evidence.assigned(reply, site, family)
        except (ValueError, TypeError, RecursionError):
            LOGGER.error("Cannot verify the selected %s template.", family)
        raise PreviewError(
            f"Cannot translate the assigned {family} template. Check access, inheritance, and supported fields."
        )

    @staticmethod
    def _unavailable(
        selection: SelectedDevices, labels: dict[str, str], templates: tuple[AssignedTemplate, ...]
    ) -> tuple[str, ...]:
        """Do not treat a requested component label as a verified inventory."""
        supported = {"fabric_topology", "switch_templates", "gateway_templates", "networks"}
        if selection.interface_switches:
            supported.add("device_configuration")
        if selection.device_routing:
            supported.update(("routing", "routing_policies"))
        if any(item.services for item in templates):
            supported.add("application_policies")
        missing = [key for key in selection.choices.components if key not in supported]
        lines = tuple(f"Settings unavailable in this comparison: {labels[key]}" for key in missing)
        if {"routing", "routing_policies"}.intersection(missing):
            return (
                *lines,
                "Select exactly two gateways, Fabric topology, Networks, and a lab pool for device routing.",
            )
        return lines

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

    def _fabric(self, survey: DeviceSurvey, side: str, planning: bool, switches: tuple[str, ...] = ()) -> FabricReport:
        """Do not display partial or stale fabric observations."""
        site = survey.scope.source if side == "Source" else survey.scope.destination
        devices = survey.source if side == "Source" else survey.lab
        scope = {"msp_id": survey.scope.msp, "org_id": site.org_id, "site_id": site.site_id}
        message: dict[str, object] = {"op": "campus", "name": "fabric_plan" if planning else "fabric", "args": scope}
        if switches:
            message.update(name="fabric_interfaces", args={**scope, "switches": list(switches)})
        LOGGER.info("Checking the %s site EVPN membership.", side)
        try:
            CampusRequest.parse(message)
            reply = self._send(message)
            report = FabricReport.parse(reply, site.site_id, devices, planning, switches)
        except PreviewError:
            raise
        except (ValueError, TypeError, RecursionError):
            LOGGER.error("Cannot verify the %s site EVPN evidence.", side)
            if switches:
                raise PreviewError("Check source access, EVPN roles, and static switch interface settings.") from None
            raise PreviewError(
                f"{side} EVPN roles are unavailable. Check access, topology options, and paging."
            ) from None
        LOGGER.debug("Checked %d %s site topologies.", report.count, side)
        return report

    def _lab_prefixes(self, scope: CampusScope, name: str) -> frozenset[str]:
        """Require lab protections even when the corresponding component is not selected."""
        site = scope.destination
        args = {"msp_id": scope.msp, "org_id": site.org_id, "site_id": site.site_id}
        message: dict[str, object] = {"op": "campus", "name": name, "args": args}
        CampusRequest.parse(message)
        LOGGER.info("Checking lab address exclusions for %s.", name)
        reply = self._send(message)
        try:
            result = SitePrefixes.parse(reply, site)
        except (ValueError, TypeError, RecursionError):
            LOGGER.error("Cannot verify the lab address exclusions for %s.", name)
            if name == "fabric_prefixes":
                raise PreviewError("Check lab EVPN pools, member addresses, and MSP access in both scopes.") from None
            if name == "management_prefixes":
                raise PreviewError(
                    "Check lab interface addresses, masks, routes, VRFs, owners, and MSP access. "
                    "Check the site and device DNS and NTP lists for IP addresses instead of names. "
                    "Check gateway DHCP relay modes and server addresses."
                ) from None
            raise PreviewError("Check switch and gateway assignments, network settings, and MSP access.") from None
        LOGGER.debug("Checked %d distinct ranges for %s.", len(result.prefixes), name)
        return result.prefixes

    def _templates(self, msp: str, site: SiteScope, side: str) -> TemplateReport:
        """Do not release either site's references if the other read fails."""
        scope = {"msp_id": msp, "org_id": site.org_id, "site_id": site.site_id}
        message: dict[str, object] = {"op": "campus", "name": "templates", "args": scope}
        CampusRequest.parse(message)
        reply = self._send(message)
        try:
            return TemplateReport.parse(reply)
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
    def _operation(scope: SwitchScope, paired: bool, new_site: bool) -> str:
        """A paired request must supply a complete switch allocation, not a result scope."""
        if isinstance(scope, PolicyPairRequest):
            if not paired or new_site:
                raise PreviewError("Review both unattached templates without a site.")
            return "policy_pair_review"
        if paired:
            if not isinstance(scope, SwitchRequest) or scope.family != "switch":
                raise PreviewError("Use the switch request for a paired review.")
            return "site_review" if new_site else "pair_review"
        if isinstance(scope, PolicyRequest):
            return "policy_review"
        return "review" if isinstance(scope, SwitchRequest) else "result"

    @staticmethod
    def _arguments(scope: SwitchScope) -> dict[str, object]:
        """The parent checks both device arrays before the pipe serializes the request."""
        args = asdict(scope)
        if isinstance(scope, (PolicyRequest, PolicyPairRequest)):
            args["gateways"] = list(scope.gateways)
        if isinstance(scope, PolicyPairRequest):
            args["members"] = list(scope.members)
        return args

    def inspect(self, scope: SwitchScope, *, paired: bool = False, new_site: bool = False) -> SwitchDisplay | str:
        """Only a complete allocation can request a new review. A result never authorizes a submission."""
        paired = paired or new_site
        operation = self._operation(scope, paired, new_site)
        reply = self._send({"op": "campus_switch", "name": operation, "args": self._arguments(scope)})
        if scope.family == "build":
            return SwitchOutcome.build("result", reply).text
        if not isinstance(scope, SwitchRequest):
            return SavedTemplate.describe(scope, reply)
        reason = TemplateRefusal.code(reply)
        if guidance := TemplateRefusal.guidance(reason, "pair" if paired else scope.family):
            raise PreviewError(guidance)
        if reason == "switch_reserved":
            raise PreviewError("A previous submission reserves this name. Check the saved result and the lab.")
        if reason == "switch_unavailable":
            if new_site:
                raise PreviewError("Check the new site name, both template names, the lab directory, and MSP access.")
            self._unverified_review(scope, paired)
        return SwitchDisplay.parse(scope, reply, paired=paired, new_site=new_site)

    @staticmethod
    def _unverified_review(scope: SwitchRequest, paired: bool) -> None:
        """Keep access and incomplete evidence failures separate from verified conflicts."""
        if scope.allocation.evidence is not None:
            raise PreviewError("Cannot verify the selected source or lab settings. Repeat the device comparison.")
        if paired:
            raise PreviewError(
                "Check both source assignments, the standalone gateway, and both lab names. "
                "Check the combined source ranges for overlaps and the lab pool for space."
            )
        if scope.family == "gateway":
            raise PreviewError(
                "Cannot verify the gateway review. Check the MSP grant, standalone template assignment, and lab name. "
                "Check the pool, subnets, and routing references. For service references, use devices and 1,4,5,7."
            )
        raise PreviewError("Cannot verify the switch review. Start a new review.")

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
        if command.reference.startswith("build-"):
            return SwitchOutcome.build(str(message["name"]), reply)
        if command.reference.startswith(("profiles-", "switches-", "combined-", "campus-")):
            return self._profile_outcome(command, reply)
        if command.answer is not None and command.reference.startswith("site-"):
            return SwitchOutcome.site(reply)
        if command.answer is not None and command.reference.startswith("pair-"):
            return SwitchOutcome.paired(reply)
        return SwitchOutcome.describe(str(message["name"]), reply)

    @staticmethod
    def _profile_outcome(command: Decision, reply: dict[str, object]) -> SwitchOutcome:
        """Use only the validated approval reference to select the required result shape."""
        campus = command.reference.startswith("campus-")
        if command.answer is None:
            SwitchOutcome.validate("cancel", reply)
            subject = "profile, template, or site" if campus else "device profile"
            return SwitchOutcome(f"Canceled the review. No {subject} was submitted.", True)
        if command.reference.startswith("profiles-"):
            return SwitchOutcome.profiles(reply)
        count = int(command.reference.split("-")[1])
        return SwitchOutcome.campus(reply, count) if campus else SwitchOutcome.numbered_profiles(reply, count)
