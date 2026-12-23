"""Test the read-only projection of explicit site template references."""

import logging
import traceback
from typing import cast

import pytest

from src.interfaces.campus_clone.discovery.inventory_pages.resources.templates import (
    LabServices,
    SitePrefixes,
    TemplateReport,
)
from src.interfaces.campus_clone.discovery.site.template_references import (
    DirectAssignments,
    SiteTemplateReferenceError,
    SiteTemplateReferenceProjector,
)
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.composition import AssignedTemplate
from src.interfaces.campus_clone.planning.composition.services import ApplicationServices

SITE = "11111111-2222-4333-8444-555555555555"
ORG = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
GATEWAY = "11111111-2222-4333-8444-666666666666"
ROUTER = "11111111-2222-4333-8444-777777777777"


@pytest.mark.parametrize(
    "tenants",
    [
        None,
        [],
        {"users": {"addresses": ["10.0.0.1"]}},
        {"{{name}}": {"addresses": ["10.0.0.2"]}},
        {"10.0.0.1": {"addresses": ["10.0.0.3"]}},
        {"private": {"addresses": ["10.0.0.4"], "extra": False}},
        {"private": {"addresses": []}},
        {"private": {"addresses": ["{{address}}"]}},
        {"private": {"addresses": ["10.0.0.4", "10.0.0.4"]}},
        {"private": {"addresses": ["10.0.0.4/25"]}},
        {"private": {"addresses": ["10.0.0.0/23"]}},
        {"private": {"addresses": ["10.0.1.4"]}},
        {"private": {"addresses": ["2001:db8::7"]}},
        {"private": {"addresses": [False]}},
        {"private": {"addresses": [["10.0.0.4"]]}},
        {"private": {"addresses": ["10.0.0.4"] * 257}},
    ],
)
def test_gateway_tenant_refusal(tenants: object, caplog: pytest.LogCaptureFixture) -> None:
    """Do not borrow an address from an adjacent network or release incomplete tenant evidence."""
    users = {"name": "Users", "subnet": "10.0.0.0/24", "tenants": tenants}
    adjacent = {"name": "other", "subnet": "10.0.1.0/24"}
    with caplog.at_level(logging.DEBUG), pytest.raises(ValueError) as failure:
        AssignedTemplate.checked(GATEWAY, "gateway_templates", {"name": "wan", "networks": [users, adjacent]}, [])
    assert "private" not in str(failure.value) + caplog.text
    assert "10.0.0." not in str(failure.value) + caplog.text


@pytest.mark.parametrize(
    "rules",
    [
        [],
        None,
        [{}],
        [{"protocol": "tcp"}] * 257,
        [{"protocol": 6}],
        [{"protocol": ":0"}],
        [{"protocol": ":255"}],
        [{"protocol": ":06"}],
        [{"protocol": "unknown"}],
        [{"protocol": "tcp", "extra": True}],
        [{"protocol": "gre", "port_range": "443"}],
        *(
            [{"protocol": "tcp", "port_range": value}]
            for value in (False, "{{ports}}", "1-0", "80,80", "0", "65536", "22-24,24", "80,", "080")
        ),
    ],
)
def test_invalid_service_matches(rules: object) -> None:
    """Reject uncertain custom rules instead of widening a match."""
    service = {"name": "tools", "type": "custom", "addresses": ["10.0.0.0/24"], "specs": rules}
    with pytest.raises(ValueError, match="service"):
        ApplicationServices.validate(service)


@pytest.mark.parametrize("failover", ["none", "revertible", "non_revertible"])
def test_service_controls(failover: str) -> None:
    """Preserve explicit limits without inserting defaults into the original definition."""
    service = {"name": "office", "type": "apps", "apps": ["office365"]}
    controls = {
        "client_limit_down": 0,
        "client_limit_up": 107374182,
        "service_limit_down": 300000,
        "service_limit_up": 1,
        "failover_policy": failover,
        "sle_enabled": False,
        "ssr_relaxed_tcp_state_enforcement": True,
    }
    assert ApplicationServices.translate(service, str) == service
    result = ApplicationServices.translate({**service, **controls}, str)
    assert result == {**service, **controls}
    assert result["sle_enabled"] is False and result["ssr_relaxed_tcp_state_enforcement"] is True
    assert isinstance(result["client_limit_down"], int) and result["client_limit_down"] is not False


