"""Behavioral tests for the isolated campus clone address translation primitive."""

import traceback

import pytest

from src.interfaces.campus_clone.domain.addressing.address_translation import (
    AddressTranslation,
    AddressTranslationError,
)


@pytest.fixture
def ipv4_mapping() -> AddressTranslation:
    """Map production 10.1.0.0/24 to lab 192.0.2.0/24."""
    return AddressTranslation("10.1.0.0/24", "192.0.2.0/24")


@pytest.fixture
def ipv6_mapping() -> AddressTranslation:
    """Map production 2001:db8:1::/64 to lab 2001:db8:f::/64."""
    return AddressTranslation("2001:db8:1::/64", "2001:db8:f::/64")


def test_mapping_representation_hides_source_and_destination(ipv4_mapping: AddressTranslation) -> None:
    """Keep source and destination prefixes out of automatic diagnostics."""
    text = repr(ipv4_mapping)
    assert "10.1.0.0" not in text
    assert "192.0.2.0" not in text


def test_invalid_address_does_not_expose_input_in_traceback(ipv4_mapping: AddressTranslation) -> None:
    """Keep malformed address input out of tracebacks."""
    address = "sensitive-invalid-address"
    with pytest.raises(AddressTranslationError) as exc:
        ipv4_mapping.translate_address(address)
    assert address not in "".join(traceback.format_exception(exc.value))
    assert exc.value.__context__ is None


def test_invalid_prefix_does_not_retain_private_exception_context() -> None:
    """Keep malformed prefix input out of the retained exception context."""
    with pytest.raises(AddressTranslationError) as error:
        AddressTranslation("private-invalid-prefix/24", "192.0.2.0/24")
    assert error.value.__context__ is None


def test_outside_address_does_not_expose_prefix_in_traceback(ipv4_mapping: AddressTranslation) -> None:
    """Keep source configuration out of translation errors."""
    address = "203.0.113.1"
    with pytest.raises(AddressTranslationError) as exc:
        ipv4_mapping.translate_address(address)
    formatted = "".join(traceback.format_exception(exc.value))
    assert address not in formatted
    assert "10.1.0.0/24" not in formatted


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("10.1.0.0", "192.0.2.0"),  # First host keeps offset zero
        ("10.1.0.1", "192.0.2.1"),  # Offset one maps to offset one
        ("10.1.0.200", "192.0.2.200"),  # Mid-range offset is preserved exactly
        ("10.1.0.255", "192.0.2.255"),  # Last host of the prefix maps to the last lab host
    ],
)
def test_ipv4_address_keeps_host_offset(ipv4_mapping: AddressTranslation, address: str, expected: str) -> None:
    """An IPv4 address keeps its host offset in the lab prefix."""
    assert ipv4_mapping.translate_address(address) == expected


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("2001:db8:1::", "2001:db8:f::"),  # First address keeps offset zero
        ("2001:db8:1::abcd", "2001:db8:f::abcd"),  # Host offset survives unchanged
        ("2001:db8:1:0:ffff:ffff:ffff:ffff", "2001:db8:f:0:ffff:ffff:ffff:ffff"),  # Last address of the /64
    ],
)
def test_ipv6_address_keeps_host_offset(ipv6_mapping: AddressTranslation, address: str, expected: str) -> None:
    """An IPv6 address keeps its host offset in the lab prefix."""
    assert ipv6_mapping.translate_address(address) == expected


@pytest.mark.parametrize(
    ("subnet", "expected"),
    [
        ("10.1.0.0/24", "192.0.2.0/24"),  # Whole source prefix maps to whole destination prefix
        ("10.1.0.128/25", "192.0.2.128/25"),  # Upper half keeps its length and offset
        ("10.1.0.4/30", "192.0.2.4/30"),  # Small subnet keeps its /30 length
        ("10.1.0.1/32", "192.0.2.1/32"),  # Single host network keeps /32
    ],
)
def test_ipv4_subnet_keeps_length_and_offset(ipv4_mapping: AddressTranslation, subnet: str, expected: str) -> None:
    """An IPv4 subnet inside the source prefix keeps its prefix length."""
    assert ipv4_mapping.translate_subnet(subnet) == expected


