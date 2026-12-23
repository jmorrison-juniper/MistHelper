"""Behavior tests for deterministic lab address candidate allocation."""

import ipaddress
import logging
import traceback

import pytest

from src.interfaces.campus_clone.planning.addressing.rules import (
    MAX_PROTECTED_PREFIXES,
    AddressPlanningError,
    AddressPoolExhaustedError,
)
from src.interfaces.campus_clone.planning.addressing.schemas import LabAddressRequest, ProtectedPrefix
from src.interfaces.campus_clone.planning.composition import AddressPlanningComposition

ALLOCATOR = AddressPlanningComposition.allocator()  # Allocator wired with the default collaborators

LAB = "lab-org"  # Collision domain that the planned lab prefixes live in
OTHER = "other-org"  # A different routing scope that must never block LAB


def _protected(cidr: str, domain: str = LAB) -> ProtectedPrefix:
    """Build one protected prefix in the given collision domain."""
    return ProtectedPrefix(cidr=cidr, collision_domain=domain)


def _plan(source: str, pool: str, protected: list[ProtectedPrefix], domain: str = LAB) -> str:
    """Return the candidate prefix text for one allocation request."""
    request = LabAddressRequest(
        source_prefix=source,
        pool_prefix=pool,
        collision_domain=domain,
        protected_prefixes=protected,
    )  # Build the validated request exactly as an operator input would
    return ALLOCATOR.allocate(request).prefix  # Run the allocator and keep the prefix text


def test_planning_record_representations_hide_configuration() -> None:
    """Keep prefixes and routing domains out of automatic diagnostics."""
    protected = _protected("198.51.100.0/25")
    request = LabAddressRequest("192.0.2.0/25", "198.51.100.0/24", LAB, (protected,))
    candidate = ALLOCATOR.allocate(request)
    for record in (protected, request, candidate):
        text = repr(record)
        assert "192.0.2." not in text
        assert "198.51.100." not in text
        assert LAB not in text


@pytest.mark.parametrize(
    ("source", "pool", "protected", "expected"),
    [
        ("192.0.2.0/26", "192.0.2.0/24", [], "192.0.2.0/26"),  # Empty inventory gives the first slot
        ("192.0.2.0/26", "192.0.2.0/24", [_protected("192.0.2.0/26")], "192.0.2.64/26"),  # Skip one blocked slot
        ("192.0.2.0/26", "192.0.2.0/24", [_protected("192.0.2.32/27")], "192.0.2.64/26"),  # Partial overlap blocks slot
        ("192.0.2.0/26", "192.0.2.0/24", [_protected("192.0.2.0/25")], "192.0.2.128/26"),  # Wide block skips two slots
        ("192.0.2.0/26", "192.0.2.0/24", [_protected("192.0.2.0/26"), _protected("192.0.2.128/25")], "192.0.2.64/26"),
        (
            "192.0.2.0/26",
            "192.0.2.0/24",
            [_protected("192.0.2.0/26"), _protected("192.0.2.64/26"), _protected("192.0.2.128/26")],
            "192.0.2.192/26",
        ),
        ("192.0.2.0/24", "192.0.2.0/24", [], "192.0.2.0/24"),  # Exact fit with nothing protected
        (
            "10.20.0.0/16",
            "10.0.0.0/8",
            [_protected("10.0.0.0/16"), _protected("10.1.0.0/16")],
            "10.2.0.0/16",
        ),  # Large IPv4 pool
    ],
)
def test_ipv4_candidate_is_lowest_free_slot(source: str, pool: str, protected: list[ProtectedPrefix], expected: str):
    """Return the lowest free IPv4 slot with the source prefix length."""
    assert _plan(source, pool, protected) == expected  # Lowest unblocked slot wins


def test_multiple_disjoint_and_overlapping_exclusions_leave_one_gap():
    """Merge disjoint and nested exclusions and find the single free /27."""
    protected = [
        _protected("192.0.2.0/27"),  # Slot 0 blocked
        _protected("192.0.2.16/28"),  # Nested inside slot 0, no extra effect
        _protected("192.0.2.20/30"),  # Nested again, still no extra effect
        _protected("192.0.2.64/26"),  # Blocks slots 2 and 3
        _protected("192.0.2.200/29"),  # Disjoint block after the gap
    ]
    assert _plan("192.0.2.0/27", "192.0.2.0/24", protected) == "192.0.2.32/27"  # Slot 1 is the only gap


