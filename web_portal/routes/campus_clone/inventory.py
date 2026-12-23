"""Protect browser device choices without creating a pending write review."""

import hmac
import json
from dataclasses import asdict, dataclass

from flask import current_app, request

from src.interfaces.campus_clone.cli.requests.component_selection import ComponentSelectionCli
from src.interfaces.campus_clone.cli.requests.review import (
    BuildDisplay,
    ProfileDisplay,
    ProfilePlan,
    SelectedPlan,
    SwitchDisplay,
)
from src.interfaces.campus_clone.cli.requests.switch import SwitchFlow
from src.interfaces.campus_clone.discovery.inventory_pages.resources.selection import (
    CampusScope,
    DeviceChoices,
    DeviceSurvey,
)
from src.interfaces.campus_clone.domain.device_selection import DeviceRequest, DeviceSelectionError
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.addressing.placement.preview import FabricPool, PreviewError


@dataclass(frozen=True, slots=True, repr=False)
class ReviewOffer:
    """Keep the signed comparison distinct from a worker decision reference."""

    choices: DeviceChoices
    label: str
    proof: str
    site_eligible: bool
    profiles: bool
    campus_label: str = ""


@dataclass(frozen=True, slots=True, repr=False)
class InventoryPage:
    """Keep the proof separate from all switch creation commands."""

    survey: DeviceSurvey
    proof: str
    report: tuple[str, ...] = ()
    offer: ReviewOffer | None = None
    categories = ComponentSelectionCli.CATEGORIES


