"""Verify the network inventory reader against the Mist SDK GET interface."""

from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
import requests
from mistapi import APISession
from mistapi.api.v1.orgs import networks as network_api

from src.interfaces.campus_clone.discovery.inventory_pages.network import NetworkInventory, NetworkInventoryError
from src.interfaces.campus_clone.discovery.site.site_list.rules.paging.headers import HeaderRules
from src.interfaces.campus_clone.planning.routing.network import NetworkFields
from src.interfaces.campus_clone.planning.routing.network_source import NetworkSourceProjector

ORG = "11111111-1111-4111-8111-111111111111"
FIRST = "22222222-2222-4222-8222-222222222222"
SECOND = "33333333-3333-4333-8333-333333333333"


def test_sdk_network_inventory_uses_only_get_requests() -> None:
    """Pass explicit page parameters to the SDK and never invoke a write."""
    session = Mock(spec=APISession)
    session.mist_get.side_effect = [
        SimpleNamespace(
            status_code=200,
            data=[{"id": FIRST, "org_id": ORG, "name": "users", "isolation": True}],
            headers={"X-Page-Total": "2", "X-Page-Limit": "1", "X-Page-Page": "1"},
            next="untrusted-url",
        ),
        SimpleNamespace(
            status_code=200,
            data=[{"id": SECOND, "org_id": ORG, "name": "users", "disallow_mist_services": False}],
            headers={"X-Page-Total": "2", "X-Page-Limit": "1", "X-Page-Page": "2"},
            next=None,
        ),
    ]
    projector = NetworkSourceProjector(NetworkFields.validate)

    def read(org_id: str, size: int, number: int) -> object:
        """Send one organization network list request through the SDK."""
        return network_api.listOrgNetworks(session, org_id, limit=size, page=number)

    result = NetworkInventory(read, projector.project, HeaderRules.read_metadata).discover(ORG, 1, 3, 10)
    assert [item.resource_id for item in result.networks] == [FIRST, SECOND]
    assert result.blocked_network_ids == ()
    assert [item[0] for item in session.method_calls] == ["mist_get", "mist_get"]
    assert session.mist_get.call_args_list == [
        call(uri=f"/api/v1/orgs/{ORG}/networks", query={"limit": "1", "page": "1"}),
        call(uri=f"/api/v1/orgs/{ORG}/networks", query={"limit": "1", "page": "2"}),
    ]


@pytest.mark.parametrize("status", [401, 403, 429, 500])
def test_sdk_error_status_stops_without_a_write(status: int) -> None:
    """Report a failed SDK response without returning its private body."""
    session = Mock(spec=APISession)
    session.mist_get.return_value = SimpleNamespace(status_code=status, data={"error": "private"})
    projector = NetworkSourceProjector(NetworkFields.validate)

    def read(org_id: str, size: int, number: int) -> object:
        """Send one organization network list request through the SDK."""
        return network_api.listOrgNetworks(session, org_id, limit=size, page=number)

    with pytest.raises(NetworkInventoryError) as error:
        NetworkInventory(read, projector.project, HeaderRules.read_metadata).discover(ORG, 1, 3, 10)
    assert str(status) in str(error.value)
    assert "private" not in str(error.value)
    assert [item[0] for item in session.method_calls] == ["mist_get"]


@pytest.mark.parametrize("failure", [requests.Timeout("private"), requests.ConnectionError("private")])
def test_sdk_transport_failure_stops_without_a_write(failure: requests.RequestException) -> None:
    """Stop when the SDK cannot complete the read and omit the error details."""
    session = Mock(spec=APISession)
    session.mist_get.side_effect = failure
    projector = NetworkSourceProjector(NetworkFields.validate)

    def read(org_id: str, size: int, number: int) -> object:
        """Send one organization network list request through the SDK."""
        return network_api.listOrgNetworks(session, org_id, limit=size, page=number)

    with pytest.raises(NetworkInventoryError) as error:
        NetworkInventory(read, projector.project, HeaderRules.read_metadata).discover(ORG, 1, 3, 10)
    assert "private" not in str(error.value)
    assert [item[0] for item in session.method_calls] == ["mist_get"]
