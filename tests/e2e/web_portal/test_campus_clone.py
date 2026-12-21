"""Exercise the campus preview through the real portal registration and CSRF checks."""

import re
from collections.abc import Iterator
from threading import Thread
from unittest.mock import Mock
from uuid import UUID

import pytest
from flask import Flask
from flask.testing import FlaskClient
from playwright.sync_api import Page, expect
from werkzeug.serving import make_server

from src.interfaces.portals.licensing_comparison.export.operator_access.operator_routes import RUNTIME_KEY
from src.mist.access.auth.operator.sessions.session_store import SESSION_COOKIE_NAME
from tests.integration.web_portal.licensing_comparison.access.test_operator_routes import SyntheticLicensingWorker

PAGE = "/operations/campus-clone"


def form_proofs(html: bytes) -> dict[str, str]:
    """Use the actual browser proofs so the test never constructs a valid session binding."""
    return {
        "csrf_token": re.findall(rb'name="csrf-token" content="([^"]+)"', html)[0].decode(),
        "campus_binding": re.findall(rb'name="campus_binding" value="([^"]+)"', html)[0].decode(),
    }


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
    proofs = form_proofs(page.data)
    fields = {"sources": "10.1.0.0/24", "pool": "192.0.2.0/23", "protected": "192.0.2.0/24", "hosts": "10.1.0.2"}
    assert client.post(PAGE, data={**fields, "campus_binding": proofs["campus_binding"]}).status_code == 400
    fields.update(proofs)
    response = client.post(PAGE, data=fields)
    assert response.status_code == 200
    assert b"192.0.3.2" in response.data and b"192.0.3.0/24" in response.data
    assert response.cache_control.no_store is True
    assert b"synthetic-session" not in response.data
    status.return_value = {"signed_in": False}
    expired = client.post(PAGE, data=fields)
    assert expired.status_code == 401
    assert b"192.0." not in expired.data and b"10.1." not in expired.data


def test_replacement_login_cannot_use_prior_form(operator_client: tuple[FlaskClient, Mock]) -> None:
    """A valid second MSP login in the same browser cannot submit the previous operator's data."""
    client, _ = operator_client
    proofs = form_proofs(client.get(PAGE).data)
    headers = {"X-Campus-Binding": proofs["campus_binding"]}
    check = client.get(PAGE + "/session", headers=headers)
    assert check.status_code == 204 and check.data == b""
    assert check.cache_control.no_store is True
    client.set_cookie(SESSION_COOKIE_NAME, "different-session")
    assert client.get(PAGE + "/session", headers=headers).status_code == 403
    fields = {"sources": "10.1.0.0/24", "pool": "192.0.2.0/23", "protected": "192.0.2.0/24", "hosts": ""}
    refused = client.post(PAGE, data={**fields, **proofs})
    assert refused.status_code == 403
    assert b"192.0.3.0" not in refused.data and b"10.1.0." not in refused.data
    assert b"campus-form" not in refused.data
    assert client.post(PAGE, data={**fields, "csrf_token": proofs["csrf_token"]}).status_code == 403
    fresh = form_proofs(client.get(PAGE).data)
    assert client.post(PAGE, data={**fields, **fresh}).status_code == 200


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
    proofs = form_proofs(client.get(PAGE).data)
    fields = {"sources": "10.1.0.0/24", "pool": "192.0.2.0/23", "protected": "192.0.2.0/24", "hosts": ""}
    status.side_effect = [{"signed_in": True, "msp_operator": True}, {"signed_in": False}]
    response = client.post(PAGE, data={**fields, **proofs})
    assert response.status_code == 401
    assert b"192.0.3.0/24" not in response.data
    assert response.cache_control.no_store is True


