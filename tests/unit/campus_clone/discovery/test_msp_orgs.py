"""Behavior tests for read-only MSP organization discovery with injected fake responses."""

import ast
import sys
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import requests

from src.interfaces.campus_clone.discovery.msp_orgs import behavior
from src.interfaces.campus_clone.discovery.msp_orgs.composition import MspOrgDiscoveryComposition
from src.interfaces.campus_clone.discovery.msp_orgs.schema.errors import MspOrgDiscoveryError
from src.interfaces.campus_clone.discovery.msp_orgs.schema.records import MspOrgDiscoveryResult

MSP_ID = "11111111-2222-4333-8444-555555555555"  # Valid MSP ID that every test request uses
ORG_A = "aaaaaaaa-0000-4000-8000-000000000001"  # First organization ID in the fake responses
ORG_B = "aaaaaaaa-0000-4000-8000-000000000002"  # Second organization ID in the fake responses
GROUP_ID = "bbbbbbbb-0000-4000-8000-000000000003"  # Organization group ID in the fake responses
SESSION = object()  # Stand-in session object that the tests check is passed through unchanged
BEHAVIOR_PACKAGE = "src.interfaces.campus_clone.discovery.msp_orgs.behavior"  # Package that holds the behavior modules
SCHEMA_PREFIX = (
    "src.interfaces.campus_clone.discovery.msp_orgs.schema"  # The only project package a behavior module uses
)
ALLOWED_THIRD_PARTY = frozenset({"requests"})  # The only non-stdlib package that a behavior module may import
DYNAMIC_IMPORT_NAMES = frozenset({"import_module", "__import__"})  # Calls that import a module by a runtime name


@dataclass
class FakeResponse:
    """Stand-in for the SDK response with the attributes that the validator reads."""

    status_code: Any = 200  # HTTP status that the fake response reports
    data: Any = field(default_factory=list)  # Body that the fake response reports
    next: Any = None  # Next-page marker that the fake response reports
    headers: Any = None  # Explicit paging evidence, or generated evidence for a single page

    def __post_init__(self) -> None:
        """Supply consistent paging headers for the existing single-page test cases."""
        if self.headers is None:
            count = len(self.data) if isinstance(self.data, list) else 0
            self.headers = {"X-Page-Limit": "1000", "X-Page-Page": "1", "X-Page-Total": str(count)}


class RecordingListFunction:
    """Fake read function that records each call and returns a canned response or raises a canned error."""

    def __init__(self, outcome: object) -> None:
        """Store the response or the exception that each call returns or raises."""
        self.outcome = outcome  # Canned response or exception object
        self.calls: list[tuple[object, str]] = []  # Every (session, msp_id) pair that the discovery sent

    def __call__(self, mist_session: object, msp_id: str) -> object:
        """Record the call, then raise the canned exception or return the canned response."""
        self.calls.append((mist_session, msp_id))  # Keep the arguments for the assertions
        if isinstance(self.outcome, Exception):  # Simulate a transport or SDK failure
            raise self.outcome
        return self.outcome


def discover_with(outcome: object) -> tuple[MspOrgDiscoveryResult, RecordingListFunction]:
    """Run one discovery against a canned outcome and return the result with its recorded calls."""
    fake = RecordingListFunction(outcome)  # Build the fake read function
    result = MspOrgDiscoveryComposition(list_function=fake).discovery().discover(SESSION, MSP_ID)  # Run once
    return result, fake


def org_entry(**overrides: Any) -> dict[str, Any]:
    """Build one valid organization entry, with keyword overrides for the case under test."""
    entry: dict[str, Any] = {"id": ORG_A, "name": "Org Alpha", "msp_id": MSP_ID, "orggroup_ids": [GROUP_ID]}
    entry.update(overrides)  # Apply the case-specific fields
    return entry


def test_success_returns_records_with_one_read_call() -> None:
    """A valid 200 response returns each organization and sends exactly one read call."""
    response = FakeResponse(data=[org_entry(), org_entry(id=ORG_B, name="Org Beta")])
    result, fake = discover_with(response)
    assert [org.org_id for org in result.orgs] == [ORG_A, ORG_B]
    assert result.orgs[0].msp_id_reported is True
    assert result.orgs[0].orggroup_ids == (GROUP_ID,)
    assert fake.calls == [(SESSION, MSP_ID)]


def test_result_lists_unproven_claims() -> None:
    """The result names the claims that one response cannot prove."""
    result, _ = discover_with(FakeResponse(data=[org_entry()]))
    assert "pagination completeness" in result.not_proven
    assert "source and destination membership" in result.not_proven


