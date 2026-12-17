"""Verify shared request accounting before Mist transport."""

from types import SimpleNamespace

import pytest
import redis
from requests import Request
from requests.adapters import HTTPAdapter

from src.foundation.support.refactors.initialize_mist_session import MistSessionConfigurator
from src.interfaces.wan_performance.collection.request_admission import AdmittedAdapter, RequestLedger


class FakeRedis:
    """Capture atomic reservation arguments."""

    def __init__(self, result: int = 1) -> None:
        """Set the deterministic reservation result."""
        self.result = result  # Keep the test result explicit.
        self.arguments: tuple[object, ...] = ()  # Capture the quota keys.

    def eval(self, *arguments: object) -> int:
        """Return the configured reservation result."""
        self.arguments = arguments  # Record the script and key arguments.
        return self.result  # Return success or quota refusal.


class TestRequestAdmission:
    """Verify credentials, tenant keys, and adapter behavior."""

    def test_standalone_disables_shared_admission_even_if_explicit(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Standalone mode always disables Redis request accounting."""
        monkeypatch.setenv("MISTHELPER_STANDALONE", "true")  # Force CSV-only mode.
        monkeypatch.setenv("WAN_SHARED_ADMISSION", "true")  # Create a conflicting explicit value.
        assert RequestLedger.enabled() is False  # Standalone precedence disables Redis.

    def test_redis_timeout_disables_admission_and_continues(self) -> None:
        """An unavailable local Redis must not block a read-only Mist request."""
        request = Request(
            "GET",
            "https://mist.example/api/v1/orgs/org-one/devices",
            headers={"Authorization": "Bearer token"},
        ).prepare()  # Prepare one authenticated read.

        class OfflineRedis:
            """Return a Redis timeout for the first admission call."""

            def __init__(self) -> None:
                """Record the first Redis attempt."""
                self.calls = 0  # Track Redis calls for the disabled ledger.

            def eval(self, *_arguments: object) -> int:
                """Raise a Redis timeout instead of reserving a request."""
                self.calls += 1  # Record the failed admission attempt.
                raise redis.exceptions.TimeoutError("offline")  # Simulate the workstation Redis outage.

        offline_redis = OfflineRedis()  # Use one deterministic offline store.
        ledger = RequestLedger(offline_redis)  # Build a ledger around the failing store.
        ledger.admit(request)  # The Redis failure must continue as a plain read.
        ledger.admit(request)  # The disabled ledger must not call Redis again.
        assert offline_redis.calls == 1  # One failure permanently disables this process ledger.

    def test_ledger_hashes_auth_and_counts_org(self) -> None:
        """Store only a credential hash and include the organization bucket."""
        request = Request(
            "GET", "https://mist.example/api/v1/orgs/org-one/devices", headers={"Authorization": "Bearer secret-value"}
        ).prepare()  # Prepare one authenticated request.
        client = FakeRedis()  # Allow the reservation.
        RequestLedger(client).admit(request)  # Reserve one request.
        keys = client.arguments[2:4]  # Read the credential and organization keys.
        assert len(keys) == 2  # Count both shared limits.
        assert "org-one" in str(keys[1])  # Preserve tenant-level accounting.
        assert "secret-value" not in repr(client.arguments)  # Never store the raw token.

    @pytest.mark.parametrize("header_name", ["Authorization", "Cookie"])
    def test_bytes_and_str_credentials_share_one_bucket(self, header_name: str) -> None:
        """Key a bytes credential header like the same str value, and keep distinct values apart."""
        url = "https://mist.example/api/v1/orgs/org-one/devices"  # Use one tenant-scoped read.

        def prepare_with(value: str | bytes) -> object:  # Build a prepared request with one credential header.
            prepared = Request("GET", url).prepare()  # Start from an anonymous request.
            prepared.headers[header_name] = value  # Set the credential as str or bytes.
            return prepared  # Return the request for admission.

        str_client, bytes_client, other_client = FakeRedis(), FakeRedis(), FakeRedis()  # Isolate each reservation.
        RequestLedger(str_client).admit(prepare_with("Bearer secret-value"))  # Reserve the str credential.
        RequestLedger(bytes_client).admit(prepare_with(b"Bearer secret-value"))  # Reserve the bytes credential.
        RequestLedger(other_client).admit(prepare_with(b"Bearer other-value"))  # Reserve a different credential.
        assert str_client.arguments[2] == bytes_client.arguments[2]  # Equal credentials map to one key.
        assert str_client.arguments[2] != other_client.arguments[2]  # Different credentials stay separate.
        assert "secret-value" not in repr(bytes_client.arguments)  # Never store the raw bytes credential.

    def test_quota_refusal_stops_before_transport(self) -> None:
        """Refuse an exhausted quota before any HTTP request can run."""
        request = Request(
            "GET", "https://mist.example/api/v1/orgs/org-one/devices", headers={"Authorization": "Bearer token"}
        ).prepare()  # Prepare one request.
        ledger = RequestLedger(FakeRedis(result=0))  # Refuse the reservation.
        with pytest.raises(ConnectionError, match="quota"):  # Require explicit failure.
            ledger.admit(request)  # Stop before adapter transport.

    def test_missing_authentication_is_rejected(self) -> None:
        """Do not place anonymous callers in a shared request bucket."""
        request = Request(
            "GET", "https://mist.example/api/v1/orgs/org-one/devices"
        ).prepare()  # Prepare an anonymous request.
        with pytest.raises(ConnectionError, match="authentication"):  # Require fail-closed behavior.
            RequestLedger(FakeRedis()).admit(request)  # Refuse before accounting.

    def test_site_request_requires_organization_context(self) -> None:
        """Refuse site requests that cannot be assigned to a tenant."""
        request = Request(
            "GET", "https://mist.example/api/v1/sites/site-one/devices", headers={"Cookie": "session"}
        ).prepare()  # Prepare a site request.
        with pytest.raises(ConnectionError, match="organization"):  # Require tenant context.
            RequestLedger(FakeRedis()).admit(request)  # Refuse unsafe quota attribution.

    def test_adapter_counts_429_and_initializer_selects_shared_adapter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Stop after HTTP 429 and wire shared admission into session setup."""
        request = Request(
            "GET", "https://mist.example/api/v1/orgs/org-one/devices", headers={"Authorization": "Bearer token"}
        ).prepare()  # Prepare one request.
        closed: list[bool] = []  # Record response cleanup.
        monkeypatch.setattr(
            HTTPAdapter,
            "send",
            lambda *args, **kwargs: SimpleNamespace(status_code=429, close=lambda: closed.append(True)),
        )  # Mock one 429 response.
        with pytest.raises(ConnectionError, match="429"):  # Require no hidden retry.
            AdmittedAdapter(RequestLedger(FakeRedis()), 5).send(request)  # Count then stop the response.
        assert closed == [True]  # Release the rate-limit response.
        monkeypatch.setattr(RequestLedger, "enabled", staticmethod(lambda: True))  # Enable shared accounting.
        ledger = RequestLedger(FakeRedis())  # Use an isolated ledger.
        monkeypatch.setattr(
            RequestLedger, "connect", classmethod(lambda cls, org_id=None: ledger)
        )  # Inject the ledger.
        adapter = MistSessionConfigurator._build_timeout_adapter(5)  # Use the session configuration seam.
        assert isinstance(adapter, AdmittedAdapter)  # Verify the shared transport adapter.