def test_ipv6_subnet_keeps_length_and_offset(ipv6_mapping: AddressTranslation) -> None:
    """An IPv6 subnet inside the source prefix keeps its prefix length."""
    assert ipv6_mapping.translate_subnet("2001:db8:1:0:8000::/65") == "2001:db8:f:0:8000::/65"


@pytest.mark.parametrize(
    "address",
    [
        "10.2.0.1",  # Neighbouring network outside the source prefix
        "10.0.255.255",  # Address just below the source prefix
        "11.1.0.0",  # Address just above the source prefix
        "192.0.2.1",  # Lab address is not a source address
    ],
)
def test_ipv4_address_outside_source_is_rejected(ipv4_mapping: AddressTranslation, address: str) -> None:
    """An IPv4 address outside the source prefix raises an error."""
    with pytest.raises(AddressTranslationError, match="outside source prefix"):
        ipv4_mapping.translate_address(address)


def test_disjoint_subnet_is_rejected(ipv4_mapping: AddressTranslation) -> None:
    """A subnet of the same size next to the source prefix raises an error."""
    with pytest.raises(AddressTranslationError, match="outside source prefix"):
        ipv4_mapping.translate_subnet("10.1.1.0/25")


def test_subnet_larger_than_source_is_rejected(ipv4_mapping: AddressTranslation) -> None:
    """A subnet with a shorter prefix than the source raises an error."""
    with pytest.raises(AddressTranslationError, match="larger than source prefix"):
        ipv4_mapping.translate_subnet("10.1.0.0/16")


@pytest.mark.parametrize(
    ("source", "destination"),
    [
        ("10.1.0.0/24", "2001:db8:f::/24"),  # Cross-family mapping
        ("10.1.0.0/24", "192.0.2.0/25"),  # Prefix length mismatch
        ("10.1.0.0/24", "192.0.2.0/23"),  # Destination size differs
    ],
)
def test_invalid_mapping_is_rejected(source: str, destination: str) -> None:
    """A mapping with a version or size mismatch raises an error."""
    with pytest.raises(AddressTranslationError):
        AddressTranslation(source, destination)


@pytest.mark.parametrize(
    "text",
    [
        "10.1.0.1/24",  # Host bits set under the prefix
        "10.1.0.0/255.255.255.0",  # Dotted mask is not canonical
        "2001:DB8:1::/64",  # Uppercase hex is not canonical
        "10.1.0.0/33",  # Prefix length out of range
        "fe80::/10%eth0",  # Scoped IPv6 network
        "not-a-network",  # Malformed text
    ],
)
def test_malformed_or_noncanonical_network_is_rejected(text: str) -> None:
    """A malformed, noncanonical, host-bit, or scoped network raises an error."""
    with pytest.raises(AddressTranslationError):
        AddressTranslation(text, "192.0.2.0/24")


@pytest.mark.parametrize(
    "address",
    [
        "10.1.0.01",  # Leading zero is not canonical
        "fe80::1%eth0",  # Scoped IPv6 address
        "2001:DB8:1::1",  # Uppercase hex is not canonical
        "10.1.0",  # Malformed text
        2886729729,  # Non-text input
    ],
)
def test_malformed_or_scoped_address_is_rejected(ipv4_mapping: AddressTranslation, address: object) -> None:
    """A malformed, noncanonical, scoped, or non-text address raises an error."""
    with pytest.raises(AddressTranslationError):
        ipv4_mapping.translate_address(address)  # type: ignore[arg-type]


def test_address_of_other_ip_version_is_rejected(ipv4_mapping: AddressTranslation) -> None:
    """An IPv6 address sent to an IPv4 mapping raises an error."""
    with pytest.raises(AddressTranslationError, match="does not match the mapping IP version"):
        ipv4_mapping.translate_address("2001:db8:1::1")


def test_subnet_of_other_ip_version_is_rejected(ipv4_mapping: AddressTranslation) -> None:
    """An IPv6 subnet sent to an IPv4 mapping raises an error."""
    with pytest.raises(AddressTranslationError, match="does not match the mapping IP version"):
        ipv4_mapping.translate_subnet("2001:db8:1::/64")


def test_mapping_is_immutable(ipv4_mapping: AddressTranslation) -> None:
    """A mapping cannot change after validation."""
    with pytest.raises(AttributeError):
        ipv4_mapping.source_prefix = ipv4_mapping.destination_prefix  # type: ignore[misc]
