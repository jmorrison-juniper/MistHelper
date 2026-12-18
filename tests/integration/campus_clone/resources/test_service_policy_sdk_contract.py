"""Verify service policy reference projection with synthetic SDK responses."""

import json
from unittest.mock import Mock, call

import pytest
import requests
from mistapi import APISession
from mistapi.__api_response import APIResponse
from mistapi.api.v1.orgs import servicepolicies

from src.interfaces.campus_clone.discovery.inventory_pages.resources.service_policy import (
    ServicePolicyReferenceError,
    ServicePolicyReferenceProjector,
)

ORG = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
POLICY = "11111111-2222-4333-8444-555555555555"
URI = f"/api/v1/orgs/{ORG}/servicepolicies/{POLICY}"


def sdk_response(status: int, data: object) -> APIResponse:
    """Create an SDK response without a network request."""
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps(data).encode("utf-8")
    return APIResponse(response, f"https://api.mist.com{URI}")


def test_sdk_policy_response_projects_references_without_a_write() -> None:
    """Keep ambiguous policy references and use the SDK read method only."""
    session = Mock(spec=APISession)
    session.mist_get.return_value = sdk_response(
        200, {"id": POLICY, "org_id": ORG, "services": ["service-or-group"], "tenants": ["tenant"]}
    )
    response = servicepolicies.getOrgServicePolicy(session, ORG, POLICY)
    assert response.status_code == 200
    result = ServicePolicyReferenceProjector().project(response.data, POLICY, ORG)
    assert result.references[0].values == ("service-or-group",)
    assert result.references[1].values == ("tenant",)
    assert result.complete is False
    assert result.write_authorized is False
    assert session.method_calls == [call.mist_get(uri=URI, query={})]


@pytest.mark.parametrize("status", [400, 500])
def test_sdk_error_body_cannot_be_projected_as_policy(status: int) -> None:
    """Reject SDK error bodies without performing a destination write."""
    session = Mock(spec=APISession)
    session.mist_get.return_value = sdk_response(status, {"error": "private-response"})
    response = servicepolicies.getOrgServicePolicy(session, ORG, POLICY)
    assert response.status_code == status
    with pytest.raises(ServicePolicyReferenceError) as error:
        ServicePolicyReferenceProjector().project(response.data, POLICY, ORG)
    assert "private-response" not in str(error.value)
    assert session.method_calls == [call.mist_get(uri=URI, query={})]
