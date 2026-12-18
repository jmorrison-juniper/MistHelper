"""Test the read-only projection of explicit site template references."""

import logging
import traceback
from typing import cast

import pytest

from src.interfaces.campus_clone.discovery.site.template_references import (
    SiteTemplateReferenceError,
    SiteTemplateReferenceProjector,
)

SITE = "11111111-2222-4333-8444-555555555555"
ORG = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
GATEWAY = "11111111-2222-4333-8444-666666666666"
ROUTER = "11111111-2222-4333-8444-777777777777"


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
