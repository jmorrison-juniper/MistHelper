"""Verify bounded read-only network inventory and blocked-record reporting."""

from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
import requests

from src.interfaces.campus_clone.discovery.inventory_pages.resources.network import (
    NetworkInventory,
    NetworkInventoryError,
)
from src.interfaces.campus_clone.discovery.site.site_list.rules.paging.headers import HeaderRules
from src.interfaces.campus_clone.domain.addressing.address_translation import AddressTranslation
from src.interfaces.campus_clone.planning.composition import NetworkDependencyComposition
from src.interfaces.campus_clone.planning.routing.network import NetworkFields, NetworkPreviewPlanner
from src.interfaces.campus_clone.planning.routing.network_source import NetworkSourceProjector

ORG = "11111111-1111-4111-8111-111111111111"
FIRST = "22222222-2222-4222-8222-222222222222"
SECOND = "33333333-3333-4333-8333-333333333333"
PRIVATE = "private-network-value"


def page(records: object, total: int, number: int, size: int, status: int = 200) -> SimpleNamespace:
    """Build one simulated SDK page with its pagination evidence."""
    return SimpleNamespace(
        status_code=status,
        data=records,
        headers={"X-Page-Total": str(total), "X-Page-Limit": str(size), "X-Page-Page": str(number)},
        next="untrusted-url" if number * size < total else None,
    )


def record(identifier: str, **fields: object) -> dict[str, object]:
    """Build one organization network record."""
    return {"id": identifier, "org_id": ORG, "name": "users", **fields}


def test_reused_reader_discards_incomplete_inventory() -> None:
    """A failed second page must not leave accepted or blocked records in the next read."""
    read = Mock(
        side_effect=[
            page([record(FIRST), record(SECOND, hosts={"private": PRIVATE})], 3, 1, 2),
            page([], 3, 2, 2, status=500),
            page([record(SECOND, subnet="10.0.0.0/24")], 1, 1, 2),
        ]
    )
    projector = NetworkSourceProjector(NetworkFields.validate)
    reader = NetworkInventory(read, projector.project, HeaderRules.read_metadata)
    with pytest.raises(NetworkInventoryError, match="HTTP 500"):
        reader.discover(ORG, 2, 2, 3)
    result = reader.discover(ORG, 2, 2, 3)
    assert [item.resource_id for item in result.networks] == [SECOND]
    assert result.blocked_network_ids == () and result.page_count == 1


def test_discovery_reports_unsupported_network_and_continues() -> None:
    """Keep supported networks and explicitly report unsupported records."""
    read = Mock(
        side_effect=[
            page([record(FIRST, subnet="10.0.0.0/24")], 2, 1, 1),
            page([record(SECOND, hosts={"private": PRIVATE})], 2, 2, 1),
        ]
    )
    projector = NetworkSourceProjector(NetworkFields.validate)
    result = NetworkInventory(read, projector.project, HeaderRules.read_metadata).discover(ORG, 1, 3, 10)
    assert [item.resource_id for item in result.networks] == [FIRST]
    assert result.blocked_network_ids == (SECOND,)
    assert result.page_count == 2
    assert result.complete is False
    assert result.write_authorized is False
    assert PRIVATE not in repr(result)
    assert read.call_args_list == [call(ORG, 1, 1), call(ORG, 1, 2)]


def test_discovered_network_enters_translated_preview() -> None:
    """Translate a supported network without authorizing any destination write."""
    read = Mock(
        return_value=page(
            [record(FIRST, subnet="10.1.0.0/24", gateway="10.1.0.1", routed_for_networks=["services"])],
            1,
            1,
            1,
        )
    )
    projector = NetworkSourceProjector(NetworkFields.validate)
    inventory = NetworkInventory(read, projector.project, HeaderRules.read_metadata).discover(ORG, 1, 3, 10)
    translation = AddressTranslation("10.1.0.0/24", "192.0.2.0/24")
    preview = NetworkPreviewPlanner().preview(
        inventory.networks[0].configuration(), translation.translate_subnet, translation.translate_address
    )
    assert preview.network == {
        "name": "users",
        "subnet": "192.0.2.0/24",
        "gateway": "192.0.2.1",
        "routed_for_networks": ["services"],
    }
    assert inventory.blocked_network_ids == ()
    assert inventory.complete is False
    assert preview.write_authorized is False