def test_missing_metadata_is_recorded_as_missing() -> None:
    """An entry without owner or group metadata gets None and False, not a guessed value."""
    entry = {"id": ORG_A, "name": "Org Alpha"}
    result, _ = discover_with(FakeResponse(data=[entry]))
    assert result.orgs[0].msp_id_reported is False
    assert result.orgs[0].orggroup_ids is None


def test_empty_valid_response_returns_no_orgs() -> None:
    """An empty JSON array is a valid result with zero organizations."""
    result, _ = discover_with(FakeResponse(data=[]))
    assert result.orgs == ()


@pytest.mark.parametrize("bad_msp_id", ["", "   ", "not-a-uuid", "11111111/2222", None])
def test_invalid_msp_id_is_rejected_before_any_call(bad_msp_id: Any) -> None:
    """A malformed MSP ID fails before the read function runs."""
    fake = RecordingListFunction(FakeResponse(data=[]))
    with pytest.raises(MspOrgDiscoveryError, match="msp_id"):
        MspOrgDiscoveryComposition(list_function=fake).discovery().discover(SESSION, bad_msp_id)
    assert fake.calls == []


@pytest.mark.parametrize("status", [400, 403, 429, 500, 503])
def test_http_error_status_is_rejected_without_body_text(status: int) -> None:
    """A 4xx or 5xx status fails and the message names only the status code."""
    response = FakeResponse(status_code=status, data={"detail": "tenant-secret-text"})
    with pytest.raises(MspOrgDiscoveryError, match=f"HTTP {status}") as info:
        discover_with(response)
    assert "tenant-secret-text" not in str(info.value)


@pytest.mark.parametrize("status", [None, True, "200", 204])
def test_missing_or_non_200_status_is_rejected(status: Any) -> None:
    """A missing, non-integer, or non-200 status never counts as success."""
    with pytest.raises(MspOrgDiscoveryError, match="status"):
        discover_with(FakeResponse(status_code=status, data=[org_entry()]))


@pytest.mark.parametrize("body", [{}, None, "text"])
def test_non_list_body_is_rejected(body: Any) -> None:
    """A body that is not a JSON array fails instead of becoming an empty list."""
    with pytest.raises(MspOrgDiscoveryError, match="list of organizations"):
        discover_with(FakeResponse(data=body))


def test_next_page_marker_is_rejected() -> None:
    """A next-page marker that contradicts the headers fails before any continuation."""
    with pytest.raises(MspOrgDiscoveryError, match="paging"):
        discover_with(FakeResponse(data=[org_entry()], next="https://example.invalid/next"))


def _page(number: int, total: int, rows: list[object], next_link: object = None) -> FakeResponse:
    """Build one page with explicit synthetic paging headers."""
    headers = {"X-Page-Limit": "1", "X-Page-Page": str(number), "X-Page-Total": str(total)}
    return FakeResponse(data=rows, next=next_link, headers=headers)


def test_reads_each_verified_msp_organization_page() -> None:
    """Keep ordered rows only after the SDK continuation returns the complete declared list."""
    link = f"/api/v1/msps/{MSP_ID}/orgs?page=2"
    first = _page(1, 2, [org_entry()], link)
    second = _page(2, 2, [org_entry(id=ORG_B, name="Org Beta")])
    calls: list[tuple[object, object]] = []

    def next_page(session: object, previous: object) -> object:
        """Record the exact preceding response and return the final page."""
        calls.append((session, previous))
        return second

    reader = MspOrgDiscoveryComposition(list_function=RecordingListFunction(first), next_function=next_page).discovery()
    result = reader.discover(SESSION, MSP_ID)
    assert [org.org_id for org in result.orgs] == [ORG_A, ORG_B]
    assert calls == [(SESSION, first)]


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-Page-Limit": "1", "X-Page-Page": "1"},
        {"X-Page-Limit": "0", "X-Page-Page": "1", "X-Page-Total": "1"},
        {"X-Page-Limit": "1", "X-Page-Page": "2", "X-Page-Total": "1"},
        {"X-Page-Limit": "1", "X-Page-Page": "1", "X-Page-Total": "2"},
        {"X-Page-Limit": "1", "X-Page-Page": "1", "X-Page-Total": "1001"},
        {"X-Page-Limit": "1001", "X-Page-Page": "1", "X-Page-Total": "1"},
        {"X-Page-Limit": "1000", "X-Page-Page": "1", "X-Page-Total": "100001"},
        {"X-Page-Limit": "1", "X-Page-Page": "1", "X-Page-Total": " 1"},
    ],
)
def test_refuses_missing_or_inconsistent_paging_evidence(headers: dict[str, str]) -> None:
    """Reject missing, malformed, or contradictory paging evidence without returning rows."""
    with pytest.raises(MspOrgDiscoveryError):
        discover_with(FakeResponse(data=[org_entry()], headers=headers))


