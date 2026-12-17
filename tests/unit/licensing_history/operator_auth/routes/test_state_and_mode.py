"""Verify explicit licensing credential modes without a Mist connection."""

from pathlib import Path

import pytest
from flask import Flask
from jinja2 import DictLoader

from src.interfaces.portals.licensing_comparison import licensing_comparison_bp
from src.interfaces.portals.licensing_comparison.export.operator_access.credential_mode import CredentialModeResolver
from src.interfaces.portals.licensing_comparison.export.operator_access.operator_routes import RUNTIME_KEY


def test_default_mode_requires_an_operator_account() -> None:
    """An absent setting must not select the server's credentials."""
    settings = CredentialModeResolver.resolve({}, {})
    assert settings.mode == "operator"
    assert settings.ttl_seconds == 28800


def test_explicit_shared_mode_does_not_require_one_worker() -> None:
    """Keep the legacy server account available only through an explicit setting."""
    settings = CredentialModeResolver.resolve(
        {"MISTHELPER_LICENSING_CREDENTIAL_MODE": "shared_environment"}, {"WEB_CONCURRENCY": "2"}
    )
    assert settings.mode == "shared_environment"


@pytest.mark.parametrize("value", ["", "automatic", "shared", None])
def test_invalid_mode_refuses_startup(value: object) -> None:
    """A malformed mode must not silently select an account."""
    with pytest.raises(ValueError, match="invalid_credential_mode"):
        CredentialModeResolver.resolve({"MISTHELPER_LICENSING_CREDENTIAL_MODE": value}, {})


@pytest.mark.parametrize("value", ["899", "43201", "invalid", "900.5"])
def test_invalid_session_lifetime_refuses_startup(value: str) -> None:
    """Reject unsupported lifetimes before the portal creates sessions."""
    with pytest.raises(ValueError, match="invalid_session_lifetime"):
        CredentialModeResolver.resolve({}, {"MISTHELPER_OPERATOR_SESSION_TTL_SECONDS": value})


def test_application_configuration_overrides_environment() -> None:
    """Allow an application to supply its explicit deployment policy."""
    settings = CredentialModeResolver.resolve(
        {"MISTHELPER_OPERATOR_SESSION_TTL_SECONDS": 900}, {"MISTHELPER_OPERATOR_SESSION_TTL_SECONDS": "43200"}
    )
    assert settings.ttl_seconds == 900


def test_multiple_operator_workers_refuse_startup() -> None:
    """Process-local sessions cannot route between independent Gunicorn workers."""
    with pytest.raises(ValueError, match="multiple_workers_detected"):
        CredentialModeResolver.resolve({}, {"WEB_CONCURRENCY": "2"})


@pytest.mark.parametrize("available", [True, False])
def test_shared_pages_label_the_server_account_without_operator_services(tmp_path: Path, available: bool) -> None:
    """Explicit shared mode preserves the server account and never creates an operator worker."""
    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        SECRET_KEY="synthetic-key",
        DATA_DIR=str(tmp_path),
        PORTAL={"title": "MistHelper"},
        MISTHELPER_LICENSING_CREDENTIAL_MODE="shared_environment",
        APISESSION=object() if available else None,
    )
    app.jinja_loader = DictLoader({"base.html": "{% block content %}{% endblock %}"})
    runtime = None
    try:
        app.register_blueprint(licensing_comparison_bp)
        runtime = app.extensions[RUNTIME_KEY]
        assert runtime.bridge is None and runtime.maintenance is None
        with app.test_client() as client:
            response = client.get("/license-history")
            assert response.status_code == (200 if available else 503)
            html = response.get_data(as_text=True)
            assert "Shared environment session." in html
            assert ('data-testid="history-missing-session"' in html) is (not available)
            assert client.post("/operator/login").status_code == 404
            state = client.get("/license-history/state").json
            assert state["data_source"] == "shared_environment"
            assert state["state"] == ("shared" if available else "signed_out")
    finally:
        if runtime is not None:
            runtime.close()
