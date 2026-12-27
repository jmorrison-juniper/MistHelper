"""Behavior tests for the operator context, provider row, and menu number checks of the clone selector."""

import pytest

from src.interfaces.campus_clone.cli.models import ScopeChoice
from src.interfaces.campus_clone.cli.validation import (
    MAX_CHOICES,
    ChoiceValidator,
    SelectionValidationError,
)

MSP_ID = "11111111-1111-1111-1111-111111111111"  # Fixed MSP identifier for every row
ORG_ID = "22222222-2222-2222-2222-222222222222"  # Fixed organization identifier for site parent checks
OTHER_ORG_ID = "33333333-3333-3333-3333-333333333333"  # Organization that a site row must not name


def row(row_id: str, name: str = "Name", **extra: object) -> dict[str, object]:
    """Build one provider row with an ID and a name, plus any extra fields."""
    return {"id": row_id, "name": name, **extra}  # Merge the optional fields after the required pair


@pytest.fixture
def validator() -> ChoiceValidator:
    """Return a fresh validator for each test."""
    return ChoiceValidator()


class TestOperatorContext:
    """Identity and session checks fail closed when either input is missing."""

    @pytest.mark.parametrize("identity", [None, "", "   ", 42, "bad\x00name"])
    def test_rejects_missing_or_invalid_identity(self, validator: ChoiceValidator, identity: object) -> None:
        """A missing, blank, non-text, or control-character identity raises an error."""
        with pytest.raises(SelectionValidationError):
            validator.require_identity(identity)

    def test_accepts_printable_identity(self, validator: ChoiceValidator) -> None:
        """A printable identity is returned unchanged."""
        assert validator.require_identity("msp.operator") == "msp.operator"

    def test_rejects_missing_session(self, validator: ChoiceValidator) -> None:
        """A None session means the caller supplied no session object."""
        with pytest.raises(SelectionValidationError, match="session is missing"):
            validator.require_session(None)


class TestMspAndOrgRows:
    """MSP and organization lists must be nonempty, bounded, unique, and fully named."""

    def test_returns_choices_in_list_order(self, validator: ChoiceValidator) -> None:
        """Valid rows become choices with the same IDs and names, in the same order."""
        choices = validator.msp_choices([row(MSP_ID, "Acme MSP"), row(ORG_ID, "Second")])
        assert choices == (ScopeChoice(MSP_ID, "Acme MSP"), ScopeChoice(ORG_ID, "Second"))

    @pytest.mark.parametrize("entries", [[], None, "not-a-list", {"id": MSP_ID}])
    def test_rejects_empty_or_non_list_input(self, validator: ChoiceValidator, entries: object) -> None:
        """An empty, missing, or non-list input fails closed."""
        with pytest.raises(SelectionValidationError):
            validator.org_choices(entries)

    def test_rejects_list_over_the_bound(self, validator: ChoiceValidator) -> None:
        """A list longer than the fixed bound is rejected, so the menu stays bounded."""
        too_many = [row(f"00000000-0000-0000-0000-{index:012d}") for index in range(MAX_CHOICES + 1)]
        with pytest.raises(SelectionValidationError, match="more than"):
            validator.org_choices(too_many)

    @pytest.mark.parametrize(
        "bad_row",
        [
            "not-an-object",
            {"name": "No ID"},
            {"id": "not-a-uuid", "name": "Bad ID"},
            {"id": MSP_ID},
            {"id": MSP_ID, "name": "   "},
            {"id": MSP_ID, "name": "Tab\tName"},
        ],
    )
    def test_rejects_malformed_rows(self, validator: ChoiceValidator, bad_row: object) -> None:
        """A row that is not an object, or that lacks a UUID or a printable name, fails closed."""
        with pytest.raises(SelectionValidationError):
            validator.msp_choices([row(MSP_ID, "Good"), bad_row])

    def test_rejects_duplicate_ids_regardless_of_case(self, validator: ChoiceValidator) -> None:
        """Two rows with one ID in different letter case are a duplicate, because UUID case is not significant."""
        with pytest.raises(SelectionValidationError, match="repeats"):
            validator.org_choices([row(ORG_ID.upper(), "First"), row(ORG_ID.lower(), "Second")])


class TestSiteRows:
    """Site rows must name the organization that the request used."""

    def test_accepts_sites_of_the_requested_org(self, validator: ChoiceValidator) -> None:
        """A site whose org_id matches the requested organization is accepted."""
        choices = validator.site_choices([row(MSP_ID, "HQ", org_id=ORG_ID)], ORG_ID)
        assert choices == (ScopeChoice(MSP_ID, "HQ"),)

    @pytest.mark.parametrize("site_extra", [{"org_id": OTHER_ORG_ID}, {}])
    def test_rejects_site_from_another_org_or_without_org(self, validator: ChoiceValidator, site_extra: dict) -> None:
        """A site that names another organization, or names none, fails closed."""
        with pytest.raises(SelectionValidationError, match="does not belong"):
            validator.site_choices([row(MSP_ID, "HQ", **site_extra)], ORG_ID)


class TestMenuNumber:
    """Operator entries map to one listed item or fail with a clear message."""

    def test_maps_one_based_number_to_index(self, validator: ChoiceValidator) -> None:
        """The number 1 selects index 0, and the last number selects the last index."""
        assert validator.menu_index(" 1 ", 3) == 0
        assert validator.menu_index("3", 3) == 2

    @pytest.mark.parametrize("entry", ["", "0", "4", "-1", "1.0", "one", "+2", "1234567"])
    def test_rejects_entries_outside_the_list(self, validator: ChoiceValidator, entry: str) -> None:
        """Blank, zero, out-of-range, signed, decimal, and oversized entries are rejected."""
        with pytest.raises(SelectionValidationError):
            validator.menu_index(entry, 3)


class TestDistinctChoices:
    """Source and destination choices of one kind must differ."""

    def test_rejects_same_id_in_any_case(self, validator: ChoiceValidator) -> None:
        """The same ID in another letter case counts as the same choice."""
        first = ScopeChoice(ORG_ID, "Prod")
        with pytest.raises(SelectionValidationError, match="different organization"):
            validator.require_distinct("organization", first, ScopeChoice(ORG_ID.upper(), "Lab"))

    def test_accepts_different_ids(self, validator: ChoiceValidator) -> None:
        """Two different IDs pass the distinct check, which returns None and raises nothing."""
        result = validator.require_distinct("site", ScopeChoice(ORG_ID, "A"), ScopeChoice(OTHER_ORG_ID, "B"))

        assert result is None  # The check passes silently for two different IDs
