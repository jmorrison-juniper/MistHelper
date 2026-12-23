"""Check a private template review before the terminal or portal presents a decision."""

import json
import logging
from dataclasses import asdict, dataclass, fields, replace

from src.foundation.support.utils.input_utils import InputUtils
from src.interfaces.campus_clone.discovery.inventory_pages.resources.selection import CampusScope
from src.interfaces.campus_clone.discovery.site.template_references import DirectAssignments
from src.interfaces.campus_clone.domain.device_selection import Device
from src.interfaces.campus_clone.domain.plan.source import SourceEvidence
from src.interfaces.campus_clone.planning.addressing.placement.preview import (
    FabricPool,
    LabInputs,
    LabPreview,
    PreviewError,
)
from src.interfaces.campus_clone.planning.composition import AssignedTemplate, GatewayPairComposition
from src.interfaces.campus_clone.planning.composition.services import ServiceDependencies, ServiceMatches
from src.interfaces.campus_clone.planning.composition.templates import TemplateFields, TemplatePlanner, TemplateSubnets
from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames
from src.mist.access.auth.operator.worker.campus.schema import CampusRequest, CampusRows
from src.mist.access.auth.operator.worker.campus.staging.commands import Decision, SwitchCommand
from src.mist.access.auth.operator.worker.campus.staging.inventory.generation.report import BuildReport
from src.mist.access.auth.operator.worker.campus.staging.inventory.profile_schema import ProfileDevices, ProfileReview
from src.mist.access.auth.operator.worker.campus.staging.schema import (
    Allocation,
    PairedReview,
    PolicyPairRequest,
    PolicyRequest,
    PolicyReview,
    ProfileRequest,
    SiteProfileRequest,
    SiteReview,
    SwitchRequest,
    SwitchReview,
    TemplateOrigin,
)

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class SelectedPlan:
    """Compare the new administrator review with the selected read-only projection."""

    scope: CampusScope
    pool: FabricPool
    preview: LabPreview
    templates: tuple[AssignedTemplate, ...]
    evidence: SourceEvidence
    blocked_gateway: AssignedTemplate | None = None  # The original gateway stays in the signed comparison.
    profiles: ProfilePlan | None = None

    def independent_switch(self) -> SelectedPlan | None:
        """Limit a new review to one independent switch, never an existing approval."""
        if len(self.templates) != 2:
            return None
        switch, gateway = self.templates
        if switch.collection != "network_templates" or switch.services:
            return None
        if gateway.collection != "gateway_templates" or not gateway.services:
            return None
        return replace(self, templates=(switch,), blocked_gateway=gateway, profiles=None)

    def supported(self, devices: tuple[Device, ...]) -> bool:
        """Never substitute another family or silently omit a selected template."""
        kinds = {device.device_type for device in devices}
        for template in self.templates:
            if template.collection == "network_templates":
                if "switch" not in kinds:
                    return False
            elif "gateway" not in kinds or template.record().get("type") != "standalone":
                return False
        return True

    @property
    def site_eligible(self) -> bool:
        """Never promote a partial comparison or an unresolved gateway into a site review."""
        families = tuple(template.collection for template in self.templates)
        return (
            families == ("network_templates", "gateway_templates")
            and self.blocked_gateway is None
            and not any(template.services for template in self.templates)
        )

    @property
    def label(self) -> str:
        """Identify only the families in the translated document."""
        if len(self.templates) == 2:
            return "switch and gateway templates"
        return "switch template" if self.templates[0].collection == "network_templates" else "gateway template"

    def request(self, name: str) -> SwitchRequest:
        """Include the infrastructure ranges so the worker cannot reuse a proposed fabric address."""
        scope = self.scope
        sources = ",".join(source for source, _ in self.preview.prefixes)
        inputs = Allocation(sources, self.pool.pool, self.pool.protected, self.evidence)
        family = "switch" if self.templates[0].collection == "network_templates" else "gateway"
        return SwitchRequest(scope.msp, scope.source, scope.destination, name, inputs, family=family)

    def matches(self, first: SwitchReview, second: SwitchReview | None) -> bool:
        """Only the new lab name may differ from each translated source record."""
        reviews = (first, second) if second else (first,)
        if len(reviews) != len(self.templates):
            return False
        settings = json.loads(self.preview.routing)["templates"]
        for template, review in zip(self.templates, reviews, strict=True):
            if review.request.collection != template.collection or review.prefixes != self.preview.prefixes:
                return False
            row = settings[template.collection][0]
            if not ReviewFields.same_origin(template, review, row["name"]):
                return False
            expected = {**row, "name": review.request.name}
            if review.body != json.dumps(expected, sort_keys=True, allow_nan=False):
                return False
        return True


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class PolicyPlan(SelectedPlan):
    """Keep policy decisions separate from site and profile approvals."""

    devices: tuple[Device, ...]

    @classmethod
    def select(cls, plan: SelectedPlan, devices: tuple[Device, ...]) -> PolicyPlan:
        """Require a selected source device for each family in the decision."""
        families = tuple(template.collection for template in plan.templates)
        if families not in (("gateway_templates",), ("network_templates", "gateway_templates")):
            raise PreviewError("Select the assigned gateway template with or without the switch template.")
        if not plan.supported(devices):
            raise PreviewError("Select a source device for each template.")
        return cls(plan.scope, plan.pool, plan.preview, plan.templates, plan.evidence, devices=devices)

    def request(self, name: str) -> PolicyRequest | PolicyPairRequest:
        """Bind the translated service order to the same address map as the template."""
        base = SelectedPlan.request(self, name)
        services = json.loads(self.preview.routing)["templates"]["services"]
        digest = ServiceMatches.fingerprint({"services": services})
        gateways = tuple(device.identifier for device in self.devices if device.device_type == "gateway")
        common = (base.msp, base.source, base.destination, name, base.allocation, digest, gateways)
        if base.family == "switch":
            members = tuple(device.identifier for device in self.devices if device.device_type == "switch")
            return PolicyPairRequest(*common, members, family=base.family)
        return PolicyRequest(*common, family=base.family)


