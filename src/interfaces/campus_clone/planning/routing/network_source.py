"""Project a supported organization network record into a read-only preview input."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

LOGGER = logging.getLogger(__name__)


def _copy_fields(fields: tuple[tuple[str, object], ...]) -> dict[str, object]:
    """Create fresh mutable values from the immutable network snapshot."""
    result: dict[str, object] = {}
    for key, value in fields:
        if key == "routed_for_networks" and isinstance(value, tuple):
            result[key] = list(value)
        elif key in ("internal_access", "internet_access") and isinstance(value, tuple):
            result[key] = dict(value)
        else:
            result[key] = value
    return result


class NetworkSourceError(ValueError):
    """Report an invalid network record without exposing its contents."""


@dataclass(frozen=True)
class NetworkSource:
    """Hold source identifiers and immutable preview fields without proving write safety."""

    org_id: str = field(repr=False)
    resource_id: str = field(repr=False)
    fields: tuple[tuple[str, object], ...] = field(repr=False)
    complete: Literal[False] = field(default=False, init=False)
    write_authorized: Literal[False] = field(default=False, init=False)

    def configuration(self) -> dict[str, object]:
        """Return a fresh copy for the network preview."""
        return _copy_fields(self.fields)


class NetworkSourceProjector:
    """Validate metadata and retain every supported network configuration field."""

    def __init__(self, validate: Callable[[object], dict[str, object]]) -> None:
        """Store the injected network field validator."""
        self._validate = validate

    def project(self, record: object, expected_org: str) -> NetworkSource:
        """Return preview fields when the record and organization are valid."""
        LOGGER.info("Projecting a network record for a read-only preview")
        try:
            result = self._project(record, expected_org)
        except NetworkSourceError:
            LOGGER.error("The network source record failed validation")
            raise
        LOGGER.debug("Projected a network record with %d configuration fields", len(result.fields))
        return result

    def _project(self, record: object, expected_org: str) -> NetworkSource:
        """Check scope and metadata before validating any configuration."""
        org_id = self._uuid(expected_org)
        if not isinstance(record, dict):
            raise NetworkSourceError("The network record must be an object")
        allowed = {
            "id",
            "org_id",
            "created_time",
            "modified_time",
            "name",
            "vlan_id",
            "subnet",
            "gateway",
            "subnet6",
            "gateway6",
            "isolation",
            "disallow_mist_services",
            "routed_for_networks",
            "internal_access",
            "internet_access",
        }
        if set(record) - allowed:
            raise NetworkSourceError("The network record contains unsupported fields")
        resource_id = self._uuid(record.get("id"))
        if self._uuid(record.get("org_id")) != org_id:
            raise NetworkSourceError("The network organization does not match")
        for key in ("created_time", "modified_time"):
            if key in record:
                self._timestamp(record[key])
        config = {
            key: value for key, value in record.items() if key not in {"id", "org_id", "created_time", "modified_time"}
        }
        checked = self._configuration(config)
        return NetworkSource(org_id, resource_id, checked)

    def _configuration(self, config: dict[str, object]) -> tuple[tuple[str, object], ...]:
        """Freeze the input and reject a validator that changes its fields."""
        expected = self._freeze(config)
        provided = _copy_fields(expected)
        validated = None
        try:
            validated = self._validate(provided)
        except ValueError:
            validated = None
        if not isinstance(validated, dict) or validated.keys() != config.keys():
            raise NetworkSourceError("The network configuration is invalid")
        actual = self._freeze(validated)
        if actual != expected or any(
            type(left[1]) is not type(right[1]) for left, right in zip(actual, expected, strict=True)
        ):
            raise NetworkSourceError("The network configuration is invalid")
        return expected

    @staticmethod
    def _freeze(config: dict[str, object]) -> tuple[tuple[str, object], ...]:
        """Copy the supported list into an immutable snapshot."""
        frozen: list[tuple[str, object]] = []
        for key, value in config.items():
            if key == "routed_for_networks":
                if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                    raise NetworkSourceError("The network routing references are invalid")
                frozen.append((key, tuple(value)))
            elif key in ("internal_access", "internet_access"):
                frozen.append((key, NetworkSourceProjector._freeze_access(value)))
            elif type(value) in (str, int, bool):
                frozen.append((key, value))
            else:
                raise NetworkSourceError("The network configuration contains unsupported values")
        return tuple(sorted(frozen))

    @staticmethod
    def _freeze_access(value: object) -> tuple[tuple[str, bool], ...]:
        """Freeze only explicitly typed access settings."""
        if not isinstance(value, dict) or any(
            not isinstance(name, str) or not isinstance(setting, bool) for name, setting in value.items()
        ):
            raise NetworkSourceError("The network access settings are invalid")
        return tuple(sorted(value.items()))

    @staticmethod
    def _uuid(value: object) -> str:
        """Require a canonical UUID for the source organization or resource."""
        if not isinstance(value, str):
            raise NetworkSourceError("The network identifier must be a canonical UUID")
        parsed = None
        try:
            parsed = UUID(value)
        except ValueError:
            parsed = None
        if parsed is None or str(parsed) != value.lower():
            raise NetworkSourceError("The network identifier must be a canonical UUID")
        return str(parsed)

    @staticmethod
    def _timestamp(value: object) -> None:
        """Reject invalid timestamps without retaining them in the preview."""
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise NetworkSourceError("The network timestamp is invalid")
        if value < 0 or (isinstance(value, float) and not math.isfinite(value)):
            raise NetworkSourceError("The network timestamp is invalid")
