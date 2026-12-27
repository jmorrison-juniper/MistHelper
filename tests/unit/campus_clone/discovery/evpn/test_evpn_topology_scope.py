"""Behavior tests for scope routing, site ownership evidence, and the no-write boundary of EVPN detail reads."""

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest
import requests

from src.interfaces.campus_clone.discovery.evpn.factory import READ_ONLY_SDK_FUNCTIONS, EvpnDiscoveryFactory
from src.interfaces.campus_clone.discovery.evpn.schemas.foundation.errors import EvpnDiscoveryError
from src.interfaces.campus_clone.discovery.evpn.schemas.records.scope import (
    EvpnSiteOwnership,
    EvpnTopologyScope,
)
from src.interfaces.campus_clone.discovery.evpn.schemas.records.topology import EvpnTopologySummary

ORG_ID = "11111111-2222-4333-8444-555555555555"  # Organization that owns the site and the topology
OTHER_ORG_ID = "99999999-2222-4333-8444-555555555555"  # Organization that a body or evidence must not name
SITE_ID = "77777777-2222-4333-8444-555555555555"  # Site that owns the site-scoped topology
OTHER_SITE_ID = "88888888-2222-4333-8444-555555555555"  # Site that a body or evidence must not name
TOPOLOGY_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"  # Topology that every request names
SECRET_TEXT = "SECRET-TOKEN-VALUE-789"  # Canary text that must never reach an error message
SESSION: Any = object()  # Stand-in session, because the fake read functions never use it


@dataclass
class FakeResponse:
    """Stand-in for the SDK response with the attributes that the validator reads."""

    status_code: Any = 200  # HTTP status that the fake response reports
    data: Any = None  # Body that the fake response reports


def site_body(**overrides: Any) -> dict[str, Any]:
    """Build one valid site-scoped topology body with keyword overrides."""
    body: dict[str, Any] = {
        "id": TOPOLOGY_ID,  # Identifier that matches the request
        "org_id": ORG_ID,  # Organization that matches the scope
        "site_id": SITE_ID,  # Site that matches the scope
        "for_site": True,  # Flag observed in the live site response
        "name": "site-cc",  # Printable display name
        "switches": [{"mac": "5c5b35000003", "role": "core"}],  # One valid switch member
    }
    body.update(overrides)  # Apply the case-specific fields
    return body


def org_body(**overrides: Any) -> dict[str, Any]:
    """Build one valid organization-scoped topology body with keyword overrides."""
    body: dict[str, Any] = {
        "id": TOPOLOGY_ID,  # Identifier that matches the request
        "org_id": ORG_ID,  # Organization that matches the scope
        "switches": [{"mac": "5c5b35000004", "role": "access"}],  # One valid switch member
    }
    body.update(overrides)  # Apply the case-specific fields
    return body


class RecordingReader:
    """Read function fake that records each call and returns one scripted response or raises one."""

    def __init__(self, scripted: Any) -> None:
        """Store the scripted response or exception."""
        self._scripted = scripted  # Response or exception that every call returns or raises
        self.calls: list[tuple[str, ...]] = []  # Positional arguments of each call, in call order

    def __call__(self, mist_session: Any, *identifiers: str) -> Any:
        """Record the positional identifiers and return or raise the scripted value."""
        self.calls.append(identifiers)  # Keep the call for the assertions
        if isinstance(self._scripted, Exception):  # A scripted failure is raised as the SDK would raise it
            raise self._scripted
        return self._scripted


def forbidden_list(mist_session: Any, org_id: str, **kwargs: Any) -> Any:
    """Fail the test when a detail read calls the list function."""
    raise AssertionError("detail read must not call the list function")


def build(org_reader: RecordingReader, site_reader: RecordingReader) -> Any:
    """Return a discovery whose organization and site detail reads are the given recording fakes."""
    return EvpnDiscoveryFactory.build(forbidden_list, org_reader, site_reader)  # Inject both detail reads


def site_scope(site_id: str | None = SITE_ID) -> EvpnTopologyScope:
    """Return a site-scoped topology scope for the test topology."""
    return EvpnTopologyScope(org_id=ORG_ID, topology_id=TOPOLOGY_ID, for_site=True, site_id=site_id)


def org_scope() -> EvpnTopologyScope:
    """Return an organization-scoped topology scope for the test topology."""
    return EvpnTopologyScope(org_id=ORG_ID, topology_id=TOPOLOGY_ID, for_site=False, site_id=None)