class ReviewFields:
    """Validate the returned labels, exclusions, and translated template settings."""

    @staticmethod
    def same_origin(template: AssignedTemplate, review: SwitchReview, name: str) -> bool:
        """Do not substitute an inline rule for a link with identical settings."""
        linked = review.linked if isinstance(review, PolicyReview) else ()
        return (
            review.source_template.identity == (template.identifier, name)
            and review.source_template.derived_only is template.derived_only
            and template.linked == linked
        )

    @staticmethod
    def pair(value: object) -> tuple[str, str]:
        """Reject control characters and empty labels before either interface can display them."""
        if not isinstance(value, list) or len(value) != 2 or not all(map(NetworkReferenceNames.label, value)):
            raise ValueError("Invalid review labels.")
        return value[0], value[1]

    @staticmethod
    def automatic_sources(pairs: object) -> str:
        """Use only source ranges for the independent allocation, never the proposed destinations."""
        if not isinstance(pairs, list) or not 1 <= len(pairs) <= 32:
            raise ValueError("Missing automatic source prefixes.")
        return ",".join(ReviewFields.pair(pair)[0] for pair in pairs)

    @staticmethod
    def allocation(request: SwitchRequest, value: object, pairs: object) -> LabPreview:
        """Repeat the allocation with the lab exclusions in addition to the original protections."""
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise ValueError("Invalid lab exclusions.")
        inputs = request.allocation
        pools = LabInputs.pool_inputs(inputs.pool, inputs.protected)
        if len(value) > 128 or tuple(value) != pools.additional(set(value)):
            raise ValueError("Inconsistent lab exclusions.")
        sources = ReviewFields.automatic_sources(pairs) if inputs.sources == "auto" else inputs.sources
        return LabPreview.build(sources, inputs.pool, ",".join((inputs.protected, *value)), "")

    @staticmethod
    def record(request: SwitchRequest, text: str) -> dict[str, object]:
        """Bind the canonical destination settings to the original family and lab name."""
        record = json.loads(text)
        if not isinstance(record, dict) or record.get("name") != request.name:
            raise ValueError("Unexpected destination template.")
        if json.dumps(record, sort_keys=True, allow_nan=False) != text:
            raise ValueError("The template body is not canonical.")
        if request.family == "gateway" and record.get("type") != "standalone":
            raise ValueError("Expected a standalone gateway template.")
        return record

    @staticmethod
    def body(review: SwitchReview) -> tuple[str, ...]:
        """Require each translated address to map back to a reviewed source block."""
        request, text = review.request, review.body
        record = ReviewFields.record(request, text)
        templates = {request.collection: [record]}
        if isinstance(review, PolicyReview):
            templates["services"] = [json.loads(text) for text in review.services]
        document = json.dumps({"templates": templates}, allow_nan=False)
        reverse = GatewayPairComposition(tuple((lab, source) for source, lab in review.prefixes))
        original = reverse.preview(document)
        if request.allocation.sources == "auto":
            template = json.loads(original)["templates"][request.collection][0]
            return TemplateFields.prefixes(template, switch=request.family == "switch")
        return ()

    @classmethod
    def verify_bodies(cls, first: SwitchReview, second: SwitchReview | None) -> None:
        """Reconstruct every automatic source claim from the translated bodies, not the supplied map."""
        if second is not None:
            PairedReview(first, second)
            TemplatePlanner.check_scope(
                {
                    first.request.collection: [cls.record(first.request, first.body)],
                    second.request.collection: [cls.record(second.request, second.body)],
                }
            )
        sources = TemplateSubnets.combine(cls.body(first), cls.body(second) if second else ())
        if first.request.allocation.sources == "auto" and sources != tuple(prefix for prefix, _ in first.prefixes):
            raise ValueError("The automatic source list differs from the reviewed templates.")