def test_exclusions_that_cover_every_slot_are_exhausted():
    """Reject a pool where disjoint exclusions together cover every /26 slot."""
    protected = [_protected("192.0.2.0/25"), _protected("192.0.2.128/26"), _protected("192.0.2.192/26")]
    with pytest.raises(AddressPoolExhaustedError):  # Union of exclusions covers the whole pool
        _plan("192.0.2.0/26", "192.0.2.0/24", protected)


def test_protected_prefix_outside_pool_does_not_block():
    """Ignore protected prefixes that lie outside the destination pool."""
    protected = [_protected("10.0.0.0/8"), _protected("198.51.100.0/24")]  # Neither overlaps the pool
    assert _plan("192.0.2.0/26", "192.0.2.0/24", protected) == "192.0.2.0/26"  # Pool slot stays free


def test_exact_fit_blocked_by_overlap_is_exhausted():
    """Reject an exact-fit pool when one protected prefix overlaps it."""
    with pytest.raises(
        AddressPoolExhaustedError, match="has no free candidate of the requested prefix length"
    ):  # Exact fit has one slot
        _plan("192.0.2.0/24", "192.0.2.0/24", [_protected("192.0.2.128/25")])


def test_wholly_blocked_pool_is_exhausted():
    """Reject a pool that one protected prefix covers entirely."""
    with pytest.raises(AddressPoolExhaustedError, match="has no free"):  # Every slot is covered
        _plan("192.0.2.0/26", "192.0.2.0/24", [_protected("192.0.2.0/24")])


def test_protected_prefix_larger_than_pool_blocks_every_slot():
    """Treat a protected supernet as blocking every slot inside the pool."""
    with pytest.raises(AddressPoolExhaustedError):  # 192.0.0.0/16 contains the whole pool
        _plan("192.0.2.0/26", "192.0.2.0/24", [_protected("192.0.0.0/16")])


def test_collision_domain_isolates_protected_prefixes():
    """Block only the protected prefixes that share the request collision domain."""
    protected = [_protected("192.0.2.0/26", domain=OTHER)]  # Same prefix, different routing scope
    assert _plan("192.0.2.0/26", "192.0.2.0/24", protected) == "192.0.2.0/26"  # Other scope does not block
    same_scope = [_protected("192.0.2.0/26", domain=LAB)]  # Same prefix, same routing scope
    assert _plan("192.0.2.0/26", "192.0.2.0/24", same_scope) == "192.0.2.64/26"  # Same scope does block


def test_planning_is_deterministic_for_identical_input():
    """Return the same candidate for the same request on every call."""
    protected = [_protected("192.0.2.0/26"), _protected("192.0.2.128/26")]
    first = _plan("192.0.2.0/26", "192.0.2.0/24", protected)  # First planning call
    second = _plan("192.0.2.0/26", "192.0.2.0/24", protected)  # Second planning call with the same input
    assert first == second == "192.0.2.64/26"  # Same answer both times


def test_ipv6_candidate_uses_integer_slots_in_pool():
    """Return the first free IPv6 slot with the source prefix length."""
    protected = [_protected("2001:db8:f::/72")]  # Block slot zero of the /64 pool
    assert _plan("2001:db8:f::/72", "2001:db8:f::/64", protected) == "2001:db8:f:0:100::/72"  # Slot one


def test_ipv6_exclusion_in_other_family_is_ignored():
    """Do not let an IPv4 protected prefix block an IPv6 pool."""
    protected = [_protected("10.0.0.0/8")]  # Different family, same collision domain
    assert _plan("2001:db8:f::/72", "2001:db8:f::/64", protected) == "2001:db8:f::/72"  # IPv6 slot stays free


def test_ipv4_exclusion_in_other_family_is_ignored_for_ipv4_pool():
    """Do not let an IPv6 protected prefix block an IPv4 pool."""
    protected = [_protected("2001:db8::/32")]  # Different family, same collision domain
    assert _plan("192.0.2.0/26", "192.0.2.0/24", protected) == "192.0.2.0/26"  # IPv4 slot stays free