@pytest.mark.parametrize("kind", ["status", "page", "limit", "total", "duplicate", "missing"])
def test_refuses_incomplete_later_page(kind: str) -> None:
    """Discard the first page when a later page fails or breaks a snapshot invariant."""
    first = _page(1, 2, [org_entry()], f"/api/v1/msps/{MSP_ID}/orgs?page=2")
    second = _page(2, 2, [org_entry(id=ORG_B, name="Org Beta")])
    if kind == "status":
        second.status_code = 503
    elif kind == "page":
        second.headers["X-Page-Page"] = "3"
    elif kind == "limit":
        second.headers["X-Page-Limit"] = "2"
    elif kind == "total":
        second.headers["X-Page-Total"] = "3"
    elif kind == "duplicate":
        second.data = [org_entry()]
    else:
        second.data = []
    reader = MspOrgDiscoveryComposition(
        list_function=RecordingListFunction(first), next_function=lambda session, response: second
    ).discovery()
    with pytest.raises(MspOrgDiscoveryError):
        reader.discover(SESSION, MSP_ID)


@pytest.mark.parametrize(
    "link",
    [
        "https://example.invalid/api/v1/msps/x/orgs?page=2",
        "/api/v1/msps/other/orgs?page=2",
        "//example.invalid/x",
        "//[private-host/orgs?page=2",
        f"/api/v1/msps/{MSP_ID}/orgs",
        f"/api/v1/msps/{MSP_ID}/orgs?page=2#fragment",
    ],
)
def test_refuses_unsafe_continuation_before_the_sdk_call(link: str) -> None:
    """Reject a continuation outside the selected MSP before a request can follow it."""
    first = _page(1, 2, [org_entry()], link)
    calls: list[object] = []
    reader = MspOrgDiscoveryComposition(
        list_function=RecordingListFunction(first), next_function=lambda session, response: calls.append(response)
    ).discovery()
    with pytest.raises(MspOrgDiscoveryError) as failure:
        reader.discover(SESSION, MSP_ID)
    assert failure.value.__context__ is None
    assert calls == []


def test_refuses_a_repeated_continuation() -> None:
    """A repeated link cannot request the third page even if the headers advance."""
    link = f"/api/v1/msps/{MSP_ID}/orgs?page=2"
    first = _page(1, 3, [org_entry()], link)
    second = _page(2, 3, [org_entry(id=ORG_B, name="Org Beta")], link)
    calls: list[object] = []

    def next_page(session: object, response: object) -> object:
        """Return the second page and record any attempted third request."""
        calls.append(response)
        return second

    reader = MspOrgDiscoveryComposition(list_function=RecordingListFunction(first), next_function=next_page).discovery()
    with pytest.raises(MspOrgDiscoveryError, match="repeated"):
        reader.discover(SESSION, MSP_ID)
    assert calls == [first]


@pytest.mark.parametrize("failure", [requests.Timeout, requests.ConnectionError])
def test_continuation_transport_failure_discards_sensitive_error(failure: type[Exception]) -> None:
    """A transport failure returns no partial list or private exception text."""
    first = _page(1, 2, [org_entry()], f"/api/v1/msps/{MSP_ID}/orgs?page=2")

    def next_page(session: object, response: object) -> object:
        """Raise a synthetic transport failure that contains private text."""
        raise failure("private-continuation-detail")

    reader = MspOrgDiscoveryComposition(list_function=RecordingListFunction(first), next_function=next_page).discovery()
    with pytest.raises(MspOrgDiscoveryError) as info:
        reader.discover(SESSION, MSP_ID)
    assert "private-continuation-detail" not in "".join(traceback.format_exception(info.value))


def test_refuses_oversized_page_before_record_parsing() -> None:
    """A body larger than the maximum page size fails before its records are parsed."""
    response = FakeResponse(
        data=[None] * 1001, headers={"X-Page-Limit": "1000", "X-Page-Page": "1", "X-Page-Total": "1001"}
    )
    with pytest.raises(MspOrgDiscoveryError, match="page size"):
        discover_with(response)


def test_transport_error_is_converted_without_its_text_or_chain() -> None:
    """A transport failure raises the safe error with no cause, no context, and no secret in the traceback."""
    secret = "token-value-123"  # Fake credential that the SDK message might contain
    with pytest.raises(MspOrgDiscoveryError, match="before a response") as info:
        discover_with(requests.ConnectionError(f"https://api.example.invalid?token={secret}"))
    assert info.value.__cause__ is None
    assert info.value.__context__ is None
    assert secret not in "".join(traceback.format_exception(info.value))