@pytest.mark.parametrize("name", ["client_limit_down", "client_limit_up", "service_limit_down", "service_limit_up"])
@pytest.mark.parametrize("value", [-1, 107374183, None, False, True, 1.0, "0", "{{limit}}"])
def test_invalid_service_limit(name: str, value: object) -> None:
    """Never interpret a Boolean value or a variable as an unlimited service."""
    with pytest.raises(ValueError, match="service"):
        ApplicationServices.validate({"name": "voice", "type": "apps", "apps": ["voice"], name: value})


@pytest.mark.parametrize(
    "options",
    [
        {"failover_policy": None},
        {"failover_policy": "NONE"},
        {"failover_policy": ["none"]},
        {"sle_enabled": 0},
        {"sle_enabled": "true"},
        {"ssr_relaxed_tcp_state_enforcement": 1},
        {"ssr_relaxed_tcp_state_enforcement": None},
        {"traffic_type": "unknown"},
    ],
)
def test_invalid_service_controls(options: dict[str, object]) -> None:
    """Do not widen the service schema to accept arbitrary traffic options."""
    with pytest.raises(ValueError, match="service"):
        ApplicationServices.validate({"name": "voice", "type": "apps", "apps": ["voice"], **options})


def test_category_service_projection() -> None:
    """A later source edit must not change the reviewed order or widen a category match."""
    categories, subcategories = ["Media"], ["Video", "Audio"]
    source = {"name": "voice", "type": "app_categories", "app_categories": categories}
    assert "app_subcategories" not in ApplicationServices.translate(source, str)
    result = ApplicationServices.translate({**source, "app_subcategories": subcategories}, str)
    categories.clear()
    subcategories.reverse()
    assert result["app_categories"] == ["Media"]
    assert result["app_subcategories"] == ["Video", "Audio"]


@pytest.mark.parametrize("values", [None, [], ["{{name}}"], ["Audio", "Audio"], [False], [str(i) for i in range(257)]])
def test_category_match_refusal(values: object) -> None:
    """Do not remove malformed subcategories to make a comparison succeed."""
    source = {"name": "voice", "type": "app_categories", "app_categories": ["Media"]}
    with pytest.raises(ValueError):
        ApplicationServices.validate({**source, "app_subcategories": values})


@pytest.mark.parametrize(
    "options",
    [
        {"local_routing": 1},
        {"local_routing": None},
        {"appqoe": {}},
        {"appqoe": False},
        {"appqoe": {"enabled": 0}},
        {"appqoe": {"enabled": "false"}},
        {"appqoe": {"enabled": True, "profile": "unknown"}},
        {"servicepolicy_id": GATEWAY},
    ],
)
def test_inline_options_refusal(options: dict[str, object]) -> None:
    """Reject incomplete options and references that require a different organization."""
    rule = {"name": "permit", "services": ["voice"], "tenants": ["users"], "action": "allow"}
    with pytest.raises(ValueError, match="policy"):
        ApplicationServices.policies([{**rule, **options}], {"voice"}, {"users"})


def test_inline_options_independent() -> None:
    """An absent rule option must remain distinct from an explicit false setting."""
    rule = {"name": "first", "services": ["voice"], "tenants": ["users"], "action": "deny"}
    quality = {"enabled": False}
    second = {**rule, "name": "last", "local_routing": True, "appqoe": quality}
    first, last = ApplicationServices.policies([rule, second], {"voice"}, {"users"})
    quality["enabled"] = True
    rule["services"].clear()
    assert "appqoe" not in first and "local_routing" not in first
    assert last["local_routing"] is True and last["appqoe"] == {"enabled": False}
    assert first["services"] == last["services"] == ["voice"]


def test_custom_service_matches() -> None:
    """Keep protocol numbers and the original port order across subnet translation."""
    rules = [{"protocol": ":1"}, {"protocol": "udp", "port_range": "65535,1-32"}, {"protocol": ":254"}]
    service = {"name": "tools", "type": "custom", "addresses": ["10.0.0.0/24"], "specs": rules}
    translated = ApplicationServices.translate(service, lambda _: "172.20.1.0/24")
    assert translated == {**service, "addresses": ["172.20.1.0/24"]}
    rules[1]["port_range"] = "1"
    assert translated["specs"][1]["port_range"] == "65535,1-32"


