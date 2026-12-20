"""Exercise the campus preview through the real portal registration and CSRF checks."""

import re
from collections.abc import Iterator
from threading import Thread
from unittest.mock import Mock

import pytest
from flask import Flask
from flask.testing import FlaskClient
from playwright.sync_api import Page, expect
from werkzeug.serving import make_server

from src.interfaces.portals.licensing_comparison.export.operator_access.operator_routes import RUNTIME_KEY
from src.mist.access.auth.operator.sessions.session_store import SESSION_COOKIE_NAME
from tests.integration.web_portal.licensing_comparison.access.test_operator_routes import SyntheticLicensingWorker

PAGE = "/operations/campus-clone"


def test_operator_sign_in_is_required(flask_app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """A shared portal account never permits a browser to open the address form."""
    client = flask_app.test_client()
    assert PAGE in client.get("/operations").get_data(as_text=True)
    response = client.get(PAGE)
    assert response.status_code == 401
    assert b"/operator/sign-in" in response.data
    assert b"campus-sources" not in response.data
    runtime = flask_app.extensions[RUNTIME_KEY]
    monkeypatch.setattr(runtime, "bridge", None)
    monkeypatch.setitem(flask_app.config, "APISESSION", object())
    assert client.get(PAGE).status_code == 503


@pytest.fixture
def operator_client(flask_app: Flask, monkeypatch: pytest.MonkeyPatch) -> tuple[FlaskClient, Mock]:
    """Use a synthetic operator lookup and an independent browser cookie jar."""
    client = flask_app.test_client()
    service = flask_app.extensions[RUNTIME_KEY].bridge.service
    status = Mock(return_value={"signed_in": True, "msp_operator": True})
    monkeypatch.setattr(service, "status", status)
    client.set_cookie(SESSION_COOKIE_NAME, "synthetic-session")
    return client, status


def test_protected_preview_and_expiry(operator_client: tuple[FlaskClient, Mock]) -> None:
    """Only the verified browser can submit prefixes. An expired session cannot reuse a form."""
    client, status = operator_client
    page = client.get(PAGE)
    assert page.status_code == 200
    status.assert_called_once_with("synthetic-session")
    token = re.findall(rb'name="csrf-token" content="([^"]+)"', page.data)[0].decode()
    fields = {"sources": "10.1.0.0/24", "pool": "192.0.2.0/23", "protected": "192.0.2.0/24", "hosts": "10.1.0.2"}
    assert client.post(PAGE, data=fields).status_code == 400
    fields["csrf_token"] = token
    response = client.post(PAGE, data=fields)
    assert response.status_code == 200
    assert b"192.0.3.2" in response.data and b"192.0.3.0/24" in response.data
    assert response.cache_control.no_store is True
    assert b"synthetic-session" not in response.data
    status.return_value = {"signed_in": False}
    expired = client.post(PAGE, data=fields)
    assert expired.status_code == 401
    assert b"192.0." not in expired.data and b"10.1." not in expired.data


def test_deny_unverified_msp_and_remote_http(operator_client: tuple[FlaskClient, Mock]) -> None:
    """Reject a non-MSP account and do not resolve a cookie through remote HTTP."""
    client, status = operator_client
    status.return_value = {"signed_in": True, "msp_operator": 1}
    assert client.get(PAGE).status_code == 403
    status.reset_mock()
    # The portal accepts the local address. The operator policy must still check the original socket peer.
    remote = client.get(PAGE, environ_overrides={"werkzeug.proxy_fix.orig": {"REMOTE_ADDR": "192.0.2.10"}})
    assert remote.status_code == 403
    status.assert_not_called()
    assert remote.cache_control.no_store is True


def test_session_ends_during_calculation(operator_client: tuple[FlaskClient, Mock]) -> None:
    """Discard the result if the session expires after submission."""
    client, status = operator_client
    token = re.findall(rb'name="csrf-token" content="([^"]+)"', client.get(PAGE).data)[0].decode()
    fields = {"sources": "10.1.0.0/24", "pool": "192.0.2.0/23", "protected": "192.0.2.0/24", "hosts": ""}
    status.side_effect = [{"signed_in": True, "msp_operator": True}, {"signed_in": False}]
    response = client.post(PAGE, data={**fields, "csrf_token": token})
    assert response.status_code == 401
    assert b"192.0.3.0/24" not in response.data
    assert response.cache_control.no_store is True


def test_no_routing_input_disclosure(operator_client: tuple[FlaskClient, Mock]) -> None:
    """Reject duplicate fields and malformed routing input without returning even the prefix result."""
    client, _ = operator_client
    token = re.findall(rb'name="csrf-token" content="([^"]+)"', client.get(PAGE).data)[0].decode()
    fields = {"sources": "10.1.0.0/24", "pool": "192.0.2.0/23", "protected": "192.0.2.0/24", "hosts": ""}
    private = '{"private-value":1}'
    for routing, status in (([private, private], 400), (private, 422)):
        response = client.post(PAGE, data={**fields, "csrf_token": token, "routing": routing})
        assert response.status_code == status
        assert b"private-value" not in response.data
        assert b"192.0.3.0/24" not in response.data
        assert response.cache_control.no_store is True


@pytest.fixture
def campus_server(flask_app: Flask) -> Iterator[str]:
    """Serve the complete portal on loopback without a production socket or account."""
    with make_server("127.0.0.1", 0, flask_app, threaded=True) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join(timeout=5)


def test_browser_preview(page: Page, campus_server: str, flask_app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """Check the actual browser form, the operator session store, and revocation without a live login."""
    service = flask_app.extensions[RUNTIME_KEY].bridge.service
    monkeypatch.setattr(service, "_worker_factory", SyntheticLicensingWorker)
    page.goto(campus_server + "/operations")
    page.get_by_test_id("operations-campus-clone").click()
    expect(page.get_by_test_id("campus-sign-in")).to_be_visible()
    opened = service.open("operator@example.invalid", "synthetic-password")
    assert opened.ok is True
    try:
        page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": opened.token, "url": campus_server}])
        page.get_by_test_id("campus-recheck").click()
        page.get_by_test_id("campus-sources").fill("10.1.0.0/24")
        page.get_by_test_id("campus-pool").fill("192.0.2.0/23")
        page.get_by_test_id("campus-protected").fill("192.0.2.0/24")
        page.get_by_test_id("campus-hosts").fill("10.1.0.9")
        settings = '{"via":"lan","type":"internal","local_as":65001,"neighbors":{"10.1.0.2":{"neighbor_as":65001}}}'
        other = settings.replace("10.1.0.2", "10.1.0.1")
        pair = f'{{"gateways":{{"10.1.0.1":{settings},"10.1.0.2":{other}}},"policies":{{}}}}'
        fabric = '"fabric":{"options":{"auto_loopback_subnet":"10.1.0.128/25"},"networks":[]}'
        page.get_by_test_id("campus-routing").fill(pair[:-1] + "," + fabric + "}")
        page.get_by_test_id("campus-preview").click()
        expect(page.get_by_test_id("campus-result")).to_contain_text("192.0.3.9")
        expect(page.get_by_test_id("campus-routing-result")).to_contain_text("192.0.3.1")
        expect(page.get_by_test_id("campus-routing-result")).to_contain_text("192.0.3.2")
        expect(page.get_by_test_id("campus-routing-result")).to_contain_text("192.0.3.128/25")
        expect(page.get_by_test_id("campus-routing-result")).not_to_contain_text("10.1.0.")
        assert page.url == campus_server + PAGE
        check_template_example(page)
    finally:
        service.close(opened.token)
    page.goto(campus_server + PAGE)
    expect(page.get_by_test_id("campus-form")).to_have_count(0)
    expect(page.get_by_test_id("campus-sign-in")).to_be_visible()


def check_template_example(page: Page) -> None:
    """Submit the visible help example so a stale template format fails in the browser."""
    page.get_by_test_id("campus-routing-summary").click()
    example = page.get_by_test_id("campus-routing-example").locator("pre").inner_text()
    page.get_by_test_id("campus-sources").fill("10.10.0.0/24,10.20.0.0/24")
    page.get_by_test_id("campus-pool").fill("192.0.0.0/16")
    page.get_by_test_id("campus-protected").fill("192.0.0.0/24")
    page.get_by_test_id("campus-routing").fill(example)
    page.get_by_test_id("campus-preview").click()
    result = page.get_by_test_id("campus-routing-result")
    expect(result).to_contain_text("192.0.2.64/26")
    expect(result).to_contain_text('"router_id": "192.0.2.2"')
    expect(result).to_contain_text('"action": "allow"')
    expect(result).not_to_contain_text("10.20.0.")
    page.get_by_test_id("campus-sources").fill("10.10.0.0/24,10.20.0.0/24")
    page.get_by_test_id("campus-pool").fill("192.0.0.0/16")
    page.get_by_test_id("campus-protected").fill("192.0.0.0/24")
    page.get_by_test_id("campus-routing").fill(example.replace('"services":["tools"]', '"services":["missing"]'))
    page.get_by_test_id("campus-preview").click()
    expect(page.get_by_test_id("campus-notice")).to_contain_text("Supply each service")
    expect(page.get_by_test_id("campus-result")).to_have_count(0)
