"""Verify the network inventory reader against the Mist SDK GET interface."""

import json
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
import requests
from mistapi import APISession
from mistapi.__api_response import APIResponse
from mistapi.api.v1.orgs import networks as network_api

from src.interfaces.campus_clone.discovery.inventory_pages.composition import NetworkInventoryComposition
from src.interfaces.campus_clone.discovery.inventory_pages.resources.network import (
    NetworkInventory,
    NetworkInventoryError,
)
from src.interfaces.campus_clone.discovery.site.site_list.rules.paging.headers import HeaderRules
from src.interfaces.campus_clone.planning.routing.network import NetworkFields
from src.interfaces.campus_clone.planning.routing.network_source import NetworkSourceProjector

ORG = "11111111-1111-4111-8111-111111111111"
FIRST = "22222222-2222-4222-8222-222222222222"
SECOND = "33333333-3333-4333-8333-333333333333"


def sdk_page(identifier: str, number: int, setting: dict[str, bool]) -> APIResponse:
    """Build a real SDK response from a synthetic HTTP response."""
    response = requests.Response()
    response.status_code = 200
    response.headers.update({"X-Page-Total": "2", "X-Page-Limit": "1", "X-Page-Page": str(number)})
    response._content = json.dumps([{"id": identifier, "org_id": ORG, "name": "users", **setting}]).encode("utf-8")
    url = f"https://api.mist.com/api/v1/orgs/{ORG}/networks?limit=1&page={number}"
    return APIResponse(response, url)


def test_sdk_network_inventory_uses_only_get_requests() -> None:
    """Pass explicit page parameters to the SDK and never invoke a write."""
    session = Mock(spec=APISession)
    first = sdk_page(FIRST, 1, {"isolation": True})
    last = sdk_page(SECOND, 2, {"disallow_mist_services": False})
    assert first.next == f"/api/v1/orgs/{ORG}/networks?limit=1&page=2"
    assert last.next is None
    session.mist_get.side_effect = [first, last]
    result = NetworkInventoryComposition(session).discovery().discover(ORG, 1, 3, 10)
    assert [item.resource_id for item in result.networks] == [FIRST, SECOND]
    assert result.blocked_network_ids == ()
    assert result.complete is False and result.write_authorized is False
    assert [item[0] for item in session.method_calls] == ["mist_get", "mist_get"]
    assert session.mist_get.call_args_list == [
        call(uri=f"/api/v1/orgs/{ORG}/networks", query={"limit": "1", "page": "1"}),
        call(uri=f"/api/v1/orgs/{ORG}/networks", query={"limit": "1", "page": "2"}),
    ]


def test_composed_sdk_inventory_refuses_missing_paging_headers() -> None:
    """Reject an SDK response without page evidence and issue no write."""
    session = Mock(spec=APISession)
    response = sdk_page(FIRST, 1, {"isolation": True})
    response.headers = None
    response.next = None
    session.mist_get.return_value = response
    with pytest.raises(NetworkInventoryError):
        NetworkInventoryComposition(session).discovery().discover(ORG, 1, 3, 10)
    assert [item[0] for item in session.method_calls] == ["mist_get"]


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