def test_large_ipv6_pool_is_resolved_without_enumeration():
    """Resolve a pool with 2**32 candidate slots from interval arithmetic alone."""
    protected = [_protected("2001:db8::/64"), _protected("2001:db8:0:1::/64")]  # Two blocked slots
    assert _plan("2001:db8::/64", "2001:db8::/32", protected) == "2001:db8:0:2::/64"  # Third slot is free


def test_full_ipv6_space_with_single_host_source():
    """Resolve a /128 candidate inside ::/0 after the lower half is protected."""
    protected = [_protected("::/1")]  # Block the lower half of the whole IPv6 space
    assert _plan("::1/128", "::/0", protected) == "8000::/128"  # First address of the upper half


def test_ipv6_full_pool_is_exhausted_by_one_supernet():
    """Reject an IPv6 pool that a single protected supernet covers."""
    with pytest.raises(AddressPoolExhaustedError):  # ::/0 covers every candidate
        _plan("2001:db8::/64", "2001:db8::/32", [_protected("::/0")])


def test_candidate_result_carries_request_context():
    """Return the source, pool, and domain with the chosen prefix."""
    request = LabAddressRequest("192.0.2.0/26", "192.0.2.0/24", LAB, [])  # Build a request with no inventory
    candidate = ALLOCATOR.allocate(request)  # Run the allocator once
    assert (candidate.source_prefix, candidate.pool_prefix, candidate.collision_domain) == (  # Check each field
        "192.0.2.0/26",
        "192.0.2.0/24",
        LAB,
    )


def test_candidate_has_source_prefix_length_and_lies_in_pool():
    """Return a candidate whose length matches the source and whose address lies in the pool."""
    candidate = _plan("2001:db8:f::/72", "2001:db8:f::/64", [_protected("2001:db8:f::/72")])  # Force slot one
    network = ipaddress.ip_network(candidate)  # Parse the returned text as a network
    assert network.prefixlen == 72  # Same length as the source
    assert network.subnet_of(ipaddress.ip_network("2001:db8:f::/64"))  # Inside the destination pool


@pytest.mark.parametrize(
    ("source", "pool", "protected"),
    [
        ("192.0.2.0/30", "192.0.2.0/28", [_protected("192.0.2.0/29")]),  # Half blocked
        ("192.0.2.0/30", "192.0.2.0/28", [_protected("192.0.2.4/30"), _protected("192.0.2.12/30")]),  # Scattered holes
        ("192.0.2.0/30", "192.0.2.0/28", [_protected("192.0.2.0/28")]),  # Wholly blocked
        ("192.0.2.0/30", "192.0.2.0/28", []),  # Nothing blocked
    ],
)
def test_matches_brute_force_reference(source: str, pool: str, protected: list[ProtectedPrefix]):
    """Agree with a brute-force scan over every aligned subnet of a small pool."""
    pool_network = ipaddress.ip_network(pool)  # Parse the small pool for the reference scan
    source_length = ipaddress.ip_network(source).prefixlen  # Read the source prefix length
    expected: str | None = None  # No reference answer until a free subnet is found
    for subnet in pool_network.subnets(new_prefix=source_length):  # Scan in address order
        if not any(subnet.overlaps(ipaddress.ip_network(item.cidr)) for item in protected):  # Parse immutable CIDR text
            expected = str(subnet)  # Record the first free subnet
            break
    if expected is None:  # Brute force found no free subnet, so the allocator must refuse
        with pytest.raises(AddressPoolExhaustedError):  # Verify the exhaustion path too
            _plan(source, pool, protected)
    else:
        assert _plan(source, pool, protected) == expected  # Allocator agrees with the reference


