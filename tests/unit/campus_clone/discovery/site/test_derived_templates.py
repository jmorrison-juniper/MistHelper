"""Verify derived template discovery without trusting its completeness."""

import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from src.interfaces.campus_clone.discovery.site.derived_templates import (
    DerivedTemplateDiscovery,
    DerivedTemplateError,
)

ORG = "11111111-1111-4111-8111-111111111111"
SITE = "22222222-2222-4222-8222-222222222222"
GATEWAY = "33333333-3333-4333-8333-333333333333"
NETWORK = "44444444-4444-4444-8444-444444444444"
PRIVATE = "private-configuration-value"


def response(data: object, status: int = 200, next_page: str | None = None) -> SimpleNamespace:
    """Provide the SDK response fields without contacting Mist."""
    return SimpleNamespace(status_code=status, data=data, next=next_page, proxy_error=False, headers={})


def test_derived_lists_record_identifiers_only() -> None:
    """All three lists contribute IDs without proving a complete inventory."""
    gateway = Mock(return_value=response([{"id": GATEWAY, "org_id": ORG, "secret": PRIVATE}]))
    network = Mock(return_value=response([{"id": NETWORK, "org_id": ORG, "secret": PRIVATE}]))
    site = Mock(return_value=response([{"id": NETWORK, "org_id": ORG, "site_id": SITE}]))
    result = DerivedTemplateDiscovery(gateway, network, site).read(SITE, ORG)
    assert result.gateway_template_ids == (GATEWAY,)
    assert result.network_template_ids == (NETWORK,)
    assert result.site_template_ids == (NETWORK,)
    assert result.complete is False
    assert result.write_authorized is False
    assert PRIVATE not in repr(result)
    gateway.assert_called_once_with(SITE)
    network.assert_called_once_with(SITE)
    site.assert_called_once_with(SITE)


@pytest.mark.parametrize("status", [401, 403, 429, 500, 503])
def test_gateway_failure_stops_before_network_read(status: int) -> None:
    """A denied or failed gateway read cannot expose a partial result."""
    gateway = Mock(return_value=response({"error": PRIVATE}, status))
    network = Mock()
    with pytest.raises(DerivedTemplateError):
        DerivedTemplateDiscovery(gateway, network, Mock()).read(SITE, ORG)
    network.assert_not_called()


@pytest.mark.parametrize("status", [403, 503])
def test_network_failure_does_not_return_gateway_results(status: int) -> None:
    """A later failed read cannot return the earlier gateway list as complete."""
    gateway = Mock(return_value=response([{"id": GATEWAY, "org_id": ORG}]))
    network = Mock(return_value=response({"error": PRIVATE}, status))
    with pytest.raises(DerivedTemplateError):
        DerivedTemplateDiscovery(gateway, network, Mock()).read(SITE, ORG)
    gateway.assert_called_once_with(SITE)
    network.assert_called_once_with(SITE)


@pytest.mark.parametrize(
    "data",
    [
        None,
        {"error": PRIVATE},
        [{"id": GATEWAY, "org_id": SITE}],
        [{"id": "invalid", "org_id": ORG}],
        [{"id": GATEWAY, "org_id": ORG}, {"id": GATEWAY, "org_id": ORG}],
    ],
)
def test_invalid_response_cannot_produce_a_result(data: object) -> None:
    """Malformed records, foreign organizations, and duplicate IDs fail closed."""
    with pytest.raises(DerivedTemplateError):
        DerivedTemplateDiscovery(Mock(return_value=response(data)), Mock(), Mock()).read(SITE, ORG)


def test_unexpected_next_page_cannot_produce_a_result() -> None:
    """A response with a next page is not treated as an exhausted list."""
    with pytest.raises(DerivedTemplateError):
        DerivedTemplateDiscovery(Mock(return_value=response([], next_page="next")), Mock(), Mock()).read(SITE, ORG)


@pytest.mark.parametrize(
    "headers",
    [
        {"x-page-total": "1"},
        {"X-Page-Total": "1", "x-page-total": "1", "X-Page-Limit": "1", "X-Page-Page": "1"},
        {"X-Page-Total": "2", "X-Page-Limit": "1", "X-Page-Page": "1"},
        {"X-Page-Total": "1", "X-Page-Limit": "1", "X-Page-Page": "2"},
        {"X-Page-Total": "1", "X-Page-Limit": "0", "X-Page-Page": "1"},
        {"X-Page-Total": "1", "X-Page-Limit": "bad", "X-Page-Page": "1"},
        {"Link": '<private>; rel="next"'},
    ],
)
def test_inconsistent_headers_stop_discovery_even_without_sdk_next(headers: dict[str, str]) -> None:
    """A missing SDK continuation cannot cancel contradictory HTTP evidence."""
    first = response([{"id": GATEWAY, "org_id": ORG}])
    first.headers = headers
    later = Mock()
    with pytest.raises(DerivedTemplateError):
        DerivedTemplateDiscovery(Mock(return_value=first), later, later).read(SITE, ORG)
    later.assert_not_called()


def test_verified_single_page_releases_only_ids() -> None:
    """Accept a declared total only when the response covers that total."""
    page = response([{"id": NETWORK, "org_id": ORG, "settings": PRIVATE}])
    page.headers = {"X-Page-Total": "1", "X-Page-Limit": "100", "X-Page-Page": "1"}
    assert DerivedTemplateDiscovery.validate_response(page, SITE, ORG) == (NETWORK,)


def test_transport_error_does_not_expose_private_text(caplog: pytest.LogCaptureFixture) -> None:
    """An SDK error does not put its contents into the result, traceback, or logs."""
    caplog.set_level(logging.DEBUG)
    reader = DerivedTemplateDiscovery(Mock(side_effect=requests.Timeout(PRIVATE)), Mock(), Mock())
    with pytest.raises(DerivedTemplateError) as error:
        reader.read(SITE, ORG)
    assert PRIVATE not in str(error.value)
    assert error.value.__cause__ is None
    assert error.value.__context__ is None
    assert PRIVATE not in caplog.text


def test_bad_input_makes_no_request() -> None:
    """Invalid path identifiers cannot reach either injected lookup."""
    gateway = Mock()
    network = Mock()
    with pytest.raises(DerivedTemplateError) as error:
        DerivedTemplateDiscovery(gateway, network, Mock()).read(PRIVATE, ORG)
    assert PRIVATE not in str(error.value)
    assert error.value.__cause__ is None
    assert error.value.__context__ is None
    gateway.assert_not_called()
    network.assert_not_called()


def test_excessive_inventory_is_rejected() -> None:
    """An oversized list is rejected before individual records are examined."""
    with pytest.raises(DerivedTemplateError):
        DerivedTemplateDiscovery(Mock(return_value=response([None] * 2001)), Mock(), Mock()).read(SITE, ORG)
