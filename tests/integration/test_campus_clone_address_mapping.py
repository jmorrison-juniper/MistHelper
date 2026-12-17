"""Verify that read-only address candidates retain their applicable exclusions."""

import pytest

from src.interfaces.campus_clone.domain.addressing.address import (
    AddressBlock,
    AddressOverlapValidator,
    AddressValidationError,
)
from src.interfaces.campus_clone.domain.addressing.mapping import AddressMapping, MappingError, MappingProvenance
from src.interfaces.campus_clone.planning.addressing.rules import AddressPoolExhaustedError
from src.interfaces.campus_clone.planning.addressing.schemas import LabAddressRequest, ProtectedPrefix
from src.interfaces.campus_clone.planning.composition import AddressPlanningComposition


def test_candidate_becomes_mapping_with_applicable_exclusions() -> None:
    """Keep the supplied evidence and only the exclusions for the selected address domain."""
    request = LabAddressRequest(
        source_prefix="192.0.2.0/25",
        pool_prefix="198.51.100.0/24",
        collision_domain="lab-vrf",
        protected_prefixes=(
            ProtectedPrefix("198.51.100.0/25", "lab-vrf"),
            ProtectedPrefix("198.51.100.128/25", "other-vrf"),
            ProtectedPrefix("2001:db8::/32", "lab-vrf"),
        ),
    )
    mapping = AddressPlanningComposition.mapping_planner().plan(request, "evidence-1")
    assert mapping.source == "192.0.2.0/25"
    assert mapping.destination == "198.51.100.128/25"
    assert mapping.collision_domain == "lab-vrf"
    assert mapping.provenance.pool == "198.51.100.0/24"
    assert mapping.provenance.exclusions == ("198.51.100.0/25",)
    assert mapping.provenance.evidence == "evidence-1"
    assert mapping.write_authorized is False


def test_exhausted_pool_never_returns_a_mapping() -> None:
    """An exhausted pool produces an explicit planning failure."""
    request = LabAddressRequest(
        "192.0.2.0/24",
        "198.51.100.0/24",
        "lab-vrf",
        (ProtectedPrefix("198.51.100.0/24", "lab-vrf"),),
    )
    with pytest.raises(AddressPoolExhaustedError):
        AddressPlanningComposition.mapping_planner().plan(request, "evidence-1")


def test_invalid_evidence_is_rejected_without_logging_configuration(caplog: pytest.LogCaptureFixture) -> None:
    """A missing evidence reference does not yield a mapping or log the source prefix."""
    request = LabAddressRequest("192.0.2.0/24", "198.51.100.0/24", "lab-vrf", ())
    with pytest.raises(MappingError):
        AddressPlanningComposition.mapping_planner().plan(request, "")
    assert "Address mapping failed validation" in caplog.text
    assert "192.0.2.0/24" not in caplog.text
    assert "198.51.100.0/24" not in caplog.text


def test_batch_rejects_overlapping_proposals_in_one_domain() -> None:
    """Reject overlapping proposed destinations even when each individual mapping is valid."""
    provenance = MappingProvenance("198.51.100.0/24", (), "evidence-1")
    mappings = (
        AddressMapping("192.0.2.0/24", "198.51.100.0/24", "lab-vrf", provenance),
        AddressMapping("192.0.2.0/25", "198.51.100.0/25", "lab-vrf", provenance),
    )
    blocks = tuple(AddressBlock(item.destination, item.collision_domain) for item in mappings)
    with pytest.raises(AddressValidationError, match="overlap") as error:
        AddressOverlapValidator().require_disjoint(blocks)
    assert "198.51.100.0" not in str(error.value)
    assert "lab-vrf" not in str(error.value)


def test_batch_accepts_disjoint_proposals_and_separate_domains() -> None:
    """Permit distinct destinations and independent routing domains."""
    provenance = MappingProvenance("198.51.100.0/24", (), "evidence-1")
    mappings = (
        AddressMapping("192.0.2.0/25", "198.51.100.0/25", "lab-vrf", provenance),
        AddressMapping("192.0.2.128/25", "198.51.100.128/25", "lab-vrf", provenance),
        AddressMapping("192.0.2.0/25", "198.51.100.0/25", "other-vrf", provenance),
    )
    blocks = tuple(AddressBlock(item.destination, item.collision_domain) for item in mappings)
    assert AddressOverlapValidator().require_disjoint(blocks) is None


def test_batch_keeps_ipv4_and_ipv6_separate() -> None:
    """Keep distinct address families independent in one routing domain."""
    ipv4 = MappingProvenance("0.0.0.0/0", (), "evidence-1")
    ipv6 = MappingProvenance("::/0", (), "evidence-1")
    mappings = (
        AddressMapping("192.0.2.0/24", "0.0.0.0/24", "lab-vrf", ipv4),
        AddressMapping("2001:db8::/32", "::/32", "lab-vrf", ipv6),
    )
    blocks = tuple(AddressBlock(item.destination, item.collision_domain) for item in mappings)
    assert AddressOverlapValidator().require_disjoint(blocks) is None