@pytest.mark.parametrize(
    ("source", "pool", "protected", "message"),
    [
        ("192.0.2.1/24", "192.0.2.0/24", [], "not a valid CIDR"),  # Host bits set in the source
        ("192.0.2.0", "192.0.2.0/24", [], "must include a prefix length"),  # Bare address without a length
        ("192.0.2.00/26", "192.0.2.0/24", [], "not a valid CIDR"),  # Leading zero in an IPv4 octet
        ("2001:DB8::/64", "2001:db8::/32", [], "not canonical"),  # Uppercase IPv6 spelling
        ("fe80::1%eth0/64", "2001:db8::/32", [], "must not carry an IPv6 scope"),  # Scoped IPv6 source
        ("192.0.2.0/26", "10.0.0.0/33", [], "not a valid CIDR"),  # Prefix length beyond IPv4 range
        ("192.0.2.0/26", "2001:db8::/32", [], "same IP family"),  # IPv4 source, IPv6 pool
        ("192.0.0.0/16", "192.0.2.0/24", [], "source prefix is larger than the pool"),  # Source wider than the pool
    ],
)
def test_invalid_request_is_rejected(source: str, pool: str, protected: list[ProtectedPrefix], message: str):
    """Reject malformed or unusable request data with a clear message."""
    with pytest.raises(AddressPlanningError, match=message):  # Each bad input has one reason
        _plan(source, pool, protected)


@pytest.mark.parametrize("bad_value", [None, 24, ["192.0.2.0/24"], b"192.0.2.0/24"])
def test_non_text_source_is_rejected(bad_value: object):
    """Reject a source prefix that is not text."""
    with pytest.raises(AddressPlanningError, match="must be text"):  # Type check runs before parsing
        LabAddressRequest(bad_value, "192.0.2.0/24", LAB, [])  # type: ignore[arg-type]  # Deliberate bad type


@pytest.mark.parametrize("bad_inventory", [None, "192.0.2.0/26", {"192.0.2.0/26": LAB}, iter([])])
def test_missing_or_non_list_inventory_is_rejected(bad_inventory: object):
    """Refuse to treat missing or non-list protected inventory as empty."""
    with pytest.raises(AddressPlanningError, match="explicit list or tuple"):  # No implicit empty inventory
        LabAddressRequest("192.0.2.0/26", "192.0.2.0/24", LAB, bad_inventory)  # type: ignore[arg-type]  # Deliberate bad type


def test_inventory_items_must_be_protected_prefix_values():
    """Reject raw strings in the protected inventory."""
    with pytest.raises(AddressPlanningError, match="ProtectedPrefix values"):  # Raw text is not validated data
        LabAddressRequest("192.0.2.0/26", "192.0.2.0/24", LAB, ["192.0.2.0/26"])  # type: ignore[list-item]  # Deliberate


def test_inventory_size_is_bounded():
    """Refuse an inventory larger than the planning limit before sorting it."""
    oversized = [_protected("10.0.0.0/32")] * (MAX_PROTECTED_PREFIXES + 1)  # One item over the limit
    with pytest.raises(AddressPlanningError, match="exceeds"):  # Fail before any planning work
        LabAddressRequest("192.0.2.0/26", "192.0.2.0/24", LAB, oversized)


@pytest.mark.parametrize(
    ("cidr", "message"),
    [
        ("10.0.0.1/8", "not a valid CIDR"),  # Host bits in a protected prefix
        ("10.0.0.0", "must include a prefix length"),  # Bare protected address
        ("2001:DB8::/32", "not canonical"),  # Uppercase protected IPv6
        (None, "must be text"),  # Missing protected value
    ],
)
def test_invalid_protected_prefix_is_rejected(cidr: object, message: str):
    """Reject malformed protected prefixes when the value is built."""
    with pytest.raises(AddressPlanningError, match=message):  # Protected data is validated at creation
        ProtectedPrefix(cidr=cidr, collision_domain=LAB)  # type: ignore[arg-type]  # Deliberate bad type


@pytest.mark.parametrize(
    ("domain", "message"),
    [
        ("", "nonblank"),  # Empty domain key
        ("   ", "nonblank"),  # Whitespace-only domain key
        (" lab-org", "surrounding spaces"),  # Leading space changes the routing key
        ("lab-org ", "surrounding spaces"),  # Trailing space changes the routing key
        ("lab\x00org", "printable"),  # Control character in the domain key
        (None, "nonblank"),  # Non-text domain key
    ],
)
def test_invalid_collision_domain_is_rejected(domain: object, message: str):
    """Reject a collision domain key that is not exact printable text."""
    with pytest.raises(AddressPlanningError, match=message):  # Domain key must be exact
        LabAddressRequest("192.0.2.0/26", "192.0.2.0/24", domain, [])  # type: ignore[arg-type]  # Deliberate bad type