def test_dependency_preview_uses_supported_records_from_paged_inventory() -> None:
    """Keep blocked inventory separate from missing references in the partial preview."""
    read = Mock(
        side_effect=[
            page([record(FIRST, routed_for_networks=["campus"])], 3, 1, 1),
            page([record(SECOND, name="campus", routed_for_networks=["services"])], 3, 2, 1),
            page([record("44444444-4444-4444-8444-444444444444", hosts={"private": PRIVATE})], 3, 3, 1),
        ]
    )
    projector = NetworkSourceProjector(NetworkFields.validate)
    inventory = NetworkInventory(read, projector.project, HeaderRules.read_metadata).discover(ORG, 1, 3, 10)
    records = tuple(network.configuration() for network in inventory.networks)
    options = {"vs_instances": {"switch": {"networks": ["users"]}}}
    preview = NetworkDependencyComposition.preview(options, records)
    assert preview.networks == ("users", "campus")
    assert preview.edges == (("users", "campus"), ("campus", "services"))
    assert preview.missing == ("services",)
    assert inventory.blocked_network_ids == ("44444444-4444-4444-8444-444444444444",)
    assert read.call_args_list == [call(ORG, 1, 1), call(ORG, 1, 2), call(ORG, 1, 3)]
    assert preview.complete is False
    assert preview.write_authorized is False


def test_blocked_network_does_not_prevent_later_supported_preview() -> None:
    """Keep a later supported network available after an unsupported record."""
    read = Mock(
        side_effect=[
            page([record(FIRST, hosts={"private": PRIVATE})], 2, 1, 1),
            page([record(SECOND, subnet="10.1.0.0/24", gateway="10.1.0.1")], 2, 2, 1),
        ]
    )
    projector = NetworkSourceProjector(NetworkFields.validate)
    inventory = NetworkInventory(read, projector.project, HeaderRules.read_metadata).discover(ORG, 1, 3, 10)
    translation = AddressTranslation("10.1.0.0/24", "192.0.2.0/24")
    preview = NetworkPreviewPlanner().preview(
        inventory.networks[0].configuration(), translation.translate_subnet, translation.translate_address
    )
    assert inventory.blocked_network_ids == (FIRST,)
    assert [network.resource_id for network in inventory.networks] == [SECOND]
    assert preview.network == {"name": "users", "subnet": "192.0.2.0/24", "gateway": "192.0.2.1"}
    assert inventory.complete is False
    assert inventory.write_authorized is False
    assert preview.write_authorized is False
    assert PRIVATE not in repr(inventory)
    assert read.call_args_list == [call(ORG, 1, 1), call(ORG, 1, 2)]


@pytest.mark.parametrize("status", [401, 403, 429, 500])
def test_http_failures_never_return_partial_inventory(status: int) -> None:
    """Reject denied or failed reads without disclosing the response body."""
    read = Mock(side_effect=[page([record(FIRST)], 2, 1, 1), page({"error": PRIVATE}, 2, 2, 1, status)])
    projector = NetworkSourceProjector(NetworkFields.validate)
    with pytest.raises(NetworkInventoryError) as error:
        NetworkInventory(read, projector.project, HeaderRules.read_metadata).discover(ORG, 1, 3, 10)
    assert PRIVATE not in str(error.value)
    assert str(status) in str(error.value)


@pytest.mark.parametrize(
    "response",
    [
        page([record(FIRST), "invalid"], 2, 1, 2),
        page([record(FIRST), record(FIRST)], 2, 1, 2),
        page([record(FIRST, org_id="44444444-4444-4444-8444-444444444444"), record(SECOND)], 2, 1, 2),
        page([record(FIRST)], 2, 1, 2),
        SimpleNamespace(status_code=200, data=[], headers={}, next=None),
        SimpleNamespace(
            status_code=200,
            data=[],
            headers={"X-Page-Total": "0", "X-Page-Limit": "2", "X-Page-Page": "1"},
        ),
        SimpleNamespace(
            status_code=200,
            data=[record(FIRST), record(SECOND)],
            headers={"X-Page-Total": "2", "X-Page-Limit": "2", "X-Page-Page": "1"},
            next="unexpected",
        ),
    ],
)
def test_invalid_page_is_rejected(response: SimpleNamespace) -> None:
    """Reject malformed, duplicated, foreign, truncated, or inconsistent evidence."""
    projector = NetworkSourceProjector(NetworkFields.validate)
    with pytest.raises(NetworkInventoryError):
        NetworkInventory(Mock(return_value=response), projector.project, HeaderRules.read_metadata).discover(
            ORG, 2, 3, 10
        )