def test_connection_timeout_is_converted_without_its_text_or_chain() -> None:
    """A connection timeout raises the safe error with no cause, no context, and no secret in the traceback."""
    secret = "timeout-token-value-456"  # Fake credential that a timeout message might contain
    fake = RecordingListFunction(requests.exceptions.Timeout(f"https://api.example.invalid?token={secret}"))
    with pytest.raises(MspOrgDiscoveryError, match="before a response") as info:
        MspOrgDiscoveryComposition(list_function=fake).discovery().discover(SESSION, MSP_ID)
    assert info.value.__cause__ is None
    assert info.value.__context__ is None
    assert secret not in "".join(traceback.format_exception(info.value))
    assert fake.calls == [(SESSION, MSP_ID)]  # The timeout ends the discovery after one call


def test_non_transport_exception_is_not_swallowed() -> None:
    """An error that is not a transport failure propagates unchanged instead of becoming a safe error."""
    with pytest.raises(RuntimeError, match="unexpected"):
        discover_with(RuntimeError("unexpected parser failure"))


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ("not-an-object", "must be an object"),
        (org_entry(id="not-a-uuid"), "entry 1 id must be a UUID"),
        (org_entry(name="   "), "entry 1 name must be nonblank"),
        (org_entry(msp_id=True), "entry 1 msp_id must be a string"),
        (org_entry(msp_id="33333333-2222-4333-8444-555555555555"), "different MSP owner"),
        (org_entry(orggroup_ids="not-a-list"), "orggroup_ids must be a list"),
        (org_entry(orggroup_ids=["bad-group"]), "orggroup id must be a UUID"),
    ],
)
def test_malformed_entry_is_rejected(entry: Any, message: str) -> None:
    """Each malformed or mismatched organization entry fails with a message that names the field."""
    with pytest.raises(MspOrgDiscoveryError, match=message):
        discover_with(FakeResponse(data=[entry]))


def test_duplicate_org_id_is_rejected_case_insensitively() -> None:
    """A repeated organization ID fails, even when only the letter case differs."""
    entries = [org_entry(), org_entry(id=ORG_A.upper())]
    with pytest.raises(MspOrgDiscoveryError, match="entry 2 repeats an earlier organization ID"):
        discover_with(FakeResponse(data=entries))


def resolve_from_target(package: str, node: ast.ImportFrom) -> str | None:
    """Return the absolute module that a from-import names, or None when a relative import leaves the root."""
    if node.level == 0:  # An absolute import already names its target
        return node.module
    package_parts = package.split(".")  # Start from the package that holds the importing module
    kept_count = len(package_parts) - (node.level - 1)  # Each extra dot climbs one package upward
    if kept_count < 1:  # Climbing past the root package cannot resolve to a real module
        return None
    target_parts = package_parts[:kept_count]  # Keep the packages that remain after climbing
    if node.module:  # A named target adds its dotted path under the climbed package
        target_parts.append(node.module)
    return ".".join(target_parts)


def reason_for_module(module_name: str) -> str | None:
    """Return why a behavior module must not import this name, or None when the import is allowed."""
    top_level = module_name.split(".")[0]  # The first segment decides whether the import is project, stdlib, or other
    if top_level == "src":  # Project imports are allowed only inside the MSP schema package
        if module_name == SCHEMA_PREFIX or module_name.startswith(SCHEMA_PREFIX + "."):
            return None  # The schema package is the typed boundary between modules
        return f"project import outside the MSP schema: {module_name}"
    if top_level in sys.stdlib_module_names or top_level in ALLOWED_THIRD_PARTY:  # Standard library and requests
        return None
    return f"import of a package that is not allowed: {module_name}"


def call_name(call: ast.Call) -> str | None:
    """Return the simple name of a call, for both a bare name and an attribute such as importlib.import_module."""
    if isinstance(call.func, ast.Name):  # A bare call such as __import__(...)
        return call.func.id
    if isinstance(call.func, ast.Attribute):  # A method call such as importlib.import_module(...)
        return call.func.attr
    return None


