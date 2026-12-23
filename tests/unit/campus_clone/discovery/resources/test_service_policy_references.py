"""Verify the read-only projection of service policy references."""

import json
import logging
import traceback
from typing import cast

import pytest

from src.interfaces.campus_clone.discovery.inventory_pages.resources.service_policy import (
    PolicyLinks,
    ServicePolicyReferenceError,
    ServicePolicyReferenceProjector,
)

ORG = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
POLICY = "11111111-2222-4333-8444-555555555555"


@pytest.mark.parametrize("body", [b"", b'{"service_policies":[{"name":"first"}'])
def test_empty_body_and_malformed_json_stop_link_submission(body: bytes) -> None:
    """Never submit a partial rule list or consume the verified link on a parse failure."""
    links = PolicyLinks(((POLICY, '{"name": "first"}'),))
    with pytest.raises(json.JSONDecodeError) as failure:
        links.submission(body.decode("utf-8"))
    assert POLICY not in str(failure.value)
    valid = links.submission('{"service_policies": [{"name": "first"}]}')
    assert json.loads(valid) == {"service_policies": [{"servicepolicy_id": POLICY}]}


def test_mixed_policy_order() -> None:
    """Keep two links on opposite sides of an inline rule without changing the source."""
    first = {"name": "first", "action": "deny"}
    middle = {"name": "middle", "action": "allow"}
    last = {"name": "last", "action": "allow"}
    links = PolicyLinks(((POLICY, json.dumps(first, sort_keys=True)), (ORG, json.dumps(last, sort_keys=True))))
    source = {"service_policies": [{"servicepolicy_id": POLICY}, middle, {"servicepolicy_id": ORG}]}
    expanded = links.expand(source)
    assert expanded == {"service_policies": [first, middle, last]}
    assert json.loads(links.submission(json.dumps(expanded))) == source
    assert "servicepolicy_id" in source["service_policies"][0]
    assert POLICY not in repr(links)
    with pytest.raises(ValueError, match="differs"):
        links.submission(json.dumps({"service_policies": [last, middle, first]}))
    with pytest.raises(ValueError, match="missing"):
        links.submission(json.dumps({"service_policies": [first, middle]}))


@pytest.mark.parametrize("value", [None, 1, "invalid", ORG.upper()])
def test_link_identity_is_canonical(value: object) -> None:
    """Do not treat malformed dictionary keys or a different spelling as missing links."""
    with pytest.raises(ValueError, match="identifier"):
        PolicyLinks.identifiers({"service_policies": [{"servicepolicy_id": value}]})


def test_preserves_reference_states_order_and_unresolved_names() -> None:
    """Keep ambiguous service names without claiming complete configuration."""
    services = ["private-service", "private-group", "private-service"]
    record = {
        "id": POLICY,
        "org_id": ORG,
        "services": services,
        "tenants": None,
        "path_preference": "private-path",
        "antivirus": {"private": "sensitive-configuration"},
    }
    result = ServicePolicyReferenceProjector().project(record, POLICY, ORG)
    services.append("later")
    assert [(item.field_name, item.state, item.values) for item in result.references] == [
        ("services", "present", ("private-service", "private-group", "private-service")),
        ("tenants", "null", ()),
        ("path_preference", "present", ("private-path",)),
    ]
    assert result.complete is False
    assert result.write_authorized is False
    assert "private-service" not in repr(result)
    assert "private-service" not in repr(result.references[0])
    assert POLICY not in repr(result)
    assert "sensitive-configuration" not in repr(result)


def test_distinguishes_missing_empty_and_null_reference_fields() -> None:
    """Do not treat an omitted field as proof of an empty reference list."""
    record = {"id": POLICY, "org_id": ORG, "services": [], "path_preference": None}
    result = ServicePolicyReferenceProjector().project(record, POLICY, ORG)
    assert [(item.field_name, item.state, item.values) for item in result.references] == [
        ("services", "present", ()),
        ("tenants", "missing", ()),
        ("path_preference", "null", ()),
    ]


def test_accepts_reference_values_at_the_size_limits() -> None:
    """Keep values at both bounds without changing their order or content."""
    names = ["x" * 1024] * 256
    result = ServicePolicyReferenceProjector().project({"id": POLICY, "org_id": ORG, "services": names}, POLICY, ORG)
    assert result.references[0].values == tuple(names)


@pytest.mark.parametrize(
    "record",
    [
        None,
        {},
        {"id": POLICY, "org_id": ORG, "error": None},
        {"id": ORG, "org_id": ORG},
        {"id": POLICY, "org_id": POLICY},
        {"id": POLICY, "org_id": ORG, "services": ["private\nvalue"]},
        {"id": POLICY, "org_id": ORG, "services": "private-value"},
        {"id": POLICY, "org_id": ORG, "services": [""]},
        {"id": POLICY, "org_id": ORG, "services": ["x" * 1025]},
        {"id": POLICY, "org_id": ORG, "tenants": ["name"] * 257},
        {"id": POLICY, "org_id": ORG, "path_preference": ["private-value"]},
    ],
)
def test_rejects_invalid_scope_and_references_without_disclosing_values(
    record: object, caplog: pytest.LogCaptureFixture
) -> None:
    """Reject malformed records without exposing their content in diagnostics."""
    caplog.set_level(logging.DEBUG)
    with pytest.raises(ServicePolicyReferenceError) as error:
        ServicePolicyReferenceProjector().project(record, POLICY, ORG)
    assert "private-value" not in str(error.value)
    assert "private-value" not in "".join(traceback.format_exception(error.value))
    assert "private-value" not in caplog.text


@pytest.mark.parametrize("policy_id,org_id", [("", ORG), (POLICY, "invalid"), (POLICY, None)])
def test_rejects_invalid_requested_scope(policy_id: object, org_id: object) -> None:
    """Reject malformed identifiers before accepting a policy record."""
    with pytest.raises(ServicePolicyReferenceError):
        ServicePolicyReferenceProjector().project(
            {"id": POLICY, "org_id": ORG}, cast(str, policy_id), cast(str, org_id)
        )