@dataclass(frozen=True, slots=True, repr=False)
class SwitchDisplay:
    """Keep the private reference separate from the operator text."""

    reference: str
    review: SwitchReview
    gateway: SwitchReview | None = None
    gateway_blocked: bool = False

    BLOCKED_GATEWAY = "Gateway template blocked. The switch review excludes the gateway, services, and policies."

    @classmethod
    def parse(
        cls, request: SwitchRequest, reply: object, *, paired: bool = False, new_site: bool = False
    ) -> SwitchDisplay:
        """Accept a complete, bounded reply for this exact request or return no private detail."""
        LOGGER.info("Checking the private %s review.", request.family)
        try:
            keys = {"ok", "reference", "review", "warning"}
            envelope = SwitchCommand.fields(reply, keys | {"gateway"} if paired else keys)
            CampusRows.bounded(envelope)
            warning = cls._warning(paired, new_site)
            if envelope["ok"] is not True or envelope["warning"] != warning:
                raise ValueError("The template review is incomplete.")
            reference = cls._reference(request, envelope["reference"], paired, new_site)
            review = cls.verify_template(request, envelope["review"])
            gateway = cls.verify_template(request.gateway_request(), envelope["gateway"]) if paired else None
            ReviewFields.verify_bodies(review, gateway)
        except (ValueError, TypeError, RecursionError):
            LOGGER.error("Rejected an inconsistent %s review.", request.family)
        else:
            LOGGER.debug("Checked %d prefix pairs for the template review.", len(review.prefixes))
            return cls(reference, review, gateway)
        raise PreviewError(f"Cannot verify the {request.family} review. Start a new review.")

    @staticmethod
    def _reference(request: SwitchRequest, value: object, paired: bool, new_site: bool) -> str:
        """Reject a change to the number of actions even if the response uses a valid reference."""
        if isinstance(request, PolicyPairRequest) and (not paired or new_site):
            raise ValueError("The policy pair requires exactly two unattached templates.")
        reference = Decision.parse("cancel", {"reference": value}).reference
        prefix = "site-" if new_site else "pair-" if paired else ""
        if reference[:-64] != prefix:
            raise ValueError("The review size changed.")
        return reference

    @staticmethod
    def _warning(paired: bool, new_site: bool) -> str:
        """Require the operator to request the site explicitly, independent of the worker reply."""
        if new_site:
            if not paired:
                raise ValueError("A new site requires both templates.")
            return SiteReview.warning
        return PairedReview.warning if paired else SwitchReview.warning

    @property
    def new_site(self) -> bool:
        """Keep the approved scope visible through the final decision."""
        return self.reference.startswith(("site-", "campus-"))

    @staticmethod
    def verify_template(request: SwitchRequest, raw: object) -> SwitchReview:
        """Do not trust supplied address pairs, source identifiers, or translated addresses."""
        schema = PolicyReview if isinstance(request, PolicyRequest) else SwitchReview
        data = SwitchCommand.fields(raw, {field.name for field in fields(schema)})
        if json.dumps(data["request"], sort_keys=True, allow_nan=False) != json.dumps(asdict(request), sort_keys=True):
            raise ValueError("The template scope changed.")
        origin = SwitchCommand.fields(data["source_template"], {"identity", "usage", "derived_only"})
        template = ReviewFields.pair(origin["identity"])
        CampusRequest.identifier(template[0])
        usage = DirectAssignments.counts(origin["usage"], derived_only=origin["derived_only"])
        exclusions = data["exclusions"]
        preview = ReviewFields.allocation(request, exclusions, data["prefixes"])
        if not isinstance(exclusions, list) or data["prefixes"] != [list(pair) for pair in preview.prefixes]:
            raise ValueError("The lab allocation changed.")
        body = data["body"]
        if not isinstance(body, str):
            raise ValueError("Missing template settings.")
        common = (
            request,
            ReviewFields.pair(data["source"]),
            ReviewFields.pair(data["destination"]),
            TemplateOrigin(template, usage, origin["derived_only"]),
            preview.prefixes,
            body,
            tuple(exclusions),
        )
        if isinstance(request, PolicyRequest):
            linked = ServiceDependencies.linked(ReviewFields.record(request, body), data["linked"])
            return PolicyReview(*common, SwitchDisplay._services(request, body, data["services"]), linked)
        return SwitchReview(*common)

    @staticmethod
    def _services(request: PolicyRequest, body: str, raw: object) -> tuple[str, ...]:
        """Verify the exact translated dependencies before either client displays the review."""
        if not isinstance(raw, list) or not 1 <= len(raw) <= 256 or not all(isinstance(text, str) for text in raw):
            raise ValueError("Missing translated service settings.")
        records = [json.loads(text) for text in raw]
        if ServiceMatches.fingerprint({"services": records}) != request.service_digest:
            raise ValueError("The translated service proposal changed.")
        checked = ServiceDependencies.checked(ReviewFields.record(request, body), records)
        if checked != tuple(raw):
            raise ValueError("The service settings are not canonical.")
        return checked

    def _scope_lines(self) -> tuple[str, ...]:
        """Show both owners and each proposed body before the single decision."""
        review = self.review
        request = review.request
        source, target = request.source, request.destination
        assigned = "assigned switch and gateway templates" if self.gateway else f"assigned {request.family} template"
        origin = assigned if request.allocation.sources == "auto" else "manual"
        if request.allocation.evidence is not None:
            origin = "selected fabric comparison"
        return (
            f"MSP: {request.msp}",
            f"Source: {review.source[0]} ({source.org_id}) / {review.source[1]} ({source.site_id})",
            f"{'Protected site' if self.new_site else 'Destination'}: "
            f"{review.destination[0]} ({target.org_id}) / {review.destination[1]} ({target.site_id})",
            *review.source_template.lines(request.family),
            "The site list does not show inherited use at other sites.",
            "The lab check covers reported direct assignments only. Missing fields leave other site use unknown.",
            f"Create one {'new' if self.new_site else 'unattached'} {request.family} template: {request.name}",
            "The source is read-only. No existing site, device, or template will change.",
            f"Source prefixes: {origin}.",
            *self._source_checks(request.allocation.evidence),
            f"Lab pool: {request.allocation.pool}",
            f"Operator protections: {request.allocation.protected}",
            "The lab check covers organization networks, switch and gateway template subnets, and EVPN pools.",
            "It also protects reported EVPN router IDs and downlink addresses in both lab scopes.",
            "The worker checks EVPN pools for the lab organization and selected site.",
            "The check excludes EVPN defaults, management and network interface subnets, and static route next hops.",
            "The worker also protects specific static and switch aggregate route destinations.",
            "Protect dynamic and unreported management, transit, and other fabric routes separately.",
            f"Additional lab exclusions: {', '.join(review.exclusions) or 'none observed'}",
            *(f"Prefix: {original} -> {lab}" for original, lab in review.prefixes),
            self._settings_label(review, "Exact settings:"),
            review.body,
        )

    @staticmethod
    def _source_checks(evidence: SourceEvidence | None) -> tuple[str, ...]:
        """Distinguish a selected review from direct template staging."""
        if evidence is None:
            return ()
        checks = "EVPN, and both gateway routing reports" if evidence.router_plan else "and EVPN"
        interfaces = (
            ("The worker also checks the selected switch interfaces. No device will change.",)
            if evidence.switches
            else ()
        )
        return (
            f"Before each creation, the worker checks source devices, networks, {checks} again.",
            *interfaces,
            "If a source check fails, repeat the comparison. Any verified template remains in the lab.",
        )

    def lines(self) -> tuple[str, ...]:
        """Show the shared address map once before the final warning."""
        return (*self.settings(), self._warning(self.gateway is not None, self.new_site))

    def settings(self) -> tuple[str, ...]:
        """Share the site settings with a larger decision without duplicating its warning."""
        lines = self._scope_lines()
        if isinstance(self.review, PolicyReview):
            return (*lines, *self._policy_lines(self.review))
        if self.gateway_blocked:
            lines = (self.BLOCKED_GATEWAY, *lines)
        if self.gateway is None:
            return lines
        if self.new_site:
            return (
                f"New site: {self.review.request.name} in {self.review.destination[0]} "
                f"({self.review.request.destination.org_id})",
                "The selected existing site supplies protection only. It is not the new site.",
                *lines,
                *self.gateway.source_template.lines("gateway"),
                f"Create one new gateway template: {self.gateway.request.name}",
                "Exact gateway settings:",
                self.gateway.body,
                "Set networktemplate_id and gatewaytemplate_id only to the IDs of these two new templates.",
            )
        return (
            *lines,
            *self.gateway.source_template.lines("gateway"),
            f"Create one unattached gateway template: {self.gateway.request.name}",
            "Use the same prefix map. Check the switch first. Skip the gateway after a failed check or unknown result.",
            self._settings_label(self.gateway, "Exact gateway settings:"),
            self.gateway.body,
            *self._policy_lines(self.gateway),
        )

    @staticmethod
    def _settings_label(review: SwitchReview, default: str) -> str:
        """Do not describe the expanded rule as the literal contents of a lab link."""
        if isinstance(review, PolicyReview) and review.linked:
            return "Gateway settings with expanded organization policies:"
        return default

    @staticmethod
    def _policy_lines(review: SwitchReview) -> tuple[str, ...]:
        """Keep external service definitions separate from the exact gateway body."""
        if not isinstance(review, PolicyReview):
            return ()
        references = (
            (
                "Verified lab policy links in rule order: " + json.dumps(review.linked),
                "The worker submits a lab ID for each linked rule. No service or policy will change or activate.",
            )
            if review.linked
            else ("Verified service references only. No service will change. The inline policies remain inactive.",)
        )
        return (
            *references,
            "The checks do not verify service groups or user tenants. Do not attach this template without review.",
            "Translated source service definitions:",
            *review.services,
        )

    def progress(self, operation: str) -> str:
        """Describe the pending decision without claiming that Mist accepted a request."""
        if operation == "cancel":
            return "Canceling the review without a creation request."
        if operation != "apply":
            raise ValueError("Expected a template decision.")
        action = f"Waiting for the {self.review.request.family} template result."
        if self.gateway is not None:
            action = "The switch runs first. A failed check or unknown switch result stops the gateway."
        if self.new_site:
            action += " The site requires two verified creations. Check all three results."
        return (
            f"Checking the source and lab before each submission. {action} "
            "If interrupted, check the saved results. Do not submit again."
        )

    def terminal(self, *, dry_run: bool = False) -> dict[str, object]:
        """Send a cancellation instead of forwarding an incorrect or interrupted answer."""
        for line in self.lines():
            print(line.encode("ascii", "backslashreplace").decode("ascii"))
        if dry_run:
            print("Dry run. The worker will discard this review without a submission.")
            return self.decision(self.reference, "")
        target = "both templates" if self.gateway else "the template"
        if self.new_site:
            target = "both templates and the new site"
        answer = InputUtils.safe_input(f"Type CONFIRM to create {target}: ", context="campus", exact_terminal=True)
        return self.decision(self.reference, answer)

    @staticmethod
    def decision(reference: str, answer: str) -> dict[str, object]:
        """Both interfaces cancel on any answer other than the exact confirmation word."""
        if answer != "CONFIRM":
            return {"op": "campus_switch", "name": "cancel", "args": {"reference": reference}}
        return {"op": "campus_switch", "name": "apply", "args": {"reference": reference, "answer": answer}}


