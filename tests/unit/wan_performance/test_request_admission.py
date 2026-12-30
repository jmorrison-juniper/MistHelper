"""Check shared transport admission for SDK calls, retries, and concurrent workers."""

import json
from unittest.mock import MagicMock, patch

import pytest
import redis
from requests import PreparedRequest, Response

from src.interfaces.wan_performance.collection.request_admission import (
    AdmittedAdapter,
    RequestLedger,
    StatsPageCollector,
)


def request():
    """Build an independent test credential that never reaches a network."""
    prepared = PreparedRequest()
    prepared.prepare(method="GET", url="https://api.invalid/api/v1/orgs/org-one/sites")
    prepared.headers["Authorization"] = "Token independent-test-placeholder"
    return prepared


def site_request() -> PreparedRequest:
    """Build a site-scoped test request without a tenant in its URL."""
    prepared = PreparedRequest()  # Keep the request local and offline.
    prepared.prepare(  # Exercise the site endpoint that lacks an organization path segment.
        method="GET", url="https://api.invalid/api/v1/sites/site-one/stats/devices"
    )
    prepared.headers["Authorization"] = "Token independent-test-placeholder"  # Use a non-production credential.
    return prepared  # Return the request shape that needs selected tenant context.


def test_transport_admits_every_send_and_hashes_credential():
    """Count each actual attempt rather than each logical SDK call."""
    redis = MagicMock()
    redis.eval.return_value = 1
    adapter = AdmittedAdapter(RequestLedger(redis), 15)
    with patch("requests.adapters.HTTPAdapter.send", return_value=Response()) as send:
        adapter.send(request())
        adapter.send(request())
    assert redis.eval.call_count == 2
    key = redis.eval.call_args.args[2]
    assert key.startswith("misthelper:api:v1:requests:")
    assert "placeholder" not in key
    assert send.call_args.kwargs["timeout"] == 15
    assert adapter.max_retries.total == 0


@pytest.mark.parametrize("result", [0, -1, None])
def test_malformed_store_results_refuse_the_reservation(result):
    """Refuse every store reply that is not exactly one admitted reservation."""
    store = MagicMock()  # Stand in for the shared Redis service without a network call.
    store.eval.return_value = result  # Return a zero, negative, or missing reservation result.
    with pytest.raises(ConnectionError, match="quota"):  # Refuse the request before any network access.
        RequestLedger(store).admit(request())


def test_stats_page_collector_refuses_zero_and_negative_page_limits():
    """Refuse page limits outside the fixed range before any search begins."""
    check = MagicMock()  # Stand in for the shared admission check without a network call.
    with pytest.raises(ValueError, match="pagination limits"):  # Refuse a zero page limit.
        StatsPageCollector(check, 0)
    with pytest.raises(ValueError, match="pagination limits"):  # Refuse a negative page limit.
        StatsPageCollector(check, -1)


def test_absent_ledger_organization_uses_the_request_organization():
    """Use the organization in the request URL when the ledger has no selected organization."""
    store = MagicMock()  # Stand in for the shared Redis service without a network call.
    store.eval.return_value = 1  # Admit the reservation so the organization key is recorded.
    RequestLedger(store, None).admit(request())  # Pass an absent selected organization to the ledger.
    assert store.eval.call_args.args[3] == "misthelper:api:v1:org:org-one"  # Count the request organization.


def test_shared_quota_or_outage_refuses_network():
    """Stop before the transport when Redis denies or cannot admit a request."""
    redis = MagicMock()
    redis.eval.return_value = 0
    adapter = AdmittedAdapter(RequestLedger(redis), 15)
    with patch("requests.adapters.HTTPAdapter.send") as send:
        with pytest.raises(ConnectionError, match="quota"):
            adapter.send(request())
        redis.eval.side_effect = ConnectionError("store unavailable")
        with pytest.raises(ConnectionError):
            adapter.send(request())
    send.assert_not_called()


def test_http_rate_limit_does_not_start_sdk_retry_wait():
    """Return an explicit failure before the SDK starts Retry-After sleeping."""
    redis = MagicMock()
    redis.eval.return_value = 1
    response = MagicMock(spec=Response)
    response.status_code = 429
    with patch("requests.adapters.HTTPAdapter.send", return_value=response):
        with pytest.raises(ConnectionError, match="429"):
            AdmittedAdapter(RequestLedger(redis), 15).send(request())
    response.close.assert_called_once_with()


