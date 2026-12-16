"""Validate the operator, organization, site, component, and device selection for a campus clone.

The module uses only the standard library. It does not read the network, the Mist API, or any other
campus clone module. It does not assert that a site belongs to its organization, because that claim
needs evidence from a separate check. Every failure stops validation and returns an error.
"""

from __future__ import annotations

import logging
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace


class SelectionValidationError(ValueError):
    """Report the first invalid selection input. The message names the field and the rule."""


@dataclass(frozen=True)
class SiteScope:
    """One organization and one site that the operator selected."""

    org_id: str
    site_id: str


@dataclass(frozen=True)
class CloneSelection:
    """The complete, unvalidated selection that the operator submitted."""

    operator: str
    source: SiteScope
    destination: SiteScope
    components: tuple[str, ...]
    devices: tuple[str, ...]
    device_types: tuple[str, ...] = ()


class SelectionValidator:
    """Validate a CloneSelection against an injected component contract. Fail closed on any doubt."""

    LOGGER = logging.getLogger(__name__)

    def __init__(self, supported_components: Iterable[str], supported_device_types: Iterable[str] = ()) -> None:
        """Store the supported component and device type names supplied by the caller."""
        self.LOGGER.info("Loading the supported campus clone component contract")
        if isinstance(supported_components, str):
            raise SelectionValidationError("Supported components must be a collection")
        components = tuple(supported_components)
        for component in components:
            SelectionRules.require_token("supported component", component)
        if not components:
            raise SelectionValidationError("Supported component contract must not be empty")
        if len(set(components)) != len(components):
            raise SelectionValidationError("Supported component contract contains duplicates")
        self._supported_components = frozenset(components)
        if isinstance(supported_device_types, str):
            raise SelectionValidationError("Supported device types must be a collection")
        device_types = tuple(supported_device_types)
        for device_type in device_types:
            SelectionRules.require_token("supported device type", device_type)
        SelectionRules.require_unique("supported device type", device_types, str.casefold)
        self._supported_device_types = frozenset(device_types)
        self.LOGGER.debug("Loaded %d supported components", len(self._supported_components))

    def validate(self, selection: CloneSelection) -> CloneSelection:
        """Return a normalized copy of a valid selection. Raise SelectionValidationError otherwise."""
        self.LOGGER.info("Validating the campus clone selection")
        try:
            normalized = self._validate_and_normalize(selection)
        except SelectionValidationError as error:
            self.LOGGER.error("Campus clone selection rejected: %s", error)
            raise
        self.LOGGER.debug(
            "Campus clone selection accepted with %d components and %d devices",
            len(normalized.components),
            len(normalized.devices),
        )
        return normalized

    def _validate_and_normalize(self, selection: CloneSelection) -> CloneSelection:
        """Apply each rule in order and build the normalized selection."""
        if not isinstance(selection, CloneSelection):
            raise SelectionValidationError("Selection must be a CloneSelection")
        SelectionRules.require_token("operator", selection.operator)
        SelectionRules.validate_scope("source", selection.source)
        SelectionRules.validate_scope("destination", selection.destination)
        SelectionRules.require_distinct_scopes(selection.source, selection.destination)
        components = self._normalize_components(selection.components)
        devices, device_types = self._normalize_devices(selection.devices, selection.device_types)
        return replace(selection, components=components, devices=devices, device_types=device_types)

    def _normalize_components(self, components: object) -> tuple[str, ...]:
        """Require a nonempty list of unique, supported component names."""
        values = SelectionRules.require_sequence("components", components)
        for component in values:
            SelectionRules.require_token("component", component)
            if component not in self._supported_components:
                raise SelectionValidationError("Unsupported component")
        SelectionRules.require_unique("component", values, lambda value: value)
        return values

    def _normalize_devices(self, devices: object, device_types: object) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Require at least one valid device identifier or supported device type."""
        values = SelectionRules.require_sequence("devices", devices, allow_empty=True)
        types = SelectionRules.require_sequence("device types", device_types, allow_empty=True)
        if not values and not types:
            raise SelectionValidationError("At least one device or device type is required")
        for device in values:
            SelectionRules.require_token("device", device)
        for device_type in types:
            SelectionRules.require_token("device type", device_type)
            if device_type not in self._supported_device_types:
                raise SelectionValidationError("Unsupported device type")
        SelectionRules.require_unique("device", values, lambda value: value.casefold())
        SelectionRules.require_unique("device type", types, str.casefold)
        return values, types


class SelectionRules:
    """Apply input rules without reading the network or changing a selection."""

    @staticmethod
    def validate_scope(label: str, scope: SiteScope) -> None:
        """Check that one side holds a valid organization and site identifier."""
        if not isinstance(scope, SiteScope):
            raise SelectionValidationError(f"{label} must be a SiteScope")
        SelectionRules.require_token(f"{label}.org_id", scope.org_id)
        SelectionRules.require_token(f"{label}.site_id", scope.site_id)

    @staticmethod
    def require_distinct_scopes(source: SiteScope, destination: SiteScope) -> None:
        """Reject a clone whose source and destination share an organization or a site."""
        if source.org_id.casefold() == destination.org_id.casefold():
            raise SelectionValidationError("Source and destination organizations must be different")
        if source.site_id.casefold() == destination.site_id.casefold():
            raise SelectionValidationError("Source and destination sites must be different")

    @staticmethod
    def require_sequence(label: str, values: object, allow_empty: bool = False) -> tuple[str, ...]:
        """Return a tuple when the input is a list or tuple with permitted length."""
        if not isinstance(values, (list, tuple)):
            raise SelectionValidationError(f"{label} must be a list or a tuple")
        if not values and not allow_empty:
            raise SelectionValidationError(f"At least one {label} entry is required")
        return tuple(values)

    @staticmethod
    def require_unique(label: str, values: tuple[str, ...], key: Callable[[str], str]) -> None:
        """Reject a repeated value after the supplied key function normalizes it."""
        seen: set[str] = set()
        for value in values:
            normalized = key(value)
            if normalized in seen:
                raise SelectionValidationError(f"Duplicate {label}")
            seen.add(normalized)

    @staticmethod
    def require_token(label: str, value: object) -> None:
        """Require a nonempty token without whitespace or control characters."""
        if not isinstance(value, str):
            raise SelectionValidationError(f"{label} must be text")
        if not value:
            raise SelectionValidationError(f"{label} must not be empty")
        for character in value:
            if character.isspace() or unicodedata.category(character).startswith("C"):
                raise SelectionValidationError(f"{label} must not contain whitespace or control characters")