class InventoryForm:
    """Reject mixed actions and stale lists before resolving IDs and types."""

    REVIEWS = ("selected_review", "selected_site_review", "profile_review", "site_profiles_review")
    STEPS = ("devices", "compare", "map", "build_review", *REVIEWS)

    @staticmethod
    def validate(step: str) -> None:
        """Only checkbox groups can have multiple values. A device read takes no template settings."""
        form = request.form
        fixed = {"csrf_token", "campus_binding", "switch", "msp", "source_org", "source_site"}
        fixed.update(("destination_org", "destination_site"))
        groups = {"device", "device_type", "component"}
        if step == "devices":
            empty = {"name", "sources", "pool", "protected"}
            if all(form.get(key) == "" for key in empty):
                fixed.update(empty)
            groups.clear()
        elif step in InventoryForm.REVIEWS:
            fixed.update(("inventory_proof", "selection_proof", "name", "fabric_pool", "fabric_protected"))
        else:
            fixed.update(InventoryForm._comparison_fields(step))
            if step in ("map", "build_review"):
                groups.clear()
        if request.files or set(form) - groups != fixed or any(len(form.getlist(key)) != 1 for key in fixed):
            raise ValueError("Invalid inventory form.")

    @staticmethod
    def _comparison_fields(step: str) -> set[str]:
        """Allow the unused form controls only when they contain no input for another action."""
        form = request.form
        address = {"fabric_pool", "fabric_protected"}
        if step == "build_review":
            return {"inventory_proof", "pairs", "build_name", *address}
        empty = {"build_name"} if form.get("build_name") == "" else set()
        if step == "map":
            if any(form.get(key) for key in address):
                raise ValueError("Do not mix a device map with address inputs.")
            return {"inventory_proof", "pairs", *address, *empty}
        fields = {"inventory_proof", *empty}
        if form.get("pairs") == "":
            fields.add("pairs")
        if address.intersection(form):
            fields.update(address)
        return fields

    @staticmethod
    def _proof(flow: SwitchFlow, survey: DeviceSurvey, selection: dict[str, object] | None = None) -> str:
        """Bind both lists and sites to the login, not to browser-supplied inventory data."""
        secret = current_app.secret_key
        if not secret:
            raise RuntimeError("Missing portal signing context.")
        key = secret.encode() if isinstance(secret, str) else secret
        evidence = json.dumps([asdict(survey), selection], sort_keys=True).encode("ascii")
        domain = b"campus-selection\0" if selection is not None else b"campus-inventory\0"
        data = domain + flow.token.encode() + b"\0" + evidence
        return hmac.digest(key, data, "sha256").hex()

    @classmethod
    def submit(cls, flow: SwitchFlow, step: str) -> InventoryPage | SwitchDisplay | ProfileDisplay | BuildDisplay:
        """Repeat both reads on submission and compare the proof before resolving any type."""
        form = request.form
        source = SiteScope(form["source_org"], form["source_site"])
        lab = SiteScope(form["destination_org"], form["destination_site"])
        survey = flow.inventory(CampusScope(form["msp"], source, lab))
        proof = cls._proof(flow, survey)
        if step == "devices":
            return InventoryPage(survey, proof)
        supplied = form["inventory_proof"]
        if not supplied.isascii() or not hmac.compare_digest(supplied, proof):
            raise PreviewError("The sites or device inventories changed. Select both sites again.")
        if step == "map":
            return InventoryPage(survey, proof, flow.device_map(survey, form["pairs"]))
        if step == "build_review":
            pool = FabricPool(form["fabric_pool"], form["fabric_protected"])
            return flow.build_review(survey, form["pairs"], form["build_name"], pool)
        choices = cls._choices(source)
        try:
            report, plan = flow.compare(survey, choices)
        except DeviceSelectionError:
            raise PreviewError("Select listed source devices or types without duplicate choices.") from None
        page = InventoryPage(survey, proof, report)
        if plan is None and step == "compare":
            return page
        return cls._review(flow, page, choices, plan)

    @staticmethod
    def _choices(source: SiteScope) -> DeviceChoices:
        """Keep repeated checkbox values so the selector can reject duplicate choices."""
        form = request.form
        devices = DeviceRequest(source.site_id, tuple(form.getlist("device")), tuple(form.getlist("device_type")))
        components = tuple(form.getlist("component"))
        pool = FabricPool.optional(components, form.get("fabric_pool", ""), form.get("fabric_protected", ""))
        return DeviceChoices(devices, components, pool)

    @classmethod
    def _review(
        cls, flow: SwitchFlow, page: InventoryPage, choices: DeviceChoices, plan: SelectedPlan | ProfilePlan | None
    ) -> InventoryPage | SwitchDisplay | ProfileDisplay:
        """Rebuild the exact signed proposal before requesting a fresh, single-use review."""
        if plan is None:
            raise PreviewError("No selected settings are available for review. Repeat the comparison.")
        evidence: dict[str, object] = {"choices": asdict(choices), "report": page.report, "plan": asdict(plan)}
        evidence["site_eligible"] = plan.site_eligible
        profiles = isinstance(plan, ProfilePlan)
        evidence["profiles"] = profiles
        proof = cls._proof(flow, page.survey, evidence)
        if request.form["switch"] == "compare":
            label = plan.profiles.label if isinstance(plan, SelectedPlan) and plan.profiles else ""
            offer = ReviewOffer(choices, plan.label, proof, plan.site_eligible, profiles, label)
            return InventoryPage(page.survey, page.proof, page.report, offer)
        supplied = request.form["selection_proof"]
        if not supplied.isascii() or not hmac.compare_digest(supplied, proof):
            raise PreviewError("The selection or comparison changed. Repeat the device comparison.")
        if profiles != (request.form["switch"] == "profile_review"):
            raise PreviewError("The review type changed. Repeat the comparison.")
        return cls._decision(flow, plan)

    @staticmethod
    def _decision(flow: SwitchFlow, plan: SelectedPlan | ProfilePlan) -> SwitchDisplay | ProfileDisplay:
        """Offer the larger decision only for the complete signed comparison."""
        if isinstance(plan, ProfilePlan):
            return flow.profile_review(plan, request.form["name"])
        if request.form["switch"] == "site_profiles_review":
            if not plan.profiles or not plan.site_eligible:
                raise PreviewError("Select both templates, one to five switches, and two gateways for this review.")
            return flow.profile_review(plan.profiles, request.form["name"])
        new_site = request.form["switch"] == "selected_site_review"
        return flow.selected_review(plan, request.form["name"], new_site=new_site)