def evidence(site_id: str = SITE_ID, org_id: str = ORG_ID) -> EvpnSiteOwnership:
    """Return caller-supplied ownership evidence, defaulting to the matching site and organization."""
    return EvpnSiteOwnership(site_id=site_id, org_id=org_id)


class TestScopeRouting:
    """Each scope reads through exactly one endpoint, and a failed read never falls back to the other."""

    def test_site_scope_routes_only_to_the_site_endpoint(self) -> None:
        """A site-scoped topology is read through the site GET with the site and topology identifiers."""
        org_reader = RecordingReader(FakeResponse(data=org_body()))  # Must stay unused for site scope
        site_reader = RecordingReader(FakeResponse(data=site_body()))  # Scripted site response
        detail = build(org_reader, site_reader).read_detail(SESSION, site_scope(), evidence())

        assert site_reader.calls == [(SITE_ID, TOPOLOGY_ID)]  # One site GET with the right identifiers
        assert org_reader.calls == []  # The organization endpoint was never called
        assert detail.site_id == SITE_ID  # The record names the scoped site
        assert detail.org_id == ORG_ID  # The record names the scoped organization

    def test_organization_scope_routes_only_to_the_organization_endpoint(self) -> None:
        """An organization-scoped topology is read through the organization GET with the org and topology."""
        org_reader = RecordingReader(FakeResponse(data=org_body()))  # Scripted organization response
        site_reader = RecordingReader(FakeResponse(data=site_body()))  # Must stay unused for org scope
        detail = build(org_reader, site_reader).read_detail(SESSION, org_scope())

        assert org_reader.calls == [(ORG_ID, TOPOLOGY_ID)]  # One organization GET with the right identifiers
        assert site_reader.calls == []  # The site endpoint was never called
        assert detail.site_id is None  # An organization-scoped record names no site

    def test_site_404_is_reported_and_never_retried_on_the_organization_endpoint(self) -> None:
        """A 404 from the site endpoint raises. It does not prove absence, and no fallback read runs."""
        org_reader = RecordingReader(FakeResponse(data=org_body()))  # Must stay unused after the site 404
        site_reader = RecordingReader(FakeResponse(status_code=404))  # Site endpoint answers 404
        with pytest.raises(EvpnDiscoveryError, match="HTTP 404"):  # The 404 is reported, not suppressed
            build(org_reader, site_reader).read_detail(SESSION, site_scope(), evidence())

        assert site_reader.calls == [(SITE_ID, TOPOLOGY_ID)]  # The site endpoint was asked once
        assert org_reader.calls == []  # No fallback to the organization endpoint

    def test_site_transport_failure_is_safe_and_unchained(self) -> None:
        """A transport failure on the site endpoint carries no SDK text and no exception context."""
        failure = requests.ConnectionError(f"reset with token {SECRET_TEXT}")  # Private transport text
        site_reader = RecordingReader(failure)  # Site endpoint raises the transport failure
        with pytest.raises(EvpnDiscoveryError) as caught:  # Capture the safe error
            build(RecordingReader(FakeResponse()), site_reader).read_detail(SESSION, site_scope(), evidence())

        assert "getSiteEvpnTopology failed before a response" in str(caught.value)  # Safe operation name
        assert SECRET_TEXT not in str(caught.value)  # The private text never reaches the message
        assert caught.value.__context__ is None  # The original transport error is not chained


class TestMissingOrInconsistentScope:
    """A missing or inconsistent scope or site identity fails before any read runs."""

    def test_missing_scope_flag_from_a_summary_is_rejected(self) -> None:
        """A list summary whose for_site flag is missing cannot choose an endpoint."""
        summary = EvpnTopologySummary(
            topology_id=TOPOLOGY_ID, org_id=ORG_ID, name=None, site_id=None, for_site=None
        )  # The list gave no scope flag
        with pytest.raises(EvpnDiscoveryError, match="no for_site flag"):  # Missing flag fails the scope
            EvpnTopologyScope.from_summary(summary, ORG_ID)

    def test_site_scope_without_site_id_is_rejected(self) -> None:
        """A site-scoped topology with no site identifier fails when the scope is built."""
        with pytest.raises(EvpnDiscoveryError, match="site_id must be a string"):  # Missing site identity
            site_scope(site_id=None)

    def test_organization_scope_that_names_a_site_is_rejected(self) -> None:
        """An organization-scoped topology that names a site is inconsistent and fails when built."""
        with pytest.raises(EvpnDiscoveryError, match="must not name a site"):  # Inconsistent site identity
            EvpnTopologyScope(org_id=ORG_ID, topology_id=TOPOLOGY_ID, for_site=False, site_id=SITE_ID)

    def test_summary_from_another_organization_is_rejected(self) -> None:
        """A list summary that names another organization cannot seed a scope for the requested one."""
        summary = EvpnTopologySummary(
            topology_id=TOPOLOGY_ID, org_id=OTHER_ORG_ID, name=None, site_id=None, for_site=False
        )  # Foreign organization in the summary
        with pytest.raises(EvpnDiscoveryError, match="different organization"):  # Foreign summary rejected
            EvpnTopologyScope.from_summary(summary, ORG_ID)