@dataclass(frozen=True, slots=True, repr=False)
class BuildDisplay:
    """Present generation as a separate operation, never as a switch activation."""

    reference: str
    report: tuple[str, ...]

    def lines(self) -> tuple[str, ...]:
        """Provide the exact same verified rows to the browser and terminal."""
        return self.report

    @classmethod
    def parse(cls, report: BuildReport, reply: object) -> BuildDisplay:
        """Bind both interfaces to one build approval and the verified device map."""
        try:
            envelope = CampusRows.bounded(SwitchCommand.fields(reply, {"ok", "reference", "build"}))
            reference = Decision.parse("cancel", {"reference": envelope["reference"]}).reference
            if envelope["ok"] is not True or not reference.startswith("build-"):
                raise ValueError("Invalid generation reference.")
            return cls(reference, report.lines(envelope["build"]))
        except (ValueError, TypeError, RecursionError):
            LOGGER.error("Cannot verify the EVPN generation review.")
            raise PreviewError(
                "Check MSP administrator access, lab reservations, switch pairs, and the address pools. "
                "Use one complete routed topology without tenant or in-band options and a lab site without EVPN."
            ) from None

    @staticmethod
    def progress(operation: str) -> str:
        """Describe the scope of the pending request in both interfaces."""
        if operation == "cancel":
            return "Canceling the EVPN build without a submission."
        return "Checking the switch pairs and lab again. Requesting one build, then checking the lab for changes."

    def terminal(self, *, dry_run: bool = False) -> dict[str, object]:
        """Do not read a confirmation during a dry run."""
        for line in self.lines():
            print(line.encode("ascii", "backslashreplace").decode("ascii"))
        if dry_run:
            print("Dry run. No EVPN generation request will be sent.")
            return SwitchDisplay.decision(self.reference, "")
        prompt = "Type CONFIRM to generate EVPN infrastructure without storage: "
        return SwitchDisplay.decision(
            self.reference, InputUtils.safe_input(prompt, context="campus", exact_terminal=True)
        )


