"""Exercise the shared lab preview without a cloud account or a production inventory."""

import logging

import pytest

from src.interfaces.campus_clone.planning.addressing.placement.preview import LabPreview, PreviewError


def test_two_router_offsets_and_protected_routes(caplog: pytest.LogCaptureFixture) -> None:
    """Keep both router offsets and exclude management, source, and earlier allocations."""
    caplog.set_level(logging.DEBUG)
    preview = LabPreview.build(
        "10.0.1.0/24,10.0.2.0/24", "10.0.0.0/21", "10.0.0.0/25,10.0.4.128/25", "10.0.2.7,10.0.1.9"
    )
    assert preview.prefixes == (("10.0.1.0/24", "10.0.3.0/24"), ("10.0.2.0/24", "10.0.5.0/24"))
    assert preview.hosts == (("10.0.2.7", "10.0.5.7"), ("10.0.1.9", "10.0.3.9"))
    assert "10.0." not in repr(preview) + caplog.text


def test_ipv6_keeps_the_router_offset() -> None:
    """Protect a full IPv6 allocation before choosing the next prefix."""
    preview = LabPreview.build("2001:db8:1::/64", "2001:db8:2::/63", "2001:db8:2::/64", "2001:db8:1::a")
    assert preview.hosts == (("2001:db8:1::a", "2001:db8:2:1::a"),)


@pytest.mark.parametrize(
    ("sources", "protected", "hosts"),
    [
        ("10.1.0.0/24", "", ""),
        ("10.1.0.0/24", "192.0.2.0/24,", ""),
        ("10.1.0.0/24", "2001:db8::/64", ""),
        ("10.1.0.0/24,10.1.0.0/25", "192.0.2.0/24", ""),
        ("10.1.0.0/24,10.2.0.0/24", "192.0.2.0/24", ""),
        ("10.1.0.0/24", "192.0.2.0/24", "10.1.0.1,10.3.0.1"),
        ("10.1.0.0/24", "192.0.2.0/24", "10.1.0.1," * 128 + "10.1.0.2"),
        ("10.1.0.0/24", "192.0.2.0/24", "private-value"),
    ],
)
def test_no_partial_result_or_private_error(sources: str, protected: str, hosts: str) -> None:
    """Reject invalid inventory, exhausted pools, and untranslatable hosts as one request."""
    with pytest.raises(PreviewError) as caught:
        LabPreview.build(sources, "192.0.2.0/23", protected, hosts)
    assert "private-value" not in str(caught.value)
    assert caught.value.__context__ is None