def test_missing_authentication_cannot_use_anonymous_quota():
    """Do not make unaccounted data requests from an unconfigured session."""
    prepared = request()
    prepared.headers.clear()
    with pytest.raises(ConnectionError, match="authentication"):
        AdmittedAdapter(RequestLedger(MagicMock()), 15).send(prepared)


def test_existing_cookie_session_uses_the_same_org_ceiling():
    """Account existing authenticated cookie sessions without another login flow."""
    prepared = request()
    prepared.headers.pop("Authorization")
    prepared.headers["Cookie"] = "sessionid=independent-placeholder"
    client = MagicMock()
    client.eval.return_value = 1
    RequestLedger(client).admit(prepared)
    assert client.eval.call_args.args[3] == "misthelper:api:v1:org:org-one"
    assert "placeholder" not in client.eval.call_args.args[2]


def test_bytes_authorization_header_shares_the_text_credential_key():
    """Admit bytes and text forms of one credential to the same one-way key without exposing it."""
    text_client, bytes_client = MagicMock(), MagicMock()
    text_client.eval.return_value = bytes_client.eval.return_value = 1
    text_request = request()
    bytes_request = request()
    bytes_request.headers["Authorization"] = b"Token independent-test-placeholder"  # Model a bytes header.
    RequestLedger(text_client).admit(text_request)
    RequestLedger(bytes_client).admit(bytes_request)
    key = bytes_client.eval.call_args.args[2]  # Read the per-credential key stored by the reservation.
    assert key == text_client.eval.call_args.args[2]
    assert "placeholder" not in key


def test_common_adapter_factory_uses_shared_ledger_only_when_enabled(monkeypatch):
    """Keep existing timeout behavior unchanged unless admission is explicitly enabled."""
    from src.foundation.support.refactors.initialize_mist_session import MistSessionConfigurator

    monkeypatch.setenv("WAN_SHARED_ADMISSION", "true")
    ledger = RequestLedger(MagicMock())
    with (
        patch("src.foundation.persistence.db.DatabaseConfig.from_env", return_value=MagicMock(standalone_mode=False)),
        patch.object(RequestLedger, "connect", return_value=ledger),
    ):
        adapter = MistSessionConfigurator._build_timeout_adapter(15)
    assert isinstance(adapter, AdmittedAdapter)
    assert adapter.ledger is ledger
    monkeypatch.setenv("WAN_SHARED_ADMISSION", "false")
    original = MistSessionConfigurator._build_timeout_adapter(15)
    assert not isinstance(original, AdmittedAdapter)
    assert original.max_retries.total == 2


def test_parallel_normal_pagination_and_fast_attempts_share_the_same_key():
    """Account every concurrent send through the common session transport."""
    from concurrent.futures import ThreadPoolExecutor

    client = MagicMock()
    client.eval.return_value = 1
    adapters = [AdmittedAdapter(RequestLedger(client), 15) for _ in range(2)]
    with patch("requests.adapters.HTTPAdapter.send", return_value=Response()):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda index: adapters[index % 2].send(request()), range(12)))
    assert len(results) == 12
    assert client.eval.call_count == 12
    assert len({call.args[2] for call in client.eval.call_args_list}) == 1


def test_configured_store_enables_common_admission_without_opt_in(monkeypatch):
    """Make every configured integrated session use shared accounting by default."""
    from src.foundation.support.refactors.initialize_mist_session import MistSessionConfigurator

    monkeypatch.delenv("WAN_SHARED_ADMISSION", raising=False)
    with (
        patch("src.foundation.persistence.db.DatabaseConfig.from_env", return_value=MagicMock(standalone_mode=False)),
        patch.object(RequestLedger, "connect", return_value=RequestLedger(MagicMock())),
    ):
        assert isinstance(MistSessionConfigurator._build_timeout_adapter(15), AdmittedAdapter)


