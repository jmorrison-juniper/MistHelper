"""Test read-only site ownership verification with simulated Mist responses."""

from dataclasses import dataclass
from traceback import format_exception
from unittest.mock import Mock

import pytest
from mistapi.api.v1.sites.sites import getSiteInfo

from src.interfaces.campus_clone.discovery.site.site_ownership import SiteOwnershipError, SiteOwnershipVerifier

SITE = "12345678-1234-1234-1234-123456789abc"
ORG = "abcdefab-cdef-abcd-efab-cdefabcdefab"
OTHER = "01234567-0123-0123-0123-0123456789ab"


@dataclass
class Response:
    """Represent the response fields returned by the Mist SDK."""

    status_code: int | None
    data: dict | list


def test_verifies_matching_site_and_organization() -> None:
    """A matching response returns the checked identifiers."""
    lookup = Mock(return_value=Response(200, {"id": SITE, "org_id": ORG}))
    result = SiteOwnershipVerifier(lookup).verify(SITE, ORG)
    assert (result.site_id, result.org_id) == (SITE, ORG)
    lookup.assert_called_once_with(SITE)


def test_sdk_lookup_uses_only_the_site_read() -> None:
    """The verifier can use the SDK site GET without a write request."""
    session = Mock()
    session.mist_get.return_value = Response(200, {"id": SITE, "org_id": ORG})
    result = SiteOwnershipVerifier(lambda site_id: getSiteInfo(session, site_id)).verify(SITE, ORG)
    assert result.org_id == ORG
    session.mist_get.assert_called_once_with(uri=f"/api/v1/sites/{SITE}", query={})
    session.mist_post.assert_not_called()
    session.mist_put.assert_not_called()
    session.mist_delete.assert_not_called()


@pytest.mark.parametrize("status", [None, 401, 403, 404, 429, 500])
def test_rejects_unsuccessful_responses(status: int | None) -> None:
    """An API failure cannot establish ownership."""
    lookup = Mock(return_value=Response(status, {"id": SITE, "org_id": ORG}))
    with pytest.raises(SiteOwnershipError, match="did not succeed"):
        SiteOwnershipVerifier(lookup).verify(SITE, ORG)


def test_rejects_missing_status() -> None:
    """A malformed response cannot establish ownership."""
    lookup = Mock(return_value=object())
    with pytest.raises(SiteOwnershipError, match="did not succeed"):
        SiteOwnershipVerifier(lookup).verify(SITE, ORG)


@pytest.mark.parametrize(
    "data",
    [
        [],
        {},
        {"id": SITE},
        {"id": SITE, "org_id": OTHER},
        {"id": OTHER, "org_id": ORG},
        {"id": SITE, "org_id": ORG, "error": "failed"},
    ],
)
def test_rejects_missing_or_mismatched_response_fields(data: dict | list) -> None:
    """Missing or different site and organization identifiers fail closed."""
    lookup = Mock(return_value=Response(200, data))
    with pytest.raises(SiteOwnershipError):
        SiteOwnershipVerifier(lookup).verify(SITE, ORG)


@pytest.mark.parametrize("site_id", ["", "../sites", SITE.replace("-", "")])
def test_rejects_invalid_site_before_lookup(site_id: str) -> None:
    """Invalid path identifiers never reach the SDK."""
    lookup = Mock()
    with pytest.raises(SiteOwnershipError, match="canonical UUID"):
        SiteOwnershipVerifier(lookup).verify(site_id, ORG)
    lookup.assert_not_called()


def test_accepts_uppercase_uuid_from_response() -> None:
    """UUID comparisons do not depend on letter case."""
    lookup = Mock(return_value=Response(200, {"id": SITE.upper(), "org_id": ORG.upper()}))
    result = SiteOwnershipVerifier(lookup).verify(SITE.upper(), ORG.upper())
    assert (result.site_id, result.org_id) == (SITE, ORG)
    lookup.assert_called_once_with(SITE)


def test_lookup_exception_does_not_expose_credentials(caplog: pytest.LogCaptureFixture) -> None:
    """A lookup exception has a safe public message and safe log output."""
    lookup = Mock(side_effect=OSError("private credential"))
    with pytest.raises(SiteOwnershipError, match="lookup failed") as caught:
        SiteOwnershipVerifier(lookup).verify(SITE, ORG)
    assert "private credential" not in str(caught.value)
    assert caught.value.__context__ is None
    assert "private credential" not in caplog.text


def test_invalid_identifier_does_not_expose_input_in_traceback() -> None:
    """Malformed response identifiers do not enter exception chains or tracebacks."""
    secret = "g" * 32
    lookup = Mock(return_value=Response(200, {"id": secret, "org_id": ORG}))
    with pytest.raises(SiteOwnershipError) as caught:
        SiteOwnershipVerifier(lookup).verify(SITE, ORG)
    assert caught.value.__context__ is None
    assert caught.value.__cause__ is None
    assert secret not in "".join(format_exception(caught.value))