def test_transport_error_is_redacted_and_does_not_return_partial_inventory(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Drop private transport details after a later page fails."""
    read = Mock(side_effect=[page([record(FIRST)], 2, 1, 1), requests.Timeout(PRIVATE)])
    projector = NetworkSourceProjector(NetworkFields.validate)
    with pytest.raises(NetworkInventoryError) as error:
        NetworkInventory(read, projector.project, HeaderRules.read_metadata).discover(ORG, 1, 3, 10)
    assert PRIVATE not in str(error.value)
    assert error.value.__context__ is None
    assert PRIVATE not in caplog.text


def test_connection_error_does_not_expose_private_details(caplog: pytest.LogCaptureFixture) -> None:
    """Reject a connection failure without exposing the transport message."""
    read = Mock(side_effect=requests.ConnectionError(PRIVATE))
    projector = NetworkSourceProjector(NetworkFields.validate)
    with pytest.raises(NetworkInventoryError) as error:
        NetworkInventory(read, projector.project, HeaderRules.read_metadata).discover(ORG, 1, 3, 10)
    assert PRIVATE not in str(error.value)
    assert PRIVATE not in caplog.text


def test_changed_total_after_first_page_is_rejected() -> None:
    """Do not return records when the inventory changes between pages."""
    read = Mock(side_effect=[page([record(FIRST)], 2, 1, 1), page([], 1, 2, 1)])
    projector = NetworkSourceProjector(NetworkFields.validate)
    with pytest.raises(NetworkInventoryError, match="totals changed"):
        NetworkInventory(read, projector.project, HeaderRules.read_metadata).discover(ORG, 1, 3, 10)


def test_duplicate_identity_across_pages_is_rejected() -> None:
    """Do not return duplicate networks from different pages."""
    read = Mock(side_effect=[page([record(FIRST)], 2, 1, 1), page([record(FIRST)], 2, 2, 1)])
    projector = NetworkSourceProjector(NetworkFields.validate)
    with pytest.raises(NetworkInventoryError, match="repeated identity"):
        NetworkInventory(read, projector.project, HeaderRules.read_metadata).discover(ORG, 1, 3, 10)


def test_advertised_total_over_limit_stops_further_reads() -> None:
    """Reject an inventory that exceeds the configured record limit."""
    read = Mock(return_value=page([record(FIRST)], 2, 1, 1))
    projector = NetworkSourceProjector(NetworkFields.validate)
    with pytest.raises(NetworkInventoryError, match="exceeds its bounds"):
        NetworkInventory(read, projector.project, HeaderRules.read_metadata).discover(ORG, 1, 3, 1)
    assert read.call_count == 1


@pytest.mark.parametrize("bounds", [(0, 3, 10), (1, 101, 10), (1, 3, True), (1001, 3, 10)])
def test_invalid_bounds_fail_before_a_read(bounds: tuple[int, int, int]) -> None:
    """Reject invalid request limits before invoking the read function."""
    read = Mock()
    projector = NetworkSourceProjector(NetworkFields.validate)
    with pytest.raises(NetworkInventoryError):
        NetworkInventory(read, projector.project, HeaderRules.read_metadata).discover(ORG, *bounds)
    read.assert_not_called()


def test_projection_cannot_change_network_identity() -> None:
    """Reject a projection that refers to a different source network."""
    altered = SimpleNamespace(org_id=ORG, resource_id=SECOND)
    read = Mock(return_value=page([record(FIRST)], 1, 1, 1))
    with pytest.raises(NetworkInventoryError, match="changed its identity"):
        NetworkInventory(read, Mock(return_value=altered), HeaderRules.read_metadata).discover(ORG, 1, 3, 10)


def test_empty_inventory_has_an_explicit_first_page() -> None:
    """Accept an empty inventory only when the paging evidence agrees."""
    read = Mock(return_value=page([], 0, 1, 10))
    projector = NetworkSourceProjector(NetworkFields.validate)
    result = NetworkInventory(read, projector.project, HeaderRules.read_metadata).discover(ORG, 10, 3, 10)
    assert result.networks == ()
    assert result.blocked_network_ids == ()
    assert result.page_count == 1