def test_different_credentials_share_org_request_accounting():
    """Prevent two authentication values from bypassing one organization budget."""
    client = MagicMock()
    client.eval.return_value = 1
    first, second = request(), request()
    second.headers["Authorization"] = "Token second-independent-placeholder"
    ledger = RequestLedger(client)
    ledger.admit(first)
    ledger.admit(second)
    calls = client.eval.call_args_list
    assert calls[0].args[1] == 2
    assert calls[0].args[3] == calls[1].args[3] == "misthelper:api:v1:org:org-one"
    assert calls[0].args[2] != calls[1].args[2]


def test_detected_standalone_disables_admission_before_redis_settings(monkeypatch):
    """Decide detected standalone mode before reading any Redis setting."""
    monkeypatch.delenv("WAN_SHARED_ADMISSION", raising=False)  # Use the automatic setting.
    monkeypatch.delenv("MISTHELPER_STANDALONE", raising=False)  # Rely on database detection, not the explicit flag.
    monkeypatch.setenv("REDIS_HOST", "existing.invalid")  # Configure Redis even though detection reports standalone.
    with patch("src.foundation.persistence.db.DatabaseConfig.from_env", return_value=MagicMock(standalone_mode=True)):
        assert RequestLedger.enabled() is False  # Standalone detection wins over configured Redis variables.


def test_standalone_configure_once_never_connects(monkeypatch):
    """Keep session setup working in standalone mode even when Redis variables exist."""
    from types import SimpleNamespace

    from src.foundation.support.refactors.initialize_mist_session import MistSessionConfigurator

    monkeypatch.delenv("WAN_SHARED_ADMISSION", raising=False)  # Use the automatic setting.
    monkeypatch.delenv("MISTHELPER_STANDALONE", raising=False)  # Rely on database detection, not the explicit flag.
    monkeypatch.setenv("REDIS_HOST", "existing.invalid")  # Configure Redis even though detection reports standalone.
    context = SimpleNamespace(session_configured=False, apisession=object())  # Model one fresh application context.
    session = SimpleNamespace(_session=MagicMock(), get=lambda *_args, **_kwargs: None)  # Model a visible transport.
    with (
        patch("src.foundation.persistence.db.DatabaseConfig.from_env", return_value=MagicMock(standalone_mode=True)),
        patch.object(RequestLedger, "connect", side_effect=ConnectionError("must not connect")) as connect,
    ):
        configured = MistSessionConfigurator.configure_once(context, session, {"apitoken": "redacted"})  # Run setup.
        assert configured is True  # Standalone setup must succeed.
    connect.assert_not_called()  # Standalone setup never opens the shared store.


def test_hidden_sdk_transport_keeps_core_session_and_logs_wan_refusal(monkeypatch, caplog):
    """Keep core Mist calls configured when the SDK hides its transport, and log why WAN refresh stops."""
    from types import SimpleNamespace

    from src.foundation.support.refactors.initialize_mist_session import MistSessionConfigurator

    monkeypatch.setenv("WAN_SHARED_ADMISSION", "true")  # Require admission for this session.
    session = SimpleNamespace(get=lambda *_args, **_kwargs: None)  # Model a usable session without a transport.
    context = SimpleNamespace(session_configured=False, apisession=session)  # Model the stored session.
    with patch("src.foundation.persistence.db.DatabaseConfig.from_env", return_value=MagicMock(standalone_mode=False)):
        configured = MistSessionConfigurator.configure_once(context, session, {"apitoken": "redacted"})  # Run setup.
    assert configured is True  # Core Mist setup succeeds without shared admission.
    assert context.apisession is session  # The core session stays available for non-WAN calls.
    assert context.session_configured is True  # The transport seam ran once.
    assert "SDK session transport" in caplog.text  # Log the hidden transport as the reason.
    assert "WAN refresh is unavailable" in caplog.text  # Log the WAN consequence explicitly.


