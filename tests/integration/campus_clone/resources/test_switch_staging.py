"""Exercise the private switch template operation without contacting a Mist cloud."""

import json
import logging
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest
import requests
from mistapi import APISession
from mistapi.__api_request import APIRequest

from src.interfaces.campus_clone.domain.selection import SiteScope
from src.mist.access.auth.operator.identity.identity import OperatorIdentity
from src.mist.access.auth.operator.worker.campus.staging import SwitchStaging
from src.mist.access.auth.operator.worker.campus.staging.schema import Allocation, SwitchRequest

USER, MSP, PROD, WEST, LAB, EAST, FLOOR, NEW, OTHER = (str(UUID(int=index)) for index in range(1, 10))
SOURCE = SiteScope(PROD, WEST)
TARGET = SiteScope(LAB, EAST)
POOL = Allocation("10.0.0.0/24", "172.20.0.0/22", "172.20.0.0/24")
REQUEST = SwitchRequest(MSP, SOURCE, TARGET, "lab-floor", POOL)
DESTINATION = f"/api/v1/orgs/{LAB}/networktemplates"
TRANSLATED = {"name": "lab-floor", "networks": {"users": {"vlan_id": 40, "subnet": "172.20.1.0/24"}}}


class Cloud:
    """Keep two organizations, one assignment, and an independent destination inventory."""

    def __init__(self) -> None:
        """Use the real SDK functions and replace only their transport."""
        self.session = Mock(spec=APISession)
        self.session._session = requests.Session()
        self.session._MAX_429_RETRIES = 3
        self.session.mist_get.side_effect = self.read
        self.session.mist_post.side_effect = self.create
        self.identity = OperatorIdentity(USER, "operator@example.invalid", {}, True)
        self.grant = {"scope": "msp", "msp_id": MSP, "role": "admin"}
        self.detail = {"id": FLOOR, "org_id": PROD, "name": "floor"}
        self.detail["networks"] = {"users": {"vlan_id": 40, "subnet": "10.0.0.0/24"}}
        self.target: list[dict[str, object]] = []
        self.lab_site = {"id": EAST, "org_id": LAB}
        self.derived = [{"id": FLOOR, "org_id": PROD}]
        self.paths: list[str] = []
        self.staging = SwitchStaging(self.session, self.identity)

    def read(self, uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Refuse any path outside the selected MSP and both sites."""
        self.paths.append(uri)
        rows = {
            "/api/v1/self": {"id": USER, "email": self.identity.email, "privileges": [self.grant]},
            f"/api/v1/msps/{MSP}/orgs": [
                {"id": PROD, "msp_id": MSP, "name": "Production"},
                {"id": LAB, "msp_id": MSP, "name": "Test"},
            ],
            f"/api/v1/orgs/{PROD}/sites": [{"id": WEST, "org_id": PROD, "name": "West"}],
            f"/api/v1/orgs/{LAB}/sites": [{"id": EAST, "org_id": LAB, "name": "East"}],
            f"/api/v1/sites/{WEST}": {"id": WEST, "org_id": PROD, "networktemplate_id": FLOOR},
            f"/api/v1/sites/{EAST}": self.lab_site,
            f"/api/v1/sites/{WEST}/networktemplates/derived": self.derived,
            f"/api/v1/orgs/{PROD}/networktemplates/{FLOOR}": self.detail,
            DESTINATION: self.target,
            f"{DESTINATION}/{NEW}": self.target[0] if self.target else None,
        }
        data = rows[uri]
        total = len(data) if isinstance(data, list) else 1
        headers = {"X-Page-Page": "1", "X-Page-Limit": (query or {}).get("limit", "100"), "X-Page-Total": str(total)}
        return SimpleNamespace(status_code=200, proxy_error=False, headers=headers, data=data, next=None)

    def create(self, uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Prove that a single POST uses the translated body and never attaches a device."""
        assert self.paths[-1] == uri == DESTINATION
        assert self.session._MAX_429_RETRIES == self.session._session.max_redirects == 0
        assert body == TRANSLATED
        row = {"org_id": LAB, "id": NEW, **body}
        self.target.append(row)
        return SimpleNamespace(status_code=200, proxy_error=False, data=row, next=None)


def test_one_unattached_template(caplog: pytest.LogCaptureFixture) -> None:
    """Check both selected scopes, the exact body, and independent read-back."""
    caplog.set_level(logging.DEBUG)
    cloud = Cloud()
    review = cloud.staging.prepare(REQUEST)
    assert review.source == ("Production", "West") and review.destination == ("Test", "East")
    assert review.source_template == (FLOOR, "floor")
    assert review.request == REQUEST and json.loads(review.body) == TRANSLATED
    assert review.prefixes == (("10.0.0.0/24", "172.20.1.0/24"),)
    assert "another client" in review.warning.lower()
    cloud.session.mist_post.assert_not_called()
    assert cloud.staging.apply(review, "CONFIRM") == "created"
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    cloud.session.mist_post.assert_called_once_with(uri=DESTINATION, body=TRANSLATED)
    assert cloud.paths.count(DESTINATION) == 3 and f"{DESTINATION}/{NEW}" in cloud.paths
    assert cloud.session._MAX_429_RETRIES == 3 and cloud.session._session.max_redirects == 30
    assert {method[0] for method in cloud.session.method_calls} == {"mist_get", "mist_post"}
    assert all(value not in caplog.text for value in (MSP, USER, WEST, LAB, FLOOR, "172.20.", "lab-floor"))


@pytest.mark.parametrize("case", ["same-org", "same-site", "path", "name", "empty", "none"])
def test_invalid_request_never_reaches_the_cloud(case: str) -> None:
    """Reject reused identifiers, invalid paths, and missing lab inputs at construction."""
    changes = {
        "same-org": {"destination": SiteScope(PROD, EAST)},
        "same-site": {"destination": SiteScope(LAB, WEST)},
        "path": {"msp": "../private"},
        "name": {"name": "floor"},
        "empty": {"name": ""},
        "none": {"allocation": None},
    }
    with pytest.raises(ValueError):
        replace(REQUEST, **changes[case])


@pytest.mark.parametrize("case", ["existing", "secret", "no-role", "ambiguous", "foreign", "incomplete"])
def test_invalid_initial_review(case: str) -> None:
    """Withhold the review if a name, role, assignment, page, or setting is unsafe."""
    cloud = Cloud()
    if case == "existing":
        cloud.target.append({"name": "Lab-Floor", "id": OTHER, "org_id": LAB})
    elif case == "secret":
        cloud.detail["additional_config_cmds"] = ["private-marker"]
    elif case == "no-role":
        cloud.grant["role"] = "read"
    elif case == "ambiguous":
        cloud.derived.clear()
    elif case == "foreign":
        cloud.detail["org_id"] = LAB
    else:
        cloud.target.append({"id": NEW, "org_id": LAB})
    with pytest.raises(ValueError, match="Check the MSP grant") as failure:
        cloud.staging.prepare(REQUEST)
    assert failure.value.__context__ is None
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("assignment", [OTHER, None])
def test_changed_site_assignment_blocks_submission(assignment: str | None) -> None:
    """Do not treat an omitted field and an explicit null as identical evidence."""
    cloud = Cloud()
    review = cloud.staging.prepare(REQUEST)
    cloud.lab_site["networktemplate_id"] = assignment
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    cloud.session.mist_post.assert_not_called()


def test_attachment_after_post_requires_reconciliation() -> None:
    """A matching template must not hide an unexpected change to its destination site."""
    cloud = Cloud()

    def attach(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Simulate an external assignment between submission and verification."""
        cloud.lab_site["networktemplate_id"] = NEW
        return cloud.create(uri, body)

    cloud.session.mist_post.side_effect = attach
    review = cloud.staging.prepare(REQUEST)
    assert cloud.staging.apply(review, "CONFIRM") == "unknown"
    cloud.session.mist_post.assert_called_once_with(uri=DESTINATION, body=TRANSLATED)


@pytest.mark.parametrize("case", ["missing-page", "no-template", "empty-template", "invalid-response"])
def test_review_requires_complete_evidence(case: str) -> None:
    """Missing inventory, missing assignments, and empty source settings cannot support a create."""
    cloud = Cloud()

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Change only the requested evidence to distinguish refusals from transport failures."""
        reply = cloud.read(uri, query)
        if case == "missing-page" and uri == DESTINATION:
            reply.headers = {}
        if case == "no-template" and uri == f"/api/v1/sites/{WEST}":
            del reply.data["networktemplate_id"]
        if case == "invalid-response" and uri == f"/api/v1/sites/{EAST}":
            reply.data = []
        return reply

    cloud.session.mist_get.side_effect = read
    if case == "empty-template":
        cloud.detail["networks"] = {}
    with pytest.raises(ValueError, match="Check the MSP grant"):
        cloud.staging.prepare(REQUEST)
    cloud.session.mist_post.assert_not_called()


def test_review_expires_during_final_check(monkeypatch: pytest.MonkeyPatch) -> None:
    """A slow inventory refresh must not extend the original approval lifetime."""
    clock = Mock(side_effect=[1.0, 2.0, 300.0, 301.0])
    monkeypatch.setattr("src.mist.access.auth.operator.worker.campus.staging.monotonic", clock)
    cloud = Cloud()
    review = cloud.staging.prepare(REQUEST)
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    assert cloud.paths.count(DESTINATION) == 2
    cloud.session.mist_post.assert_not_called()


def test_review_cannot_cross_workers() -> None:
    """Even identical display data cannot identify a pending approval from another session."""
    first, second = Cloud(), Cloud()
    review = first.staging.prepare(REQUEST)
    other = second.staging.prepare(REQUEST)
    assert other == review
    assert second.staging.apply(review, "CONFIRM") == "blocked"
    assert second.staging.apply(other, "CONFIRM") == "blocked"
    second.session.mist_post.assert_not_called()


@pytest.mark.parametrize("answer", ["", None, "confirm", " CONFIRM", "CONFIRM ", "CONFIRM\n"])
def test_wrong_answer_consumes_review(answer: object) -> None:
    """Refuse padded answers and prevent a second attempt."""
    cloud = Cloud()
    review = cloud.staging.prepare(REQUEST)
    assert cloud.staging.apply(review, answer) == "blocked"
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("change", ["role", "source", "collision", "derived", "inventory", "retry"])
def test_preflight_changes_prevent_submission(change: str) -> None:
    """A previous valid review must not outlive any of its evidence."""
    cloud = Cloud()
    review = cloud.staging.prepare(REQUEST)
    if change == "role":
        cloud.grant["role"] = "read"
    elif change == "source":
        cloud.detail["networks"]["users"]["vlan_id"] = 42
    elif change == "derived":
        cloud.derived.append({"id": OTHER, "org_id": PROD})
    elif change == "retry":
        cloud.session._session.mount("https://", requests.adapters.HTTPAdapter(max_retries=2))
    else:
        name = "LAB-Floor" if change == "collision" else "neighbor"
        cloud.target.append({"name": name, "id": OTHER, "org_id": LAB})
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["duplicate", "wrong-org", "changed", "reused"])
def test_read_back_requires_a_unique_new_object(case: str) -> None:
    """Detect a race after the final check without a retry, deletion, or repair."""
    cloud = Cloud()
    if case == "reused":
        cloud.target.append({"id": NEW, "name": "existing", "org_id": LAB})
    review = cloud.staging.prepare(REQUEST)

    def race(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Change the observed result independently from the create reply."""
        reply = cloud.create(uri, body)
        if case == "duplicate":
            cloud.target.append({**reply.data, "id": OTHER})
        elif case == "wrong-org":
            reply.data = {**reply.data, "org_id": PROD}
        elif case == "changed":
            cloud.target[0] = {**reply.data, "networks": {}}
        return reply

    cloud.session.mist_post.side_effect = race
    assert cloud.staging.apply(review, "CONFIRM") == "unknown"
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    with pytest.raises(ValueError, match="uncertain"):
        cloud.staging.prepare(REQUEST)
    cloud.session.mist_post.assert_called_once_with(uri=DESTINATION, body=TRANSLATED)


@pytest.mark.parametrize("status", [400, 403, 429, 500, None])
def test_submission_failure_never_retries(status: int | None) -> None:
    """Report unknown results separately from a definite rejection."""
    cloud = Cloud()
    review = cloud.staging.prepare(REQUEST)
    response = SimpleNamespace(status_code=status, proxy_error=False, data={}, next=None)
    cloud.session.mist_post.side_effect = [response if status else requests.Timeout("private")]
    assert cloud.staging.apply(review, "CONFIRM") == ("failed" if status in (400, 403) else "unknown")
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    assert cloud.session._MAX_429_RETRIES == 3 and cloud.session._session.max_redirects == 30
    cloud.session.mist_post.assert_called_once_with(uri=DESTINATION, body=TRANSLATED)


@pytest.mark.parametrize("status", [307, 308, 429, 500, 200, 400])
def test_real_sdk_never_repeats_post(status: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """Check the real request loop and redirect handling without a network connection."""
    cloud = Cloud()
    sdk = APIRequest()
    sdk._cloud_uri = "api.example.invalid"
    sdk._session.trust_env = False
    monkeypatch.setattr(sdk, "mist_get", cloud.read)
    response = requests.Response()
    response.status_code = status
    response.headers["Location"] = "https://other.example.invalid/forbidden"
    response._content = b"not-json" if status == 200 else b""
    response.url = f"https://api.example.invalid{DESTINATION}"
    send = Mock(return_value=response)
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    staging = SwitchStaging(sdk, cloud.identity)
    review = staging.prepare(REQUEST)
    assert staging.apply(review, "CONFIRM") == ("failed" if status == 400 else "unknown")
    assert send.call_count == 1
    sent = send.call_args.args[0]
    assert sent.method == "POST" and sent.url == response.url
    assert json.loads(sent.body) == TRANSLATED
    assert sdk._MAX_429_RETRIES == 3 and sdk._session.max_redirects == 30


def test_sdk_success_needs_matching_read_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify a successful SDK POST and a second, independent destination observation."""
    cloud = Cloud()
    sdk = APIRequest()
    sdk._cloud_uri = "api.example.invalid"
    sdk._session.trust_env = False
    monkeypatch.setattr(sdk, "mist_get", cloud.read)

    def accept(request: requests.PreparedRequest, **_kwargs: object) -> requests.Response:
        """Store a synthetic new object so the subsequent GET reads what the SDK sent."""
        assert request.method == "POST" and request.url == f"https://api.example.invalid{DESTINATION}"
        assert isinstance(request.body, bytes) and json.loads(request.body) == TRANSLATED
        cloud.target.append({"id": NEW, "org_id": LAB, **TRANSLATED})
        response = requests.Response()
        response.status_code, response.url, response.request = 200, request.url, request
        response._content = json.dumps(cloud.target[0]).encode()
        return response

    send = Mock(side_effect=accept)
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    staging = SwitchStaging(sdk, cloud.identity)
    assert staging.apply(staging.prepare(REQUEST), "CONFIRM") == "created"
    assert send.call_count == 1 and cloud.paths[-1] == f"{DESTINATION}/{NEW}"