def test_request_is_frozen_after_validation():
    """Keep the validated request immutable so a later caller cannot change the inventory."""
    request = LabAddressRequest("192.0.2.0/26", "192.0.2.0/24", LAB, [])  # Validated request with no inventory
    with pytest.raises(AttributeError):  # Frozen dataclasses refuse new assignment
        request.pool_prefix = "10.0.0.0/8"  # type: ignore[misc]  # Deliberate mutation attempt


def test_log_lines_omit_prefixes_and_domain(caplog: pytest.LogCaptureFixture):
    """Log only counts and status, never source, pool, or routing domain values."""
    domain = "sensitive-domain-7f3a"  # Unique marker that must never reach a log line
    with caplog.at_level(logging.DEBUG):  # Capture every planner log line
        _plan("192.0.2.0/26", "198.51.100.0/24", [_protected("198.51.100.0/26", domain=domain)], domain=domain)
    assert "Planning lab candidate from 1 protected prefixes" in caplog.text  # Count-only info line
    assert "Planned lab candidate from slot 1 of 4" in caplog.text  # Slot numbers only in debug line
    assert "Allocated one lab candidate of the requested prefix length" in caplog.text  # Value-free result line
    for sensitive in ("192.0.2.0/26", "198.51.100.0/24", "198.51.100.0/26", domain):
        assert sensitive not in caplog.text  # No configuration value leaks into logs


def test_mutated_pool_text_is_rebuilt_not_cached():
    """Plan against the pool text that exists at allocation time, not an earlier object."""
    request = LabAddressRequest("192.0.2.0/26", "192.0.2.0/24", LAB, [])  # Build a valid request first
    object.__setattr__(request, "pool_prefix", "10.0.0.0/8")  # Simulate a changed pool after validation
    assert ALLOCATOR.allocate(request).prefix == "10.0.0.0/26"  # Result follows the new pool text


def test_mutated_protected_text_is_rebuilt_not_cached():
    """Block with the protected text that exists at allocation time, not an earlier network."""
    protected = _protected("192.0.2.0/26")  # Valid protected prefix that would block slot zero
    object.__setattr__(protected, "cidr", "192.0.2.64/26")  # Simulate a changed protected prefix
    assert _plan("192.0.2.0/26", "192.0.2.0/24", [protected]) == "192.0.2.0/26"  # Slot zero is now free


def test_invalid_mutated_pool_text_fails_closed():
    """Reject a pool that became malformed after validation."""
    request = LabAddressRequest("192.0.2.0/26", "192.0.2.0/24", LAB, [])  # Build a valid request first
    object.__setattr__(request, "pool_prefix", "192.0.2.1/24")  # Host bits make the pool invalid
    with pytest.raises(AddressPlanningError, match="not a valid CIDR"):  # Fail closed before planning
        ALLOCATOR.allocate(request)


def test_caller_list_mutation_does_not_change_request():
    """Keep the inventory fixed after the request is built from a caller list."""
    inventory = [_protected("192.0.2.0/26")]  # Caller-owned list that blocks slot zero
    request = LabAddressRequest("192.0.2.0/26", "192.0.2.0/24", LAB, inventory)  # Snapshot the inventory
    inventory.clear()  # Caller empties its own list after validation
    assert ALLOCATOR.allocate(request).prefix == "192.0.2.64/26"  # Snapshot still blocks slot zero


@pytest.mark.parametrize("bad_request", [None, "192.0.2.0/26", {"source_prefix": "192.0.2.0/26"}])
def test_non_request_object_is_rejected(bad_request: object):
    """Reject any allocation input that is not a validated LabAddressRequest."""
    with pytest.raises(AddressPlanningError, match="must be a LabAddressRequest"):  # Type gate before planning
        ALLOCATOR.allocate(bad_request)


SENSITIVE_DOMAIN = "tenant-secret-domain-9d2"  # Unique marker for routing domains in rendered errors