def test_service_port_limit() -> None:
    """Keep the original order at the limit and reject one additional selector."""
    ports = ",".join(str(port) for port in range(256, 0, -1))
    rules = [{"protocol": "tcp", "port_range": ports}]
    service = {"name": "tools", "type": "custom", "addresses": ["10.0.0.0/24"], "specs": rules}
    translated = ApplicationServices.translate(service, lambda _: "172.20.1.0/24")
    assert translated["specs"] == rules
    rules[0]["port_range"] += ",257"
    with pytest.raises(ValueError, match="port count"):
        ApplicationServices.validate(service)


def test_gateway_tenant_namespace() -> None:
    """Check the template limit and normalized names across distinct networks."""
    first = {"name": "Users", "subnet": "10.0.0.0/24", "tenants": {"Printer": {"addresses": ["10.0.0.9"]}}}
    second = {"name": "Other", "subnet": "10.0.1.0/24", "tenants": {}}
    settings = {"name": "wan", "networks": [first, second]}
    plan = AssignedTemplate.checked(GATEWAY, "gateway_templates", settings, [])
    assert plan.record() == settings and len(plan.prefixes) == 2
    second["tenants"] = {"PRINTER": {"addresses": ["10.0.1.9"]}}
    with pytest.raises(ValueError, match="ambiguous"):
        AssignedTemplate.checked(GATEWAY, "gateway_templates", settings, [])
    second["tenants"] = {"devices": {"addresses": [f"10.0.1.{index}" for index in range(256)]}}
    with pytest.raises(ValueError, match="count"):
        AssignedTemplate.checked(GATEWAY, "gateway_templates", settings, [])
    assert plan.record()["networks"][1]["tenants"] == {}


@pytest.mark.parametrize("counts", [[True, 0], [1, False], [0, 1], [1, -1], [1, 2000], [1], None])
def test_invalid_usage(counts: object) -> None:
    """Reject malformed counts before an operator can confirm the review."""
    with pytest.raises(SiteTemplateReferenceError, match="source site counts"):
        DirectAssignments.counts(counts)


@pytest.mark.parametrize("direct,missing", [(1, 1999), (2000, 0), (1, 0)])
def test_usage_limits(direct: int, missing: int) -> None:
    """Accept the full site inventory only when the two groups fit together."""
    assert DirectAssignments.counts([direct, missing]) == (direct, missing)
    with pytest.raises(SiteTemplateReferenceError, match="Invalid source site counts"):
        DirectAssignments.counts([direct, 2001 - direct])


@pytest.mark.parametrize(
    "change",
    [
        {"ok": 1},
        {"complete": True},
        {"org_id": SITE},
        {"site_id": ORG},
        {"extra": "private"},
        {"results": []},
        {"results": [["office", "0" * 64, "matching"]]},
        {"results": [["tools", "1" * 64, "matching"]]},
        {"results": [["tools", "0" * 64, "created"]]},
        {"results": [["tools", "0" * 64, "matching", "private"]]},
    ],
)
def test_lab_service_result_must_match_the_proposal(change: dict[str, object]) -> None:
    """Reject a changed lab, translated service, or write status."""
    expected = [["tools", "0" * 64]]
    reply = {"ok": True, "complete": False, "org_id": ORG, "site_id": SITE, "results": [[*expected[0], "matching"]]}
    with pytest.raises(ValueError):
        LabServices.parse({**reply, **change}, SiteScope(ORG, SITE), expected)


@pytest.mark.parametrize(
    "change",
    [
        {"ok": 1},
        {"complete": True},
        {"org_id": SITE},
        {"site_id": ORG},
        {"settings": {}},
        {"prefixes": None},
        {"prefixes": [0]},
        {"prefixes": ["fd00::/64", "fd00::/64"]},
        {"prefixes": ["fd00::1/64"]},
        {"prefixes": ["172.20.1.0/25", "172.20.1.1/25"]},
    ],
)
def test_lab_prefixes_reject_inconsistent_evidence(change: dict[str, object]) -> None:
    """A forged reply cannot remove a lab exclusion or add fields to the report."""
    reply = {"ok": True, "complete": False, "org_id": ORG, "site_id": SITE, "prefixes": ["fd00::/64"]}
    with pytest.raises(ValueError):
        SitePrefixes.parse({**reply, **change}, SiteScope(ORG, SITE))