@dataclass(frozen=True, slots=True, repr=False)
class ProfilePlan:
    """Bind the devices to the original comparison before the operator chooses a review."""

    comparison: SelectedPlan
    topology: str
    members: tuple[str, ...]
    devices: ProfileDevices
    site_eligible = False

    @property
    def label(self) -> str:
        """Identify the number and type of independent profiles before a name is entered."""
        if self.devices.switches is None:
            return "two unattached gateway profiles"
        return ProfileDevices.label(len(self.members), combined=self.devices.routers is not None)

    def request(self, name: str) -> ProfileRequest:
        """Send evidence and allocation inputs instead of destination settings."""
        plan = self.comparison
        sources = ",".join(source for source, _ in plan.preview.prefixes)
        inputs = Allocation(sources, plan.pool.pool, plan.pool.protected, plan.evidence)
        site = plan.scope
        request_type = SiteProfileRequest if plan.templates else ProfileRequest
        return request_type(
            site.msp, site.source, site.destination, name, inputs, self.topology, self.members, family="profile"
        )

    def verify(self, request: ProfileRequest, reply: dict[str, object]) -> ProfileReview:
        """Reproduce all canonical bodies before exposing any private worker response."""
        CampusRows.bounded(reply)
        envelope = SwitchCommand.fields(reply, {"ok", "reference", "profiles", "warning"})
        keys = {"request", "source", "destination", "prefixes", "bodies"}
        if self.comparison.templates:
            keys.update(("switch", "gateway"))
        value = SwitchCommand.fields(envelope["profiles"], keys)
        source = ReviewFields.pair(value["source"])
        lab = ReviewFields.pair(value["destination"])
        actions = ProfileReview.translate(request, self.devices, self.comparison.preview)
        pair = self._templates(request, value) if self.comparison.templates else None
        expected = ProfileReview(request, source, lab, self.comparison.preview.prefixes, actions, pair)
        if envelope["ok"] is not True or envelope["warning"] != expected.warning:
            raise ValueError("Missing profile warning.")
        if json.dumps(value, sort_keys=True, allow_nan=False) != json.dumps(expected.public(), sort_keys=True):
            raise ValueError("The device profile comparison changed.")
        return expected

    def _templates(self, request: ProfileRequest, value: dict[str, object]) -> PairedReview:
        """Compare both fresh template bodies with the same signed device comparison."""
        if not isinstance(request, SiteProfileRequest):
            raise ValueError("The review does not include a new site.")
        selected = self.comparison
        first = request.template_request()
        switch = SwitchDisplay.verify_template(first, value["switch"])
        gateway = SwitchDisplay.verify_template(replace(first, family="gateway"), value["gateway"])
        ReviewFields.verify_bodies(switch, gateway)
        if not selected.site_eligible or not selected.matches(switch, gateway):
            raise ValueError("The selected templates changed.")
        return PairedReview(switch, gateway)


