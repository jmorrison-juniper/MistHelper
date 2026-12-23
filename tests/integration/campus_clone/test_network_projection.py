"""Verify that supported network records can enter a read-only preview."""

from copy import deepcopy
from unittest.mock import Mock

import pytest

from src.interfaces.campus_clone.domain.addressing.address_translation import AddressTranslation
from src.interfaces.campus_clone.planning.routing.network import NetworkFields, NetworkPreviewPlanner
from src.interfaces.campus_clone.planning.routing.network_source import NetworkSourceError, NetworkSourceProjector

ORG = "11111111-1111-4111-8111-111111111111"
NETWORK = "22222222-2222-4222-8222-222222222222"
OTHER = "33333333-3333-4333-8333-333333333333"


def test_organization_tenant_snapshot() -> None:
    """Freeze ordered tenant matches and translate them without allocating a second range."""
    values = ["10.1.0.8", "10.1.0.64/26"]
    record = {"id": NETWORK, "org_id": ORG, "name": "users", "subnet": "10.1.0.0/24"}
    source = {**record, "tenants": {"staff": {"addresses": values}}}
    snapshot = NetworkSourceProjector(NetworkFields.validate).project(source, ORG)
    values.reverse()
    snapshot.configuration()["tenants"]["staff"]["addresses"].clear()
    translation = AddressTranslation("10.1.0.0/24", "192.0.2.0/24")
    preview = NetworkPreviewPlanner().preview(
        snapshot.configuration(), translation.translate_subnet, translation.translate_address
    )
    assert preview.network["tenants"] == {"staff": {"addresses": ["192.0.2.8", "192.0.2.64/26"]}}
    assert snapshot.configuration()["tenants"] == {"staff": {"addresses": ["10.1.0.8", "10.1.0.64/26"]}}
    assert "staff" not in repr(snapshot) and "10.1.0.8" not in repr(preview)


def test_tenant_validator_cannot_reorder_source_matches() -> None:
    """Refuse a changed validator result without sharing tenant lists with the caller."""
    values = ["10.1.0.8", "10.1.0.64/26"]
    record = {"id": NETWORK, "org_id": ORG, "name": "users", "subnet": "10.1.0.0/24"}
    source = {**record, "tenants": {"staff": {"addresses": values}}}

    def mutate(configuration: object) -> dict[str, object]:
        """Change the validated copy without changing the source."""
        assert isinstance(configuration, dict)
        configuration["tenants"]["staff"]["addresses"].reverse()
        return configuration

    with pytest.raises(NetworkSourceError, match="configuration") as failure:
        NetworkSourceProjector(mutate).project(source, ORG)
    assert failure.value.__context__ is None and values == ["10.1.0.8", "10.1.0.64/26"]


def test_projected_network_can_enter_preview_without_source_metadata() -> None:
    """Keep source metadata outside the translated configuration."""
    record = {
        "id": NETWORK,
        "org_id": ORG,
        "created_time": 1,
        "modified_time": 2.5,
        "name": "users",
        "vlan_id": 25,
        "subnet": "10.1.0.0/24",
        "gateway": "10.1.0.1",
        "isolation": True,
        "disallow_mist_services": False,
        "routed_for_networks": ["campus", "services"],
        "internal_access": {"enabled": False},
        "internet_access": {"enabled": True, "restricted": False},
    }
    original = deepcopy(record)
    projection = NetworkSourceProjector(NetworkFields.validate).project(record, ORG)
    translation = AddressTranslation("10.1.0.0/24", "192.0.2.0/24")
    configuration = projection.configuration()
    preview = NetworkPreviewPlanner().preview(
        configuration, translation.translate_subnet, translation.translate_address
    )
    assert preview.network == {
        "name": "users",
        "vlan_id": 25,
        "subnet": "192.0.2.0/24",
        "gateway": "192.0.2.1",
        "isolation": True,
        "disallow_mist_services": False,
        "routed_for_networks": ["campus", "services"],
        "internal_access": {"enabled": False},
        "internet_access": {"enabled": True, "restricted": False},
    }
    configuration["name"] = "changed"
    references = configuration["routed_for_networks"]
    assert isinstance(references, list)
    references.append("changed")
    access = configuration["internal_access"]
    assert isinstance(access, dict)
    access["enabled"] = True
    assert projection.configuration()["name"] == "users"
    assert projection.configuration()["routed_for_networks"] == ["campus", "services"]
    assert projection.configuration()["internal_access"] == {"enabled": False}
    assert projection.resource_id == NETWORK
    assert projection.org_id == ORG
    assert projection.complete is False
    assert projection.write_authorized is False
    assert NETWORK not in repr(projection)
    assert "users" not in repr(projection)
    assert record == original