def test_no_routing_input_disclosure(operator_client: tuple[FlaskClient, Mock]) -> None:
    """Reject duplicate fields and malformed routing input without returning even the prefix result."""
    client, _ = operator_client
    proofs = form_proofs(client.get(PAGE).data)
    fields = {"sources": "10.1.0.0/24", "pool": "192.0.2.0/23", "protected": "192.0.2.0/24", "hosts": ""}
    private = '{"private-value":1}'
    for routing, status in (([private, private], 400), (private, 422)):
        response = client.post(PAGE, data={**fields, **proofs, "routing": routing})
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


def test_browser_site_selection(
    page: Page, campus_server: str, flask_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use live form posts, but keep all organization and site reads synthetic."""
    service = flask_app.extensions[RUNTIME_KEY].bridge.service
    monkeypatch.setattr(service, "_worker_factory", SyntheticLicensingWorker)
    source, target, first, second = (str(UUID(int=index)) for index in range(1, 5))
    choices = [{"org_id": source, "name": "North", "source": "msp"}, {"org_id": target, "name": "Lab", "source": "msp"}]
    directory = {"ok": True, "reason": "organizations", "organizations": choices, "discovery_errors": []}
    monkeypatch.setattr(service, "run_licensing", Mock(return_value=directory))
    sites = {source: {"id": first, "name": "East"}, target: {"id": second, "name": "West"}}
    reads = Mock(
        side_effect=lambda token, org: {"ok": True, "reason": "read", "truncated": False, "data": [sites[org]]}
    )
    monkeypatch.setattr(service, "read_org_sites", reads)
    opened = service.open("operator@example.invalid", "synthetic-password")
    assert opened.ok is True
    try:
        page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": opened.token, "url": campus_server}])
        page.goto(campus_server + PAGE)
        page.get_by_test_id("campus-select-sites").click()
        check_site_choices(page, (source, target, first, second))
        assert page.url == campus_server + PAGE
        assert [item.args for item in reads.call_args_list] == [(opened.token, source), (opened.token, target)] * 2
    finally:
        service.close(opened.token)


def check_site_choices(page: Page, values: tuple[str, ...]) -> None:
    """Choose both organizations before their sites and show the pair with the address translation."""
    source, target, first, second = values
    page.get_by_test_id("campus-source-org").select_option(source)
    page.get_by_test_id("campus-destination-org").select_option(target)
    page.get_by_test_id("campus-list-sites").click()
    page.get_by_test_id("campus-source-site").select_option(first)
    page.get_by_test_id("campus-destination-site").select_option(second)
    page.get_by_test_id("campus-sources").fill("10.1.0.0/24")
    page.get_by_test_id("campus-pool").fill("192.0.2.0/23")
    page.get_by_test_id("campus-protected").fill("192.0.2.0/24")
    page.get_by_test_id("campus-preview").click()
    result = page.get_by_test_id("campus-result")
    for text in ("North", "East", "Lab", "West", source, target, first, second, "192.0.3.0/24"):
        expect(result).to_contain_text(text)


def test_site_directory_binding(operator_client: tuple[FlaskClient, Mock], monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject a duplicate field or a replaced login before the first worker read."""
    client, _ = operator_client
    service = client.application.extensions[RUNTIME_KEY].bridge.service
    reader = Mock()
    monkeypatch.setattr(service, "run_licensing", reader)
    data = {**form_proofs(client.get(PAGE).data), "scope": "organizations"}
    assert client.post(PAGE, data={**data, "scope": ["organizations", "sites"]}).status_code == 400
    client.set_cookie(SESSION_COOKIE_NAME, "replacement-session")
    assert client.post(PAGE, data=data).status_code == 403
    reader.assert_not_called()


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
        expect(page.get_by_test_id("campus-design")).to_contain_text("Layer 3 eBGP comparison unavailable")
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
    expect(result).to_contain_text('"name": "lab-access"')
    expect(result).to_contain_text('"template": "floor"')
    expect(result).not_to_contain_text("10.20.0.")
    expect(result).not_to_contain_text("destination_names")
    expect(result).not_to_contain_text("MX example")
    expect(page.get_by_test_id("campus-design")).to_contain_text("local AS 65001")
    expect(page.get_by_test_id("campus-design")).to_contain_text("BFD multiplier unavailable")
    check_name_conflict(page, example)
    page.get_by_test_id("campus-sources").fill("10.10.0.0/24,10.20.0.0/24")
    page.get_by_test_id("campus-pool").fill("192.0.0.0/16")
    page.get_by_test_id("campus-protected").fill("192.0.0.0/24")
    page.get_by_test_id("campus-routing").fill(example.replace('"services":["tools"]', '"services":["missing"]'))
    page.get_by_test_id("campus-preview").click()
    expect(page.get_by_test_id("campus-notice")).to_contain_text("Supply each service")
    expect(page.get_by_test_id("campus-result")).to_have_count(0)


def check_name_conflict(page: Page, example: str) -> None:
    """Use the visible example to verify that a destination conflict hides the entire result."""
    page.get_by_test_id("campus-sources").fill("10.10.0.0/24,10.20.0.0/24")
    page.get_by_test_id("campus-pool").fill("192.0.0.0/16")
    page.get_by_test_id("campus-protected").fill("192.0.0.0/24")
    page.get_by_test_id("campus-routing").fill(example.replace("existing-switch", "FLOOR"))
    page.get_by_test_id("campus-preview").click()
    expect(page.get_by_test_id("campus-notice")).to_contain_text("already has a switch template name")
    expect(page.get_by_test_id("campus-result")).to_have_count(0)


@pytest.mark.parametrize("trigger", ["focus", "timer", "replacement"])
def test_open_preview_expires(
    page: Page, campus_server: str, flask_app: Flask, monkeypatch: pytest.MonkeyPatch, trigger: str
) -> None:
    """Revocation clears a displayed result and unsent edits without a manual reload."""
    service = flask_app.extensions[RUNTIME_KEY].bridge.service
    monkeypatch.setattr(service, "_worker_factory", SyntheticLicensingWorker)
    opened = service.open("operator@example.invalid", "synthetic-password")
    assert opened.ok is True
    try:
        if trigger == "timer":
            page.clock.install()
        page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": opened.token, "url": campus_server}])
        page.goto(campus_server + PAGE)
        page.get_by_test_id("campus-sources").fill("10.1.0.0/24")
        page.get_by_test_id("campus-pool").fill("192.0.2.0/23")
        page.get_by_test_id("campus-protected").fill("192.0.2.0/24")
        page.get_by_test_id("campus-preview").click()
        expect(page.get_by_test_id("campus-result")).to_contain_text("192.0.3.0/24")
        page.get_by_test_id("campus-hosts").fill("10.1.0.23")
    finally:
        service.close(opened.token)
    if trigger == "replacement":
        check_replacement_login(page, campus_server, flask_app)
    elif trigger == "timer":
        page.clock.fast_forward(16000)
    else:
        page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.get_by_test_id("campus-expired")).to_be_visible()
    expect(page.get_by_test_id("campus-form")).to_have_count(0)
    expect(page.get_by_test_id("campus-result")).to_have_count(0)
    assert "192.0.3.0/24" not in page.content()


def check_replacement_login(page: Page, campus_server: str, flask_app: Flask) -> None:
    """A new valid session must not reveal a previous tab after a page restore."""
    service = flask_app.extensions[RUNTIME_KEY].bridge.service
    page.evaluate("window.dispatchEvent(new Event('pagehide'))")
    expect(page.get_by_test_id("campus-result")).to_be_hidden()
    replacement = service.open("operator@example.invalid", "synthetic-password")
    assert replacement.ok is True
    try:
        page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": replacement.token, "url": campus_server}])
        with page.expect_response(campus_server + PAGE + "/session") as check:
            page.evaluate("window.dispatchEvent(new Event('pageshow'))")
        assert check.value.status == 403
    finally:
        service.close(replacement.token)