@dataclass(frozen=True, slots=True, repr=False)
class ProfileDisplay:
    """Present all unattached profiles with the one decision that can create them."""

    reference: str
    review: ProfileReview

    def lines(self) -> tuple[str, ...]:
        """Pair each new name with its source device before the operator confirms."""
        review = self.review
        scope = review.request
        inputs = scope.allocation
        lines = []
        for device, action in zip(scope.identifiers, review.actions, strict=True):
            lines.append(f"Source {action.kind} {device} -> new unattached {action.kind} profile {action.request.name}")
            lines.append(json.dumps(json.loads(action.body), indent=2))
        if review.templates:
            pair = review.templates
            site = SwitchDisplay(self.reference, pair.switch, pair.gateway)
            return (*site.settings(), f"Source topology: {scope.topology}", *lines, review.warning)
        return (
            f"MSP: {scope.msp}",
            f"Source: {review.source[0]} ({scope.source.org_id}) / {review.source[1]} ({scope.source.site_id})",
            f"Lab: {review.destination[0]} ({scope.destination.org_id}) / "
            f"{review.destination[1]} ({scope.destination.site_id})",
            f"Source topology: {scope.topology}. Lab pool: {inputs.pool}. Operator protections: {inputs.protected}.",
            *(f"Prefix: {source} -> {target}" for source, target in review.prefixes),
            *lines,
            review.warning,
        )

    @property
    def subject(self) -> str:
        """Use the verified action count in both final prompts."""
        if self.review.request.kind == "gateway":
            return "both unattached gateway profiles"
        request = self.review.request
        label = ProfileDevices.label(len(request.members), combined=request.kind == "combined")
        return label + ", both templates, and the new site" if self.review.templates else label

    def progress(self, operation: str) -> str:
        """Distinguish cancellation from a pending profile decision."""
        if operation == "cancel":
            return "Canceling the review without a creation request."
        if self.review.templates:
            return (
                "Checking each profile, then both templates and the new site. An unknown result stops later requests."
            )
        return (
            "Checking both sites and all profile names before each submission. "
            "An unknown result stops later requests. Check each saved result before another review."
        )

    def terminal(self, *, dry_run: bool = False) -> dict[str, object]:
        """Discard a dry run without reading an answer."""
        for line in self.lines():
            print(line.encode("ascii", "backslashreplace").decode("ascii"))
        if dry_run:
            if self.review.templates:
                print("Dry run. The worker will discard the profiles, templates, and site without a submission.")
            else:
                print("Dry run. The worker will discard the profiles without a submission.")
            return SwitchDisplay.decision(self.reference, "")
        prompt = f"Type CONFIRM to create {self.subject}: "
        answer = InputUtils.safe_input(prompt, context="campus", exact_terminal=True)
        return SwitchDisplay.decision(self.reference, answer)