@pytest.mark.parametrize(
    "change",
    [
        {"org_id": OTHER},
        {"tenants": {"staff": {"addresses": ["10.1.0.8"]}}},
        {"tenants": {"staff": {"addresses": [False]}}},
        {"tenants": {"staff": {"addresses": ["10.1.0.8"]}}, "subnet": "10.2.0.0/24"},
        {"tenants": {"users": {"addresses": ["10.1.0.8"]}}, "subnet": "10.1.0.0/24"},
        {"org_id": None},
        {"id": "invalid"},
        {"created_time": -1},
        {"modified_time": True},
        {"created_time": float("inf")},
        {"hosts": {"private": "must not be discarded"}},
        {"internet_access": {"nat": {"enabled": True}}},
        {"internet_access": {"destination_nat": {}}},
        {"internet_access": {"static_nat": {}}},
        {"internal_access": {"enabled": 1}},
        {"name": "{{ variable }}"},
    ],
)
def test_unverified_or_unsupported_network_is_rejected(change: dict[str, object]) -> None:
    """Do not discard unsupported configuration or accept invalid scope metadata."""
    record: dict[str, object] = {"id": NETWORK, "org_id": ORG, "name": "users"}
    record.update(change)
    with pytest.raises(NetworkSourceError) as error:
        NetworkSourceProjector(NetworkFields.validate).project(record, ORG)
    assert "must not be discarded" not in str(error.value)
    assert error.value.__context__ is None


def test_invalid_scope_is_rejected_before_field_validation() -> None:
    """A bad expected organization cannot reach the injected validator."""
    validate = Mock()
    with pytest.raises(NetworkSourceError):
        NetworkSourceProjector(validate).project({"id": NETWORK, "org_id": ORG, "name": "users"}, "invalid")
    validate.assert_not_called()


def test_invalid_configuration_does_not_expose_callback_error(caplog: pytest.LogCaptureFixture) -> None:
    """Drop private configuration from the validator exception and logs."""
    validate = Mock(side_effect=ValueError("private-configuration"))
    with pytest.raises(NetworkSourceError) as error:
        NetworkSourceProjector(validate).project({"id": NETWORK, "org_id": ORG, "name": "users"}, ORG)
    assert "private-configuration" not in str(error.value)
    assert error.value.__context__ is None
    assert "private-configuration" not in caplog.text


@pytest.mark.parametrize("validated", [{"name": "users"}, {"name": "users", "vlan_id": True}])
def test_validator_cannot_remove_or_change_field_type(validated: dict[str, object]) -> None:
    """Reject a validator that changes a field or removes it from the projection."""
    record = {"id": NETWORK, "org_id": ORG, "name": "users", "vlan_id": 1}
    with pytest.raises(NetworkSourceError):
        NetworkSourceProjector(Mock(return_value=validated)).project(record, ORG)


def test_validator_cannot_change_routing_references_in_place() -> None:
    """Reject validator mutations without changing the source record."""
    record = {"id": NETWORK, "org_id": ORG, "name": "users", "routed_for_networks": ["campus"]}

    def mutate(configuration: object) -> dict[str, object]:
        assert isinstance(configuration, dict)
        references = configuration["routed_for_networks"]
        assert isinstance(references, list)
        references.append("changed")
        return configuration

    with pytest.raises(NetworkSourceError):
        NetworkSourceProjector(mutate).project(record, ORG)
    assert record["routed_for_networks"] == ["campus"]


def test_unknown_access_field_never_reaches_validator() -> None:
    """An injected validator must not extend the access schema."""
    validate = Mock(side_effect=lambda value: value)
    record = {"id": NETWORK, "org_id": ORG, "name": "users", "internal_access": {"restricted": True}}
    with pytest.raises(NetworkSourceError, match="access settings"):
        NetworkSourceProjector(validate).project(record, ORG)
    validate.assert_not_called()


def test_validator_cannot_change_access_settings_in_place() -> None:
    """Reject changes to nested flags without changing the source record."""
    record = {"id": NETWORK, "org_id": ORG, "name": "users", "internal_access": {"enabled": True}}

    def mutate(configuration: object) -> dict[str, object]:
        assert isinstance(configuration, dict)
        access = configuration["internal_access"]
        assert isinstance(access, dict)
        access["enabled"] = False
        return configuration

    with pytest.raises(NetworkSourceError):
        NetworkSourceProjector(mutate).project(record, ORG)
    assert record["internal_access"] == {"enabled": True}
