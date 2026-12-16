"""Verify that read-only address candidates retain their applicable exclusions."""

import pytest

from src.interfaces.campus_clone.domain.addressing.mapping import MappingError
from src.interfaces.campus_clone.planning.addressing import (
    AddressPoolExhaustedError,
    LabAddressRequest,
    ProtectedPrefix,
)
from src.interfaces.campus_clone.planning.mapping import AddressMappingPlanner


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
    mapping = AddressMappingPlanner().plan(request, "evidence-1")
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
        AddressMappingPlanner().plan(request, "evidence-1")


def test_invalid_evidence_is_rejected_without_logging_configuration(caplog: pytest.LogCaptureFixture) -> None:
    """A missing evidence reference does not yield a mapping or log the source prefix."""
    request = LabAddressRequest("192.0.2.0/24", "198.51.100.0/24", "lab-vrf", ())
    with pytest.raises(MappingError):
        AddressMappingPlanner().plan(request, "")
    assert "Address mapping failed validation" in caplog.text
    assert "192.0.2.0/24" not in caplog.text
    assert "198.51.100.0/24" not in caplog.text