@pytest.mark.parametrize("failure", ["hidden_transport", "unavailable_store"])
def test_portal_admission_failure_logs_wan_refusal(monkeypatch, caplog, failure):
    """Keep the portal session and log why WAN refresh is unavailable when admission cannot attach."""
    from types import SimpleNamespace

    from src.foundation.support.refactors.initialize_mist_session import MistSessionConfigurator

    monkeypatch.setenv("WAN_SHARED_ADMISSION", "true")  # Require admission for the portal session.
    session = SimpleNamespace() if failure == "hidden_transport" else SimpleNamespace(_session=MagicMock())  # Model it.
    with (
        patch("src.foundation.persistence.db.DatabaseConfig.from_env", return_value=MagicMock(standalone_mode=False)),
        patch.object(RequestLedger, "connect", side_effect=ConnectionError("store unavailable")),
    ):
        MistSessionConfigurator.configure_shared_admission(session, "org-one")  # Must not raise into portal setup.
    assert "WAN refresh is unavailable" in caplog.text  # Log the WAN consequence explicitly.


def test_live_refresh_refuses_hidden_transport_before_any_sdk_call(monkeypatch):
    """Refuse live WAN refresh before any Mist SDK function runs when shared admission is not attached."""
    from types import SimpleNamespace

    from flask import Flask

    import src.interfaces.wan_performance.collection.snapshot_client as snapshot_client
    from src.interfaces.wan_performance.presentation import live_routes

    sdk_calls = MagicMock(name="sdk_calls")  # Record every Mist SDK function that a refresh attempts.
    for name in (
        "listOrgDevicesStats",
        "listInsightMetrics",
        "getSiteInsightMetricsForGateway",
        "searchOrgDeviceEvents",
        "searchOrgPeerPathStats",
        "searchOrgSwOrGwPorts",
    ):
        monkeypatch.setattr(snapshot_client, name, sdk_calls)  # Replace the Mist SDK function with the spy.
    app = Flask(__name__)  # Build the smallest Flask app that carries the portal configuration.
    app.config.update(APISESSION=SimpleNamespace(), ORG_ID="org-one")  # Model a hidden transport without admission.
    with (
        patch.object(live_routes, "DatabaseConfig"),
        patch.object(live_routes, "RefreshStore"),
        patch.object(live_routes, "HistorySelection"),
        app.app_context(),
        pytest.raises(ConnectionError, match="Configure shared Redis admission"),
    ):
        live_routes.LivePages.service().refresh()  # The admission guard must stop the refresh before any SDK call.
    sdk_calls.assert_not_called()  # No Mist request runs without shared request accounting.


@pytest.mark.parametrize("execution", ["manual", "fetcher"])
def test_actual_sdk_normal_and_paginated_calls_reach_admitted_transport(execution):
    """Exercise the installed SDK and its real pager without any network request."""
    import mistapi
    from mistapi.api.v1.orgs.stats import searchOrgPeerPathStats

    from src.mist.access.api.api_data_fetcher import APIDataFetcher

    with patch.object(mistapi.APISession, "_load_env"):
        session = mistapi.APISession(show_cli_notif=False)
    session._cloud_uri = "api.invalid"
    session._authenticated = True
    session._session.headers["Authorization"] = "Token independent-test-placeholder"
    client = MagicMock()
    client.eval.return_value = 1
    session._session.mount("https://", AdmittedAdapter(RequestLedger(client, "org-one"), 15))
    first, second = Response(), Response()
    first.status_code = second.status_code = 200
    first._content = json.dumps(
        {"results": [{"id": "first"}], "next": "/api/v1/orgs/org-one/stats/peer_paths?page=2"}
    ).encode()
    second._content = json.dumps({"results": [{"id": "second"}]}).encode()
    with patch("requests.adapters.HTTPAdapter.send", side_effect=[first, second]) as send:
        if execution == "manual":
            response = searchOrgPeerPathStats(session, "org-one", duration="1h", limit=1)
            result = mistapi.get_all(session, response)
        else:
            resolver = MagicMock(apisession=session)
            resolver.ConfigUtils.get_cached_or_prompted_org_id.return_value = "org-one"
            resolver.RateLimitingUtils.get_rate_limited_delay.return_value = (0, 0)
            fetcher = APIDataFetcher("Independent test", searchOrgPeerPathStats, "unused", duration="1h", limit=1)
            with (
                patch("src.mist.access.api.api_data_fetcher.SourceDependencyResolver", resolver),
                patch.object(fetcher, "_export_and_display_data"),
            ):
                assert fetcher.execute() is True
            result = fetcher.rawdata
    session._session.close()
    assert result == [{"id": "first"}, {"id": "second"}]
    assert send.call_count == client.eval.call_count == 2
    assert {call.args[3] for call in client.eval.call_args_list} == {"misthelper:api:v1:org:org-one"}


