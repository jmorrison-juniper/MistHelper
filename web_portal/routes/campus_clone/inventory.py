"""Protect browser device choices without creating a pending write review."""

import hmac
import json
from dataclasses import asdict, dataclass

from flask import current_app, request

from src.interfaces.campus_clone.cli.requests.component_selection import ComponentSelectionCli
from src.interfaces.campus_clone.cli.requests.switch import SwitchFlow
from src.interfaces.campus_clone.discovery.inventory_pages.resources.selection import CampusScope, DeviceSurvey
from src.interfaces.campus_clone.domain.device_selection import DeviceRequest, DeviceSelectionError
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.addressing.placement.preview import FabricPool, PreviewError


@dataclass(frozen=True, slots=True, repr=False)
class InventoryPage:
    """Keep the proof separate from all switch creation commands."""

    survey: DeviceSurvey
    proof: str
    report: tuple[str, ...] = ()
    categories = ComponentSelectionCli.CATEGORIES


class InventoryForm:
    """Reject mixed actions and stale lists before resolving IDs and types."""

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
        else:
            fixed.add("inventory_proof")
            if "fabric_pool" in form or "fabric_protected" in form:
                fixed.update(("fabric_pool", "fabric_protected"))
        if request.files or set(form) - groups != fixed or any(len(form.getlist(key)) != 1 for key in fixed):
            raise ValueError("Invalid inventory form.")

    @staticmethod
    def _proof(flow: SwitchFlow, survey: DeviceSurvey) -> str:
        """Bind both lists and sites to the login, not to browser-supplied inventory data."""
        secret = current_app.secret_key
        if not secret:
            raise RuntimeError("Missing portal signing context.")
        key = secret.encode() if isinstance(secret, str) else secret
        evidence = json.dumps(asdict(survey), sort_keys=True).encode("ascii")
        data = b"campus-inventory\0" + flow.token.encode() + b"\0" + evidence
        return hmac.digest(key, data, "sha256").hex()

    @classmethod
    def submit(cls, flow: SwitchFlow, step: str) -> InventoryPage:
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
        choices = DeviceRequest(source.site_id, tuple(form.getlist("device")), tuple(form.getlist("device_type")))
        components = tuple(form.getlist("component"))
        pool = FabricPool.optional(components, form.get("fabric_pool", ""), form.get("fabric_protected", ""))
        try:
            report = flow.compare(survey, choices, components, pool)
        except DeviceSelectionError:
            raise PreviewError("Select listed source devices or types without duplicate choices.") from None
        return InventoryPage(survey, proof, report)
