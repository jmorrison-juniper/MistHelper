"""Project a supported organization network record into a read-only preview input."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

LOGGER = logging.getLogger(__name__)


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
        return dict(self.fields)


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
        return NetworkSource(org_id, resource_id, tuple(sorted(checked.items())))

    def _configuration(self, config: dict[str, object]) -> dict[str, object]:
        """Reject mutable values and ensure the validator retains every field."""
        if any(type(value) not in (str, int, bool) for value in config.values()):
            raise NetworkSourceError("The network configuration contains unsupported values")
        validated = None
        try:
            validated = self._validate(dict(config))
        except ValueError:
            validated = None
        if not isinstance(validated, dict) or validated != config:
            raise NetworkSourceError("The network configuration is invalid")
        if any(type(validated[key]) is not type(value) for key, value in config.items()):
            raise NetworkSourceError("The network configuration is invalid")
        return validated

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