def test_site_request_uses_the_selected_organization_context() -> None:
    """Apply the selected organization ceiling to a site-scoped SDK request."""
    from types import SimpleNamespace  # Model the active application context without global state.

    from src.foundation.runtime.config.source_dependency_resolver import (
        SourceDependencyResolver,  # Read the active organization from its source owner.
    )

    client = MagicMock()  # Keep quota admission separate from Redis.
    client.eval.return_value = 1  # Admit the local quota reservation.
    context = SimpleNamespace(org_id="org-selected")  # Model the active application context.
    with patch.object(  # Supply the selected organization at the request boundary.
        SourceDependencyResolver, "_active_context", return_value=context
    ):
        RequestLedger(client).admit(site_request())  # Exercise the shared transport admission path.

    call = client.eval.call_args  # Capture the quota reservation arguments.
    assert call.args[1] == 2  # Count both credential and selected-organization buckets.
    assert call.args[3] == "misthelper:api:v1:org:org-selected"  # Preserve tenant accounting.


def test_site_request_without_organization_context_fails_closed() -> None:
    """Refuse an unscoped site request before reserving shared quota."""
    from types import SimpleNamespace  # Model the active application context without global state.

    from src.foundation.runtime.config.source_dependency_resolver import (
        SourceDependencyResolver,  # Read the active organization from its source owner.
    )

    client = MagicMock()  # Keep quota admission separate from Redis.
    context = SimpleNamespace(org_id=None)  # Model an application context without a selected tenant.
    with patch.object(  # Supply the missing organization at the request boundary.
        SourceDependencyResolver, "_active_context", return_value=context
    ):
        with pytest.raises(  # Require explicit failure before quota or network activity.
            ConnectionError, match="selected organization"
        ):
            RequestLedger(client).admit(site_request())  # Reject the request before Redis or HTTP.

    client.eval.assert_not_called()  # Do not record a request with unknown tenant scope.


def test_standalone_disables_shared_admission_even_if_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Standalone mode always disables Redis request accounting."""
    monkeypatch.setenv("MISTHELPER_STANDALONE", "true")  # Force CSV-only mode.
    monkeypatch.setenv("WAN_SHARED_ADMISSION", "true")  # Create a conflicting explicit value.
    assert RequestLedger.enabled() is False  # Standalone precedence disables Redis.


def test_redis_error_refuses_the_reservation_that_hit_it() -> None:
    """Refuse a reservation when the shared store raises, because its quota is unconfirmed."""
    store = MagicMock()  # Stand in for the shared Redis service without a network call.
    store.eval.side_effect = redis.exceptions.TimeoutError("offline")  # Simulate a Redis timeout during the check.
    ledger = RequestLedger(store)  # Build the ledger around the failing store.
    with pytest.raises(ConnectionError, match="admission store is unavailable"):  # Require an explicit refusal.
        ledger.admit(request())  # The request must stop before any Mist network access.
    assert store.eval.call_count == 1  # The failed check ran once and was not skipped.


def test_redis_error_keeps_refusing_until_a_shared_check_succeeds() -> None:
    """Refuse each later reservation until the shared store confirms one."""
    store = MagicMock()  # Stand in for the shared Redis service without a network call.
    store.eval.side_effect = [  # Fail twice, then recover on the third check.
        redis.exceptions.TimeoutError("offline"),
        redis.exceptions.TimeoutError("offline"),
        1,
    ]
    ledger = RequestLedger(store)  # Build the ledger around the recovering store.
    for _ in range(2):  # Repeat the outage check for two reservations.
        with pytest.raises(ConnectionError, match="admission store is unavailable"):  # Refuse while the store fails.
            ledger.admit(request())  # Each failed check must stop its request.
    ledger.admit(request())  # The recovered store confirms this reservation.
    assert store.eval.call_count == 3  # Every reservation performed its own shared check.