class TestOwnershipEvidence:
    """A site-scoped read needs matching ownership evidence before any call runs."""

    @pytest.mark.parametrize(
        ("ownership", "message"),
        [
            (None, "needs injected site ownership evidence"),  # Missing evidence fails closed
            (evidence(site_id=OTHER_SITE_ID), "names a different site"),  # Evidence for another site
            (evidence(org_id=OTHER_ORG_ID), "names a different organization"),  # Evidence for another org
        ],
    )
    def test_missing_or_foreign_evidence_is_rejected_before_any_call(
        self,
        ownership: EvpnSiteOwnership | None,
        message: str,
    ) -> None:
        """Missing or foreign evidence raises before the site endpoint is called."""
        site_reader = RecordingReader(FakeResponse(data=site_body()))  # Must never be called
        with pytest.raises(EvpnDiscoveryError, match=message):  # The evidence check names the problem
            build(RecordingReader(FakeResponse()), site_reader).read_detail(SESSION, site_scope(), ownership)
        assert site_reader.calls == []  # No site read was sent

    def test_organization_scope_rejects_site_evidence(self) -> None:
        """Site evidence on an organization-scoped read is inconsistent and fails before any call."""
        org_reader = RecordingReader(FakeResponse(data=org_body()))  # Must never be called
        with pytest.raises(EvpnDiscoveryError, match="must not carry site ownership evidence"):  # Inconsistent
            build(org_reader, RecordingReader(FakeResponse())).read_detail(SESSION, org_scope(), evidence())
        assert org_reader.calls == []  # No organization read was sent


class TestResponseOwnership:
    """The response must name the requested organization and, for site scope, the requested site."""

    @pytest.mark.parametrize(
        ("body", "message"),
        [
            (site_body(site_id=OTHER_SITE_ID), "different site than the requested scope"),  # Foreign site
            (site_body(org_id=OTHER_ORG_ID), "org_id names a different organization"),  # Foreign org
            (site_body(site_id=None), "topology site_id must be a string"),  # Site identity missing
            (site_body(for_site=False), "does not match the requested topology scope"),  # Scope mismatch
            (site_body(for_site="yes"), "for_site must be a boolean"),  # Flag is not a boolean
            (site_body(id="bbbbbbbb-bbbb-4ccc-8ddd-eeeeeeeeeeee"), "different EVPN topology"),  # Foreign topology
        ],
    )
    def test_site_scope_rejects_inconsistent_body(self, body: dict[str, Any], message: str) -> None:
        """A site-scoped body that names another site, org, or topology, or lacks its site, is rejected."""
        with pytest.raises(EvpnDiscoveryError, match=message):  # The response identity check names the problem
            build(RecordingReader(FakeResponse()), RecordingReader(FakeResponse(data=body))).read_detail(
                SESSION, site_scope(), evidence()
            )

    def test_site_scope_accepts_body_without_for_site_flag(self) -> None:
        """The live flag is observed, not guaranteed, so a site body without the flag is still valid."""
        body = site_body()  # Start from a valid site body
        del body["for_site"]  # Remove the optional flag
        detail = build(RecordingReader(FakeResponse()), RecordingReader(FakeResponse(data=body))).read_detail(
            SESSION, site_scope(), evidence()
        )
        assert detail.site_id == SITE_ID  # The site identity still matches the scope

    def test_organization_scope_rejects_body_that_names_a_site(self) -> None:
        """An organization-scoped body that names a site is inconsistent with its scope."""
        body = org_body(site_id=SITE_ID)  # Organization body with a site identifier
        with pytest.raises(EvpnDiscoveryError, match="must not name a site"):  # Inconsistent body
            build(RecordingReader(FakeResponse(data=body)), RecordingReader(FakeResponse())).read_detail(
                SESSION, org_scope()
            )


