"""Accept one protected form at each step of a private template review."""

from __future__ import annotations

import hmac
from dataclasses import dataclass

from flask import current_app, request

from src.interfaces.campus_clone.cli.requests.directory import Choices, DirectoryPage
from src.interfaces.campus_clone.cli.requests.review import ProfileDisplay, SwitchDisplay
from src.interfaces.campus_clone.cli.requests.switch import CampusService, SwitchFlow
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.portals.licensing_comparison.export.operator_access.operator_routes import OperatorPortalRuntime
from src.mist.access.auth.operator.worker.campus.staging.commands import Decision
from src.mist.access.auth.operator.worker.campus.staging.schema import Allocation, SwitchRequest, SwitchScope
from web_portal.routes.campus_clone.inventory import InventoryForm, InventoryPage


@dataclass(frozen=True, slots=True, repr=False)
class SwitchPage:
    """Keep only the choices or verified result needed by the current page."""

    msp: str = ""
    choices: Choices = ()
    directory: DirectoryPage | None = None
    review: SwitchDisplay | ProfileDisplay | None = None
    result: str = ""
    inventory: InventoryPage | None = None


class SwitchForm:
    """Reject mixed scopes and bind each decision to a review that passed display validation."""

    @staticmethod
    def current() -> SwitchFlow | None:
        """Never substitute a shared account or the aggregate directory for authenticated campus dispatch."""
        runtime = OperatorPortalRuntime.current()
        token = runtime.token()
        if token and runtime.bridge and isinstance(runtime.bridge.service, CampusService):
            if not callable(runtime.bridge.service.run_campus):
                return None
            return SwitchFlow(runtime.bridge.service, token)
        return None

    @staticmethod
    def proof(flow: SwitchFlow, reference: str) -> str:
        """Use a separate domain so the browser login proof cannot sign a replacement reference."""
        secret = current_app.secret_key
        if not secret:
            raise RuntimeError("Missing portal signing context.")
        key = secret.encode() if isinstance(secret, str) else secret
        data = b"campus-switch\0" + flow.token.encode() + b"\0" + reference.encode("ascii")
        return hmac.digest(key, data, "sha256").hex()

    @staticmethod
    def step() -> str:
        """Accept only the listed fields, including exactly one CSRF token and login proof."""
        form = request.form
        step = form["switch"]
        if step in ("devices", "compare", "selected_review", "selected_site_review", "profile_review"):
            InventoryForm.validate(step)
            return step
        orgs = {"msp", "source_org", "destination_org"}
        scope = orgs | {"source_site", "destination_site", "name"}
        address = {"sources", "pool", "protected"}
        decision = {"reference", "review_proof", "answer"}
        fields = {
            "msps": set(),
            "organizations": {"msp"},
            "sites": orgs,
            "review": scope | address,
            "result": scope,
            "gateway_review": scope | address,
            "pair_review": scope | address,
            "site_review": scope | address,
            "site_result": scope,
            "profile_result": scope,
            "gateway_result": scope,
            "cancel": decision,
            "apply": decision,
        }
        keys = set(form)
        if step in ("result", "gateway_result", "site_result", "profile_result") and all(
            form.get(key) == "" for key in address
        ):
            keys -= address  # A browser submits the empty allocation controls with a result lookup.
        if step not in fields or keys != fields[step] | {"csrf_token", "campus_binding", "switch"}:
            raise ValueError("Invalid switch form.")
        if request.files or any(len(form.getlist(key)) != 1 for key in form):
            raise ValueError("Repeated switch field.")
        return step

    @classmethod
    def submit(cls, flow: SwitchFlow, step: str) -> SwitchPage:
        """Never send a browser-supplied template body or operator identifier to the worker."""
        form = request.form
        if step in ("devices", "compare", "selected_review", "selected_site_review", "profile_review"):
            page = InventoryForm.submit(flow, step)
            return SwitchPage(inventory=page) if isinstance(page, InventoryPage) else SwitchPage(review=page)
        if step == "msps":
            return SwitchPage(choices=flow.choices())
        if step == "organizations":
            return SwitchPage(form["msp"], flow.choices(msp_id=form["msp"]))
        if step == "sites":
            sites = flow.sites(form["msp"], form["source_org"], form["destination_org"])
            return SwitchPage(form["msp"], directory=sites)
        if step in ("apply", "cancel"):
            return cls._decision(flow, step)
        return cls._resource(flow, step)

    @staticmethod
    def _resource(flow: SwitchFlow, step: str) -> SwitchPage:
        """Only the separate site button may request the additional association."""
        form = request.form
        source = SiteScope(form["source_org"], form["source_site"])
        lab = SiteScope(form["destination_org"], form["destination_site"])
        family = "gateway" if step in ("gateway_review", "gateway_result") else "switch"
        if step in ("site_result", "profile_result"):
            family = step.removesuffix("_result")
        scope = SwitchScope(form["msp"], source, lab, form["name"], family=family)
        if step in ("review", "gateway_review", "pair_review", "site_review"):
            inputs = Allocation(form["sources"], form["pool"], form["protected"])
            scope = SwitchRequest(scope.msp, source, lab, scope.name, inputs, family=family)
        result = flow.inspect(scope, paired=step == "pair_review", new_site=step == "site_review")
        return SwitchPage(result=result) if isinstance(result, str) else SwitchPage(review=result)

    @classmethod
    def _decision(cls, flow: SwitchFlow, step: str) -> SwitchPage:
        """Check the original switch proof. A device report cannot authorize a decision."""
        form = request.form
        reference = Decision.parse("cancel", {"reference": form["reference"]}).reference
        proof = form["review_proof"]
        if not proof.isascii() or not hmac.compare_digest(proof, cls.proof(flow, reference)):
            raise PermissionError("Invalid switch proof.")
        return SwitchPage(result=flow.decide(reference, form["answer"] if step == "apply" else ""))
