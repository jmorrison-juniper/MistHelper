"""Behavior tests for campus clone selection validation."""

from dataclasses import replace
from typing import Any

import pytest

from src.interfaces.campus_clone.domain.selection import (
    CloneSelection,
    SelectionValidationError,
    SelectionValidator,
    SiteScope,
)

COMPONENTS = ("templates", "devices", "networks", "bgp", "bfd")
SOURCE = SiteScope(org_id="org-prod", site_id="site-prod")
DESTINATION = SiteScope(org_id="org-lab", site_id="site-lab")
DEVICE_IDS = ("dev-001", "dev-002")


def selection(**overrides: Any) -> CloneSelection:
    """Build a valid selection and apply the overrides for one test case."""
    base = CloneSelection(
        operator="msp.operator",
        source=SOURCE,
        destination=DESTINATION,
        components=("templates", "devices"),
        devices=DEVICE_IDS,
    )
    return replace(base, **overrides)


@pytest.fixture
def validator() -> SelectionValidator:
    """Return a validator built from the injected component contract."""
    return SelectionValidator(COMPONENTS, supported_device_types=("switch", "gateway"))


def test_accepts_valid_selection_and_returns_tuples(validator: SelectionValidator) -> None:
    accepted = validator.validate(selection(components=["templates"], devices=["dev-001"]))
    assert accepted.components == ("templates",)
    assert accepted.devices == ("dev-001",)


@pytest.mark.parametrize(
    "overrides",
    [
        {"source": SiteScope("org-lab", "site-prod")},
        {"source": SiteScope("ORG-LAB", "site-prod")},
        {"destination": SiteScope("org-lab", "site-prod")},
        {"destination": SiteScope("org-lab", "SITE-PROD")},
    ],
    ids=["same-org", "org-case-only", "same-site", "site-case-only"],
)
def test_rejects_same_organization_or_site(validator: SelectionValidator, overrides: dict[str, Any]) -> None:
    with pytest.raises(SelectionValidationError, match="must be different"):
        validator.validate(selection(**overrides))


@pytest.mark.parametrize(
    "bad_text",
    ["", " ", " msp.operator", "msp operator", "msp\toperator", "msp\x00op", "msp\u200bop"],
    ids=["empty", "blank", "leading-space", "inner-space", "tab", "nul", "zero-width"],
)
def test_rejects_unsafe_operator_text(validator: SelectionValidator, bad_text: str) -> None:
    with pytest.raises(SelectionValidationError, match="operator"):
        validator.validate(selection(operator=bad_text))


def test_rejects_unsafe_site_identifier(validator: SelectionValidator) -> None:
    with pytest.raises(SelectionValidationError, match="destination.site_id"):
        validator.validate(selection(destination=SiteScope("org-lab", "site\nlab")))


def test_accepts_long_operator_identifier(validator: SelectionValidator) -> None:
    """Do not reject an operator identifier without a documented length limit."""
    identifier = "a" * 254
    assert validator.validate(selection(operator=identifier)).operator == identifier


@pytest.mark.parametrize("empty", [[], ()], ids=["empty-list", "empty-tuple"])
def test_rejects_empty_components_and_devices(validator: SelectionValidator, empty: list[str]) -> None:
    with pytest.raises(SelectionValidationError, match="At least one"):
        validator.validate(selection(components=empty))
    with pytest.raises(SelectionValidationError, match="At least one"):
        validator.validate(selection(devices=empty))


def test_accepts_supported_device_type_without_device_ids(validator: SelectionValidator) -> None:
    """A device type can select devices without explicit device IDs."""
    accepted = validator.validate(selection(devices=(), device_types=["switch"]))
    assert accepted.devices == ()
    assert accepted.device_types == ("switch",)


def test_rejects_unsupported_device_type(validator: SelectionValidator) -> None:
    """A device type needs an explicit supported contract."""
    with pytest.raises(SelectionValidationError, match="Unsupported device type"):
        validator.validate(selection(devices=(), device_types=("unknown",)))


def test_rejects_duplicate_device_types(validator: SelectionValidator) -> None:
    """Repeated device types cannot change the selected scope."""
    with pytest.raises(SelectionValidationError, match="Duplicate device type"):
        validator.validate(selection(device_types=("switch", "switch")))


def test_rejects_text_instead_of_list_for_selections(validator: SelectionValidator) -> None:
    with pytest.raises(SelectionValidationError, match="must be a list or a tuple"):
        validator.validate(selection(components="templates"))


def test_rejects_component_outside_injected_contract(validator: SelectionValidator) -> None:
    with pytest.raises(SelectionValidationError, match="Unsupported component"):
        validator.validate(selection(components=["templates", "firewall"]))


def test_rejects_duplicate_component(validator: SelectionValidator) -> None:
    with pytest.raises(SelectionValidationError, match="Duplicate component"):
        validator.validate(selection(components=["templates", "templates"]))


def test_rejects_duplicate_device_ignoring_case(validator: SelectionValidator) -> None:
    with pytest.raises(SelectionValidationError, match="Duplicate device"):
        validator.validate(selection(devices=["ABC-1", "abc-1"]))


def test_rejects_device_with_whitespace(validator: SelectionValidator) -> None:
    with pytest.raises(SelectionValidationError, match="device must not contain"):
        validator.validate(selection(devices=["dev 001"]))


def test_rejects_non_selection_object(validator: SelectionValidator) -> None:
    with pytest.raises(SelectionValidationError, match="must be a CloneSelection"):
        validator.validate({"operator": "msp"})  # type: ignore[arg-type]


def test_rejects_plain_string_as_site_scope(validator: SelectionValidator) -> None:
    with pytest.raises(SelectionValidationError, match="must be a SiteScope"):
        validator.validate(selection(source="org-prod/site-prod"))  # type: ignore[arg-type]


def test_rejects_empty_component_contract() -> None:
    with pytest.raises(SelectionValidationError, match="must not be empty"):
        SelectionValidator(())


@pytest.mark.parametrize("contract", ["networks", ("networks", "networks")])
def test_rejects_ambiguous_component_contract(contract: Any) -> None:
    with pytest.raises(SelectionValidationError, match="Supported component"):
        SelectionValidator(contract)