class TestMalformedDetailInputs:
    """A malformed scope or ownership value fails on its type before any attribute read or any call."""

    @pytest.mark.parametrize(
        "scope",
        [
            None,
            "site",
            42,
            {"org_id": ORG_ID},
            object(),
            SimpleNamespace(org_id=ORG_ID, topology_id=TOPOLOGY_ID, for_site=True, site_id=SITE_ID),
        ],
    )
    def test_non_scope_values_are_rejected_before_any_read(self, scope: Any) -> None:
        """A value that is not an EvpnTopologyScope record fails before either endpoint is called."""
        org_reader = RecordingReader(FakeResponse(data=org_body()))  # Must never be called
        site_reader = RecordingReader(FakeResponse(data=site_body()))  # Must never be called
        with pytest.raises(EvpnDiscoveryError, match="scope must be an EvpnTopologyScope record"):  # Type fails
            build(org_reader, site_reader).read_detail(SESSION, scope, evidence())
        assert org_reader.calls == [] and site_reader.calls == []  # No endpoint was asked

    @pytest.mark.parametrize(
        "ownership",
        ["site", True, 42, {"site_id": SITE_ID, "org_id": ORG_ID}, SimpleNamespace(site_id=SITE_ID, org_id=ORG_ID)],
    )
    def test_non_evidence_values_are_rejected_before_any_read(self, ownership: Any) -> None:
        """Ownership evidence that is not an EvpnSiteOwnership record fails before the site endpoint runs."""
        site_reader = RecordingReader(FakeResponse(data=site_body()))  # Must never be called
        with pytest.raises(EvpnDiscoveryError, match="must be an EvpnSiteOwnership record or None"):  # Type fails
            build(RecordingReader(FakeResponse()), site_reader).read_detail(SESSION, site_scope(), ownership)
        assert site_reader.calls == []  # No site read was sent

    def test_non_evidence_value_is_rejected_on_organization_scope_too(self) -> None:
        """A malformed ownership value fails its type check even when the scope is organization-scoped."""
        org_reader = RecordingReader(FakeResponse(data=org_body()))  # Must never be called
        with pytest.raises(EvpnDiscoveryError, match="must be an EvpnSiteOwnership record or None"):  # Type fails
            build(org_reader, RecordingReader(FakeResponse())).read_detail(SESSION, org_scope(), "site")
        assert org_reader.calls == []  # No organization read was sent

    @pytest.mark.parametrize(
        ("site_id", "org_id", "message"),
        [
            (None, ORG_ID, "ownership site_id must be a string"),  # Missing site identifier
            (SITE_ID, 123, "ownership org_id must be a string"),  # Non-text organization identifier
            ("not-a-uuid", ORG_ID, "ownership site_id must be a UUID"),  # Malformed site identifier
            (SITE_ID, "", "ownership org_id must be a UUID"),  # Blank organization identifier
        ],
    )
    def test_malformed_evidence_fields_fail_when_built(self, site_id: Any, org_id: Any, message: str) -> None:
        """Evidence with a missing or malformed identifier cannot be constructed at all."""
        with pytest.raises(EvpnDiscoveryError, match=message):  # The record rejects the field
            EvpnSiteOwnership(site_id=site_id, org_id=org_id)


class TestNoWrites:
    """The discovery reaches only GET read functions, and no write function is reachable from it."""

    def test_only_get_and_list_sdk_functions_are_declared(self) -> None:
        """The declared SDK functions are the list and the two detail reads, and none of them writes."""
        assert READ_ONLY_SDK_FUNCTIONS == (
            "listOrgEvpnTopologies",
            "getOrgEvpnTopology",
            "getSiteEvpnTopology",
            "listSiteEvpnTopologies",
        )
        assert not any(
            name.startswith(("create", "update", "delete", "put", "post")) for name in READ_ONLY_SDK_FUNCTIONS
        )

    def test_each_detail_read_makes_exactly_one_read_call(self) -> None:
        """A successful site read makes one call and no other read, so no hidden write path can run."""
        org_reader = RecordingReader(FakeResponse(data=org_body()))  # Organization reader that must stay unused
        site_reader = RecordingReader(FakeResponse(data=site_body()))  # Site reader that answers once
        build(org_reader, site_reader).read_detail(SESSION, site_scope(), evidence())
        assert len(site_reader.calls) + len(org_reader.calls) == 1  # Exactly one GET was made