@pytest.fixture
def references() -> list[dict[str, object]]:
    """Include a direct assignment that differs from the observed list."""
    return [
        {"field": "gatewaytemplate_id", "state": "present", "id": GATEWAY, "derived_ids": [SITE, ORG]},
        {"field": "networktemplate_id", "state": "null", "id": None, "derived_ids": []},
        {"field": "routertemplate_id", "state": "present", "id": ROUTER, "derived_ids": None},
        {"field": "sitetemplate_id", "state": "missing", "id": None, "derived_ids": [SITE]},
    ]


@pytest.mark.parametrize("state,origin", [("null", False), ("present", True), ("missing", True), ("null", 1)])
def test_inconsistent_source_origin(references: list[dict[str, object]], state: str, origin: object) -> None:
    """Reject a substituted origin even if the source template identifier and settings did not change."""
    references[1].update(state=state, id=GATEWAY if state == "present" else None, derived_ids=[GATEWAY])
    report = TemplateReport.parse({"ok": True, "complete": False, "rows": references})
    reply = {
        "ok": True,
        "complete": False,
        "org_id": ORG,
        "site_id": SITE,
        "id": GATEWAY,
        "collection": "network_templates",
        "settings": {"name": "floor", "networks": {"users": {"vlan_id": 40, "subnet": "10.0.0.0/24"}}},
        "services": [],
        "derived_only": origin,
    }
    with pytest.raises(ValueError, match="origin changed"):
        report.assigned(reply, SiteScope(ORG, SITE), "switch")


@pytest.mark.parametrize("case", ["extra", "omitted", "invalid", "order", "unrelated", "duplicate"])
def test_gateway_plan_rejects_inconsistent_services(references: list[dict[str, object]], case: str) -> None:
    """The client must reject a partial or substituted service list even after a successful read."""
    references[0]["derived_ids"] = [GATEWAY]
    report = TemplateReport.parse({"ok": True, "complete": False, "rows": references})
    rule = {"name": "office", "action": "allow", "tenants": ["users"], "services": ["one", "two"]}
    settings = {"name": "wan", "networks": [{"name": "users", "subnet": "10.0.0.0/24"}], "service_policies": [rule]}
    services = [{"name": name, "type": "apps", "apps": ["app"]} for name in ("one", "two")]
    envelope = {"ok": True, "complete": False, "org_id": ORG, "site_id": SITE, "id": GATEWAY}
    reply = {
        **envelope,
        "collection": "gateway_templates",
        "settings": settings,
        "services": services,
        "derived_only": False,
    }
    if case == "extra":
        services.append({"name": "three", "type": "apps", "apps": ["extra"]})
    if case == "omitted":
        del reply["services"]
    if case == "invalid":
        services[1]["description"] = "private"
    if case == "order":
        services.reverse()
    if case == "unrelated":
        services[0]["name"] = "other"
    if case == "duplicate":
        services[1]["name"] = "one"
    with pytest.raises(ValueError):
        report.assigned(reply, SiteScope(ORG, SITE), "gateway")


def test_template_report_distinguishes_unavailable_and_empty(
    references: list[dict[str, object]], caplog: pytest.LogCaptureFixture
) -> None:
    """Retain observations without inferring router inheritance or exposing identifiers in logs."""
    caplog.set_level(logging.DEBUG)
    result = TemplateReport.parse({"ok": True, "complete": False, "rows": references[::-1]})
    references[0]["derived_ids"] = []
    assert result.lines("Source") == (
        f"Source gateway template: direct {GATEWAY}. Derived: {SITE}, {ORG}.",
        "Source gateway: the direct ID is absent from the derived list.",
        "Source switch template: direct null. Derived: none.",
        f"Source router template: direct {ROUTER}. Derived: unavailable.",
        f"Source site template: direct missing. Derived: {SITE}.",
    )
    assert GATEWAY not in repr(result) and ORG not in caplog.text and ROUTER not in caplog.text


