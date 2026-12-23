"""Verify immutable address mapping records without authorizing a write."""

from dataclasses import FrozenInstanceError

import pytest

from src.interfaces.campus_clone.domain.addressing.mapping import (
    AddressMapping,
    MappingError,
    MappingProvenance,
)


@pytest.mark.parametrize(
    ("source", "destination", "pool", "exclusions"),
    [
        ("192.0.2.0/24", "198.51.100.0/24", "198.51.100.0/23", ("198.51.101.0/24",)),
        ("2001:db8:1::/64", "2001:db8:2::/64", "2001:db8::/32", ("2001:db8:3::/64",)),
    ],
)
def test_mapping_records_pool_and_exclusions(
    source: str, destination: str, pool: str, exclusions: tuple[str, ...]
) -> None:
    """A valid candidate retains its provenance but grants no write permission."""
    provenance = MappingProvenance(pool, exclusions, "evidence-1")
    mapping = AddressMapping(source, destination, "lab-vrf", provenance)
    assert mapping.provenance == provenance
    assert mapping.destination == destination
    assert mapping.write_authorized is False
    with pytest.raises(FrozenInstanceError):
        mapping.destination = source


@pytest.mark.parametrize(
    ("source", "destination", "pool", "exclusions"),
    [
        ("192.0.2.0/24", "198.51.100.0/25", "198.51.100.0/24", ()),
        ("192.0.2.0/24", "2001:db8::/64", "2001:db8::/32", ()),
        ("192.0.2.0/24", "198.51.101.0/24", "198.51.100.0/24", ()),
        ("192.0.2.0/24", "198.51.100.0/24", "198.51.100.0/24", ("198.51.100.128/25",)),
        ("192.0.2.1/24", "198.51.100.0/24", "198.51.100.0/24", ()),
    ],
)
def test_invalid_mapping_is_rejected(source: str, destination: str, pool: str, exclusions: tuple[str, ...]) -> None:
    """Reject size, family, pool, protected-prefix, and canonicalization conflicts."""
    with pytest.raises(MappingError):
        AddressMapping(source, destination, "lab-vrf", MappingProvenance(pool, exclusions, "evidence-1"))


@pytest.mark.parametrize("evidence", ["", " ", " evidence", "evidence\nid"])
def test_invalid_evidence_reference_is_rejected(evidence: str) -> None:
    """Reject an absent or ambiguous provenance reference."""
    with pytest.raises(MappingError):
        MappingProvenance("198.51.100.0/24", (), evidence)


def test_invalid_pool_does_not_retain_private_exception_context() -> None:
    """Do not retain a parser exception with a private prefix."""
    with pytest.raises(MappingError) as error:
        MappingProvenance("private-invalid-prefix/24", (), "evidence-1")
    assert error.value.__context__ is None


def test_mutable_exclusions_are_rejected() -> None:
    """A caller cannot change the recorded exclusion set after construction."""
    with pytest.raises(MappingError):
        MappingProvenance("198.51.100.0/24", ["198.51.100.0/25"], "evidence-1")


def test_mapping_hides_address_and_evidence_values_in_representation() -> None:
    """A representation does not disclose the supplied configuration."""
    provenance = MappingProvenance("198.51.100.0/24", ("198.51.100.128/25",), "private-evidence")
    mapping = AddressMapping("192.0.2.0/25", "198.51.100.0/25", "private-vrf", provenance)
    for value in ("192.0.2", "198.51.100", "private-evidence", "private-vrf"):
        assert value not in repr(mapping)
        assert value not in repr(provenance)


def test_mixed_family_exclusion_is_rejected() -> None:
    """An exclusion must belong to the same address family as the pool."""
    with pytest.raises(MappingError):
        MappingProvenance("198.51.100.0/24", ("2001:db8::/32",), "evidence-1")


@pytest.mark.parametrize(
    ("source", "destination", "pool"),
    [
        ("192.0.2.1/32", "198.51.100.1/32", "198.51.100.0/24"),
        ("2001:db8::1/128", "2001:db8:1::1/128", "2001:db8:1::/64"),
    ],
)
def test_host_addresses_use_explicit_prefixes(source: str, destination: str, pool: str) -> None:
    """Host-sized prefixes support IPv4 and IPv6 addresses without losing their family."""
    mapping = AddressMapping(source, destination, "lab-vrf", MappingProvenance(pool, (), "evidence-1"))
    assert mapping.destination == destination