def _assert_redacted(error: BaseException, sensitive_values: tuple[str, ...]) -> None:
    """Render the error as a log handler would, then confirm no sensitive value or chain appears."""
    rendered = "".join(traceback.format_exception(error)) + str(error)  # Message plus full traceback text
    for value in sensitive_values:
        assert value not in rendered  # The configuration value must not reach a log
    assert error.__cause__ is None  # No chained parser exception may carry the input
    assert error.__context__ is None  # No implicit context may carry the input either


@pytest.mark.parametrize(
    ("source", "pool", "sensitive"),
    [
        ("192.0.2.1/24", "198.51.100.0/24", ("192.0.2.1",)),  # Host bits in the source
        ("192.0.2.0", "198.51.100.0/24", ("192.0.2.0",)),  # Bare source address
        ("2001:DB8:9::/64", "2001:db8:9::/48", ("2001:DB8:9",)),  # Noncanonical IPv6 source
        ("fe80::1%eth0/64", "2001:db8:9::/48", ("fe80::1%eth0", "eth0")),  # Scoped IPv6 source
        ("10.9.0.0/24", "10.9.8.0/33", ("10.9.8.0/33",)),  # Invalid pool length
    ],
)
def test_request_validation_errors_do_not_expose_values(source: str, pool: str, sensitive: tuple[str, ...]):
    """Keep malformed source and pool text out of rendered request errors."""
    with pytest.raises(AddressPlanningError) as caught:  # Capture the validation failure
        LabAddressRequest(source, pool, SENSITIVE_DOMAIN, [])
    _assert_redacted(caught.value, sensitive + (SENSITIVE_DOMAIN,))


@pytest.mark.parametrize(
    ("source", "pool", "protected_cidrs", "sensitive"),
    [
        ("10.9.0.0/16", "10.9.8.0/24", (), ("10.9.0.0/16", "10.9.8.0/24")),  # Source wider than pool
        ("10.9.8.0/26", "198.51.100.0/24", ("198.51.100.0/24",), ("198.51.100.0/24",)),  # Wholly blocked pool
        ("10.9.0.0/24", "2001:db8:9::/64", (), ("10.9.0.0/24", "2001:db8:9::/64")),  # Mixed IP families
    ],
)
def test_allocation_errors_do_not_expose_values(
    source: str, pool: str, protected_cidrs: tuple[str, ...], sensitive: tuple[str, ...]
):
    """Keep prefixes and the routing domain out of rendered allocation errors."""
    inventory = [ProtectedPrefix(cidr=cidr, collision_domain=SENSITIVE_DOMAIN) for cidr in protected_cidrs]
    request = LabAddressRequest(source, pool, SENSITIVE_DOMAIN, inventory)  # Valid request that fails in planning
    with pytest.raises(AddressPlanningError) as caught:  # Capture the planning failure
        ALLOCATOR.allocate(request)
    _assert_redacted(caught.value, sensitive + (SENSITIVE_DOMAIN,))


def test_protected_prefix_errors_do_not_expose_values():
    """Keep a malformed protected prefix and its domain out of rendered errors."""
    bad_cidr = "10.9.8.1/24"  # Host bits make this protected prefix invalid
    with pytest.raises(AddressPlanningError) as caught:  # Capture the construction failure
        ProtectedPrefix(bad_cidr, SENSITIVE_DOMAIN)
    _assert_redacted(caught.value, (bad_cidr, "10.9.8.1", SENSITIVE_DOMAIN))


def test_mutated_pool_error_does_not_expose_value():
    """Keep a pool that became malformed after validation out of the rendered error."""
    request = LabAddressRequest("192.0.2.0/26", "192.0.2.0/24", SENSITIVE_DOMAIN, [])  # Valid before mutation
    mutated_pool = "192.0.2.1/24"  # Host bits make the mutated pool invalid
    object.__setattr__(request, "pool_prefix", mutated_pool)  # Simulate a change after validation
    with pytest.raises(AddressPlanningError) as caught:  # Capture the rebuild failure
        ALLOCATOR.allocate(request)
    _assert_redacted(caught.value, (mutated_pool, "192.0.2.1", SENSITIVE_DOMAIN))
