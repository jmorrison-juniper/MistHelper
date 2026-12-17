"""Behavior tests for canonical CIDR parsing and overlap detection."""

import traceback
from typing import cast

import pytest

from src.interfaces.campus_clone.domain.addressing.address import (
    AddressBlock,
    AddressOverlapValidator,
    AddressValidationError,
)

LAB = "lab-org"
PROD = "prod-org"


def block(cidr: str, domain: str = LAB) -> AddressBlock:
    """Build a block for a test case."""
    return AddressBlock(cidr, domain)


@pytest.mark.parametrize("cidr", ["10.0.0.0/8", "192.168.1.0/24", "2001:db8::/32", "fd00::/64"])
def test_parse_accepts_canonical_cidr(cidr: str) -> None:
    parsed = block(cidr)
    assert parsed.cidr == cidr
    assert parsed.collision_domain == LAB


def test_block_and_finding_representations_hide_configuration() -> None:
    """Keep address values and routing domains out of automatic diagnostics."""
    first = block("192.0.2.0/24")
    second = block("192.0.2.0/25")
    finding = AddressOverlapValidator().find_overlaps((first, second))[0]
    for record in (first, finding):
        assert "192.0.2." not in repr(record)
        assert LAB not in repr(record)


@pytest.mark.parametrize(
    "cidr",
    [
        "10.0.0.1/24",  # host bits set
        "10.0.0.1",  # no prefix length
        "10.0.0.0/08",  # leading zero prefix
        "2001:DB8::/32",  # uppercase IPv6
        " 10.0.0.0/8",  # surrounding space
        "10.0.0.0/33",  # prefix out of range
        "not-an-address/24",
        "",
    ],
)
def test_parse_rejects_malformed_or_noncanonical_cidr(cidr: str) -> None:
    with pytest.raises(AddressValidationError):
        block(cidr)


@pytest.mark.parametrize("cidr", [None, 8, ["10.0.0.0/8"]])
def test_parse_rejects_non_text_cidr(cidr: object) -> None:
    with pytest.raises(AddressValidationError):
        AddressBlock(cast(str, cidr), LAB)


@pytest.mark.parametrize("domain", ["", "   ", " lab-org", "lab-org ", "lab\norg"])
def test_parse_rejects_blank_or_padded_collision_domain(domain: str) -> None:
    with pytest.raises(AddressValidationError):
        block("10.0.0.0/8", domain)


def test_containing_blocks_in_same_domain_overlap() -> None:
    findings = AddressOverlapValidator().find_overlaps([block("10.0.0.0/8"), block("10.1.0.0/16")])
    assert [(item.first.cidr, item.second.cidr) for item in findings] == [("10.0.0.0/8", "10.1.0.0/16")]


def test_adjacent_blocks_do_not_overlap() -> None:
    batch = [block("10.0.0.0/24"), block("10.0.1.0/24")]
    assert AddressOverlapValidator().find_overlaps(batch) == ()


def test_duplicate_block_in_batch_is_reported() -> None:
    findings = AddressOverlapValidator().find_overlaps([block("172.16.0.0/16"), block("172.16.0.0/16")])
    assert len(findings) == 1


def test_same_cidr_in_different_domains_does_not_conflict() -> None:
    batch = [block("10.0.0.0/8", LAB), block("10.0.0.0/8", PROD)]
    assert AddressOverlapValidator().find_overlaps(batch) == ()


def test_ipv4_and_ipv6_never_overlap_in_same_domain() -> None:
    batch = [block("0.0.0.0/0"), block("::/0")]
    assert AddressOverlapValidator().find_overlaps(batch) == ()


def test_batch_reports_every_overlapping_pair_in_batch_order() -> None:
    batch = [block("10.0.0.0/16"), block("192.168.0.0/24"), block("10.0.5.0/24"), block("10.0.0.0/8")]
    pairs = [(item.first.cidr, item.second.cidr) for item in AddressOverlapValidator().find_overlaps(batch)]
    assert pairs == [
        ("10.0.0.0/16", "10.0.5.0/24"),
        ("10.0.0.0/16", "10.0.0.0/8"),
        ("10.0.5.0/24", "10.0.0.0/8"),
    ]


def test_require_disjoint_passes_for_disjoint_batch() -> None:
    assert AddressOverlapValidator().require_disjoint([block("10.0.0.0/24"), block("2001:db8::/64")]) is None


def test_require_disjoint_raises_without_exposing_prefixes() -> None:
    blocks = [block("10.0.0.0/8"), block("10.1.0.0/16")]
    with pytest.raises(AddressValidationError, match="Address blocks overlap") as exc:
        AddressOverlapValidator().require_disjoint(blocks)
    formatted = "".join(traceback.format_exception(exc.value))
    assert "10.0.0.0/8" not in formatted
    assert "10.1.0.0/16" not in formatted
    assert LAB not in formatted


def test_malformed_cidr_does_not_expose_input_in_traceback() -> None:
    cidr = "sensitive-invalid-cidr/24"
    with pytest.raises(AddressValidationError) as exc:
        block(cidr)
    assert "sensitive-invalid-cidr" not in "".join(traceback.format_exception(exc.value))
    assert exc.value.__context__ is None


def test_find_overlaps_rejects_items_that_are_not_address_blocks() -> None:
    with pytest.raises(AddressValidationError):
        AddressOverlapValidator().find_overlaps(cast(list[AddressBlock], ["10.0.0.0/8"]))


def test_require_disjoint_rejects_items_that_are_not_address_blocks() -> None:
    """Reject an invalid batch before the disjoint check."""
    with pytest.raises(AddressValidationError, match="AddressBlock"):
        AddressOverlapValidator().require_disjoint(cast(list[AddressBlock], ["10.0.0.0/8"]))


def test_require_disjoint_checks_sorted_nested_blocks() -> None:
    """Reject nested blocks even when input order differs from address order."""
    batch = [block("10.2.0.0/16"), block("10.0.0.0/8"), block("10.1.0.0/16")]
    with pytest.raises(AddressValidationError, match="overlap"):
        AddressOverlapValidator().require_disjoint(batch)


@pytest.mark.parametrize(
    "batch",
    [
        [],
        [block("10.0.0.0/8"), block("10.0.0.0/8", PROD)],
        [block("0.0.0.0/0"), block("::/0")],
        [block("10.0.0.0/16"), block("10.0.1.0/24")],
        [block("2001:db8::/32"), block("2001:db8:1::/48")],
        [block("10.0.0.0/24"), block("10.0.0.0/24")],
    ],
)
def test_disjoint_decision_matches_all_pairs(batch: list[AddressBlock]) -> None:
    """Keep the disjoint decision consistent with the complete overlap report."""
    validator = AddressOverlapValidator()
    if validator.find_overlaps(batch):
        with pytest.raises(AddressValidationError, match="overlap"):
            validator.require_disjoint(batch)
    else:
        assert validator.require_disjoint(batch) is None