def find_boundary_violations(source: str, package: str = BEHAVIOR_PACKAGE) -> list[str]:
    """Return one message for each import in the source that a behavior module must not make."""
    violations: list[str] = []  # Collect every forbidden import in source order
    for node in ast.walk(ast.parse(source)):  # Visit each node, including imports inside functions
        if isinstance(node, ast.Import):  # Covers import x, import x.y, and import x as y
            for alias in node.names:  # Check each imported name on its own
                _add_reason(violations, reason_for_module(alias.name))
        elif isinstance(node, ast.ImportFrom):  # Covers from x import y and every relative form
            target = resolve_from_target(package, node)  # Turn a relative import into an absolute name
            if target is None:  # A relative import that climbs past the root cannot be allowed
                violations.append(f"relative import climbs past the package root: level {node.level}")
            else:  # The named package executes on import, so it must pass the same rule
                _add_reason(violations, reason_for_module(target))
        elif isinstance(node, ast.Call) and call_name(node) in DYNAMIC_IMPORT_NAMES:  # Runtime import calls
            _add_dynamic_reason(violations, node)  # A runtime name is checked or refused
    return violations


def _add_reason(violations: list[str], reason: str | None) -> None:
    """Append the reason when a rule refused the import."""
    if reason is not None:  # Only a refused import adds a violation
        violations.append(reason)


def _add_dynamic_reason(violations: list[str], call: ast.Call) -> None:
    """Check a literal runtime import name, and refuse a computed name that cannot be checked."""
    first = call.args[0] if call.args else None  # The module name, when the call passes one
    if isinstance(first, ast.Constant) and isinstance(first.value, str):  # A literal name can be checked
        _add_reason(violations, reason_for_module(first.value))
    else:  # A computed name hides the module, so it cannot be proven allowed
        violations.append("dynamic import with a name that is not a string literal")


@pytest.mark.parametrize(
    "source",
    [
        "from __future__ import annotations\nimport logging\nimport requests\nimport re\n",
        "from src.interfaces.campus_clone.discovery.msp_orgs.schema.records import MspOrgRecord\n",
        "from ..schema import errors\nfrom ..schema.records import MspOrgRecord\n",
    ],
    ids=["stdlib-and-requests", "absolute-schema", "relative-schema"],
)
def test_allowed_imports_produce_no_violation(source: str) -> None:
    """Standard library, requests, and the MSP schema package pass the boundary check."""
    assert find_boundary_violations(source) == []


@pytest.mark.parametrize(
    "source",
    [
        "import mistapi",
        "import mistapi.api.v1.msps.orgs as orgs",
        "from mistapi.api.v1.msps import orgs",
        "import numpy",
        "def run() -> None:\n    import mistapi",
        "import src.interfaces.campus_clone.discovery.msp_orgs.rules.entries",
        "import src.interfaces.campus_clone.discovery.msp_orgs.schema.records as records_module\nimport src.x",
        "from src.interfaces.campus_clone.discovery.msp_orgs.composition import MspOrgDiscoveryComposition",
        "from src.interfaces.campus_clone.discovery.msp_orgs import rules",
        "from src.interfaces.campus_clone.discovery.msp_orgs.behavior.reader import MspOrgDiscovery",
        "from ..rules.entries import EntryRules",
        "from .. import rules",
        "from . import reader",
        "from .. import composition",
        "from .. import schema",
        "from .......... import anything",
        "import importlib\nimportlib.import_module('mistapi')",
        "__import__('src.interfaces.campus_clone.composition')",
        "import importlib\nname = 'mist' + 'api'\nimportlib.import_module(name)",
    ],
    ids=[
        "import-mistapi",
        "import-mistapi-alias",
        "from-mistapi",
        "import-third-party",
        "import-inside-function",
        "import-project-rules-module",
        "import-project-schema-then-outside",
        "from-project-composition",
        "from-project-package-rules",
        "from-project-behavior-reader",
        "relative-rules-module",
        "relative-parent-rules",
        "relative-sibling-reader",
        "relative-parent-composition",
        "relative-parent-package-schema",
        "relative-past-root",
        "dynamic-import-literal",
        "dunder-import-literal",
        "dynamic-import-computed",
    ],
)
def test_forbidden_imports_produce_a_violation(source: str) -> None:
    """Each import form that reaches a concrete or unapproved module produces a violation."""
    assert find_boundary_violations(source) != []


def test_behavior_package_files_import_only_typed_schemas() -> None:
    """Every behavior package file passes the boundary check, and the scan reads both behavior modules."""
    files = sorted(Path(behavior.__file__).parent.glob("*.py"))  # Find each file in the behavior package
    names = {path.name for path in files}  # Collect file names to prove the scan saw the real modules
    assert {"page_validator.py", "reader.py"} <= names  # An empty scan must not pass silently
    for path in files:  # Check each file on its own so a failure names the file
        assert find_boundary_violations(path.read_text(encoding="utf-8")) == [], path.name
