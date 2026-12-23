"""Validate immutable network records and aggregate route tables before address translation."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from src.interfaces.campus_clone.planning.routing.network import NetworkFields, StaticRoutes
from src.interfaces.campus_clone.planning.routing.schema import NetworkAccessFields, RouteTables

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class AggregateRoutes:
    """Keep route attributes separate from address claims and static next hops."""

    FAMILIES = {"aggregate_routes": 4, "aggregate_routes6": 6}
    type Entry = tuple[str, tuple[tuple[str, int | None], ...]]
    tables: tuple[tuple[str, tuple[Entry, ...]], ...]

    @classmethod
    def read(cls, record: Mapping[str, object]) -> AggregateRoutes:
        """Retain explicit empty tables but reject default aggregates and uncertain family boundaries."""
        tables = []
        for key, version, routes in RouteTables.present(record, cls.FAMILIES, "aggregate"):
            LOGGER.info("Checking the switch aggregate route map.")
            entries = []
            for prefix, options in routes.items():
                destination = NetworkFields.network(prefix, version)
                if not destination.prefixlen:
                    raise ValueError("A default aggregate requires a separate review.")
                entries.append((str(destination), RouteTables.aggregate_attributes(options)))
            LOGGER.debug("Checked %d aggregate destinations.", len(entries))
            tables.append((key, tuple(entries)))
        return cls(tuple(tables))

    def exclusions(self) -> set[str]:
        """Reserve every specific lab aggregate, including routes with no attributes."""
        return {prefix for _, routes in self.tables for prefix, _ in routes}

    def translate(self, subnet: Callable[[str], str]) -> dict[str, object]:
        """Require a distinct destination for every route before releasing a table."""
        result: dict[str, object] = {}
        for key, routes in self.tables:
            LOGGER.info("Translating the switch aggregate route map.")
            translated = {
                StaticRoutes.destination(prefix, subnet, "aggregate"): dict(settings) for prefix, settings in routes
            }
            if len(translated) != len(routes):
                raise ValueError("Two aggregate routes have the same lab destination.")
            result[key] = translated
            LOGGER.debug("Translated %d aggregate destinations.", len(translated))
        return result


def _copy_fields(fields: tuple[tuple[str, object], ...]) -> dict[str, object]:
    """Create fresh mutable values from the immutable network snapshot."""
    result: dict[str, object] = {}
    for key, value in fields:
        if key == "routed_for_networks" and isinstance(value, tuple):
            result[key] = list(value)
        elif isinstance(value, NetworkFields.Tenants):
            result[key] = value.copy()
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


@dataclass(frozen=True, slots=True, repr=False)
class NetworkSourceProjector:
    """Validate metadata and retain every supported network configuration field."""

    validate: Callable[[object], dict[str, object]]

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
        metadata = {"id", "org_id", "created_time", "modified_time"}
        if set(record) - metadata - NetworkFields.SUPPORTED:
            raise NetworkSourceError("The network record contains unsupported fields")
        resource_id = self._uuid(record.get("id"))
        if self._uuid(record.get("org_id")) != org_id:
            raise NetworkSourceError("The network organization does not match")
        for key in ("created_time", "modified_time"):
            if key in record:
                self._timestamp(record[key])
        config = {key: value for key, value in record.items() if key not in metadata}
        checked = self._configuration(config)
        return NetworkSource(org_id, resource_id, checked)

    def _configuration(self, config: dict[str, object]) -> tuple[tuple[str, object], ...]:
        """Freeze the input and reject a validator that changes its fields."""
        expected = self._freeze(config)
        provided = _copy_fields(expected)
        validated = None
        try:
            validated = self.validate(provided)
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
        """Freeze nested settings before a validator receives a mutable copy."""
        frozen: list[tuple[str, object]] = []
        for key, value in config.items():
            if key == "tenants":
                frozen.append((key, NetworkSourceProjector._tenants(config)))
            elif key == "routed_for_networks":
                if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                    raise NetworkSourceError("The network routing references are invalid")
                frozen.append((key, tuple(value)))
            elif key in NetworkAccessFields.ALLOWED:
                if not NetworkAccessFields.settings(value, key):
                    raise NetworkSourceError("The network access settings are invalid")
                frozen.append((key, tuple(sorted(value.items()))))
            elif type(value) in (str, int, bool):
                frozen.append((key, value))
            else:
                raise NetworkSourceError("The network configuration contains unsupported values")
        return tuple(sorted(frozen))

    @staticmethod
    def _tenants(config: dict[str, object]) -> NetworkFields.Tenants:
        """Validate the parent before a callback can see matches and discard private exception context."""
        try:
            tenants = NetworkFields.Tenants.read(config)
            tenants.project(config, config)
            return tenants
        except ValueError:
            LOGGER.error("The network tenant settings failed validation.")
        raise NetworkSourceError("The network tenant settings are invalid")

    @staticmethod
    def _uuid(value: object) -> str:
        """Require a canonical UUID for the source organization or resource."""
        if isinstance(value, str) and len(value) == 36:
            try:
                canonical = str(UUID(value))
            except ValueError:
                LOGGER.error("The network identifier failed validation.")
            else:
                if canonical == value.lower():
                    return canonical
        raise NetworkSourceError("The network identifier must be a canonical UUID")

    @staticmethod
    def _timestamp(value: object) -> None:
        """Reject invalid timestamps without retaining them in the preview."""
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise NetworkSourceError("The network timestamp is invalid")
        if value < 0 or (isinstance(value, float) and not math.isfinite(value)):
            raise NetworkSourceError("The network timestamp is invalid")