@pytest.mark.parametrize(
    "index,change",
    [
        (0, {"field": "routertemplate_id", "derived_ids": None}),
        (0, {"field": "unknown"}),
        (0, {"state": "missing"}),
        (0, {"id": None}),
        (0, {"id": "private-value"}),
        (0, {"derived_ids": [ORG, ORG.upper()]}),
        (0, {"derived_ids": ["private-value"]}),
        (0, {"derived_ids": None}),
        (1, {"state": "absent"}),
        (2, {"derived_ids": []}),
        (3, {"settings": "private-value"}),
    ],
)
def test_invalid_template_row_blocks_report(
    references: list[dict[str, object]], index: int, change: dict[str, object]
) -> None:
    """Reject a malformed family instead of reporting that it has no templates."""
    references[index].update(change)
    with pytest.raises(ValueError) as error:
        TemplateReport.parse({"ok": True, "complete": False, "rows": references})
    assert "private-value" not in "".join(traceback.format_exception(error.value))


def test_invalid_template_envelope_blocks_report(references: list[dict[str, object]]) -> None:
    """A partial reply cannot assert completeness, include extra data, or omit a family."""
    reply = {"ok": True, "complete": False, "rows": references}
    for change in ({"ok": 1}, {"complete": True}, {"complete": 0}, {"extra": 1}, {"rows": references[1:]}):
        with pytest.raises(ValueError):
            TemplateReport.parse({**reply, **change})
    references[0]["derived_ids"] = [str(index).zfill(36) for index in range(2000)]
    with pytest.raises(ValueError, match="too large"):
        TemplateReport.parse(reply)


def test_projects_explicit_missing_and_null_references_without_authorizing_writes() -> None:
    """Keep distinct site references and do not infer an inherited configuration."""
    record = {
        "id": SITE,
        "org_id": ORG,
        "gatewaytemplate_id": GATEWAY,
        "networktemplate_id": None,
        "routertemplate_id": ROUTER,
        "unrelated_configuration": {"password": "synthetic-secret"},
    }
    result = SiteTemplateReferenceProjector().project(record, SITE, ORG)
    record["gatewaytemplate_id"] = ROUTER
    assert [(item.field_name, item.state, item.template_id) for item in result.references] == [
        ("gatewaytemplate_id", "present", GATEWAY),
        ("networktemplate_id", "null", None),
        ("routertemplate_id", "present", ROUTER),
        ("sitetemplate_id", "missing", None),
    ]
    assert result.complete is False
    assert result.write_authorized is False
    assert GATEWAY not in repr(result)
    assert GATEWAY not in repr(result.references[0])
    assert "synthetic-secret" not in repr(result)


@pytest.mark.parametrize(
    "record",
    [
        None,
        {},
        {"id": SITE, "org_id": ORG, "error": None},
        {"id": ORG, "org_id": ORG},
        {"id": SITE, "org_id": SITE},
        {"id": SITE, "org_id": ORG, "routertemplate_id": "invalid-secret"},
        {"id": SITE, "org_id": ORG, "networktemplate_id": 123},
    ],
)
def test_rejects_bad_scope_and_references_without_disclosing_values(
    record: object, caplog: pytest.LogCaptureFixture
) -> None:
    """Refuse invalid inputs before they can become a template dependency."""
    caplog.set_level(logging.DEBUG)
    with pytest.raises(SiteTemplateReferenceError) as error:
        SiteTemplateReferenceProjector().project(record, SITE, ORG)
    assert "invalid-secret" not in str(error.value)
    assert "invalid-secret" not in "".join(traceback.format_exception(error.value))
    assert "invalid-secret" not in caplog.text


@pytest.mark.parametrize("site_id,org_id", [("", ORG), (SITE, "invalid"), (SITE, None)])
def test_rejects_invalid_requested_scope(site_id: object, org_id: object) -> None:
    """Reject malformed requested identifiers before using the site record."""
    with pytest.raises(SiteTemplateReferenceError):
        SiteTemplateReferenceProjector().project({"id": SITE, "org_id": ORG}, cast(str, site_id), cast(str, org_id))
