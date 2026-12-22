"""Validate network references and route table shapes without assuming their dependencies exist."""

import ipaddress
import logging
from collections import deque
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Literal, NoReturn, TypeGuard

LOGGER = logging.getLogger(__name__)


class RouteTables:
    """Validate the common map bounds before a route parser reads any attributes."""

    @staticmethod
    def present(
        record: Mapping[str, object], families: Mapping[str, int], kind: Literal["static", "aggregate"]
    ) -> Iterator[tuple[str, int, dict[str, object]]]:
        """Keep empty tables separate from absent ones and never truncate an oversized map."""
        for key, version in families.items():
            if key not in record:
                continue
            routes = record[key]
            if not isinstance(routes, dict) or len(routes) > 256:
                raise ValueError(f"Check the {kind} route map and its size.")
            yield key, version, routes

    @staticmethod
    def aggregate_attributes(options: object) -> tuple[tuple[str, int | None], ...]:
        """Keep null metrics distinct from zero and reject Boolean values in integer fields."""
        if not isinstance(options, dict) or set(options) - {"discard", "metric", "preference"}:
            raise ValueError("Check the aggregate route attributes.")
        if "discard" in options and not isinstance(options["discard"], bool):
            raise ValueError("Check the aggregate route discard flag.")
        for name in ("metric", "preference"):
            value = options.get(name)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 4294967295:
                raise ValueError("Check the aggregate route metric and preference.")
        return tuple(sorted(options.items()))


class NetworkReferenceNames:
    """Validate bounded names and reject addresses that need translation."""

    @staticmethod
    def label(value: object) -> bool:
        """Accept a printable, unpadded name without a variable marker."""
        return (
            isinstance(value, str)
            and 0 < len(value) <= 256
            and value == value.strip()
            and value.isprintable()
            and "{{" not in value
            and "}}" not in value
        )

    @classmethod
    def labels(cls, value: object) -> bool:
        """Accept a bounded list of valid names."""
        return isinstance(value, list) and len(value) <= 10000 and all(cls.label(item) for item in value)

    @classmethod
    def network_labels(cls, value: object) -> bool:
        """Reject addresses and prefixes that this reference list cannot translate."""
        if not isinstance(value, list) or not cls.labels(value):
            return False
        return not any(cls._is_address(item) for item in value)

    @staticmethod
    def _is_address(value: str) -> bool:
        """Treat prefixes and parseable addresses as address-bearing values."""
        if "/" in value:
            return True
        try:
            ipaddress.ip_address(value)
        except ValueError:
            return False
        return True


class NetworkAccessFields:
    """Validate only address-free access settings for incomplete previews."""

    ALLOWED = {
        "internal_access": {"enabled"},
        "internet_access": {"enabled", "restricted", "create_simple_service_policy"},
    }

    @classmethod
    def settings(cls, value: object, key: str) -> TypeGuard[dict[str, bool]]:
        """Check each access object before a snapshot or a preview can copy it."""
        if key not in cls.ALLOWED or not isinstance(value, dict):
            return False
        return all(name in cls.ALLOWED[key] and isinstance(flag, bool) for name, flag in value.items())

    @classmethod
    def valid(cls, source: dict[str, object]) -> bool:
        """Check supplied access objects without adding omitted settings."""
        return all(cls.settings(source[key], key) for key in cls.ALLOWED if key in source)


@dataclass(frozen=True)
class NetworkDependencyPreview:
    """Keep observed network references without proving inventory completeness."""

    networks: tuple[str, ...] = field(repr=False)
    missing: tuple[str, ...] = field(repr=False)
    edges: tuple[tuple[str, str], ...] = field(repr=False)
    complete: Literal[False] = field(default=False, init=False)
    write_authorized: Literal[False] = field(default=False, init=False)


class NetworkDependencyResolver:
    """Traverse supplied network references without claiming complete discovery."""

    @staticmethod
    def _reject() -> NoReturn:
        """Report invalid input without including network names."""
        LOGGER.error("The network dependency input is invalid.")
        raise ValueError("Invalid network dependency input")

    @classmethod
    def _entry(cls, entry: object) -> tuple[str, tuple[str, ...]]:
        """Validate one network name and its bounded references."""
        if not isinstance(entry, tuple) or len(entry) != 2:
            cls._reject()
        name, raw_links = entry
        if not isinstance(name, str) or not isinstance(raw_links, tuple) or len(raw_links) > 10000:
            cls._reject()
        if not NetworkReferenceNames.network_labels([name]) or not NetworkReferenceNames.network_labels(
            list(raw_links)
        ):
            cls._reject()
        links: tuple[str, ...] = tuple(raw_links)
        if len(links) != len(set(links)):
            cls._reject()
        return name, links

    @classmethod
    def _records(cls, records: object) -> dict[str, tuple[str, ...]]:
        """Reject duplicate names and excessive reference counts."""
        if not isinstance(records, tuple) or len(records) > 10000:
            cls._reject()
        result: dict[str, tuple[str, ...]] = {}
        count = 0
        for entry in records:
            name, links = cls._entry(entry)
            count += len(links)
            if name in result or count > 10000:
                cls._reject()
            result[name] = links
        return result

    @classmethod
    def resolve_all(cls, records: object) -> NetworkDependencyPreview:
        """Start at every validated network so reports include disconnected components."""
        LOGGER.info("Checking all reported network dependencies.")
        entries = cls._records(records)
        LOGGER.debug("Checked %d network records.", len(entries))
        return cls._walk(tuple(entries), entries)

    @classmethod
    def resolve(cls, roots: object, records: object) -> NetworkDependencyPreview:
        """Return reachable records and missing names from the supplied data only."""
        LOGGER.info("Validating network dependency input.")
        if not isinstance(roots, tuple) or len(roots) > 10000 or not NetworkReferenceNames.network_labels(list(roots)):
            cls._reject()
        names = tuple(item for item in roots if isinstance(item, str))
        if len(names) != len(set(names)):
            cls._reject()
        entries = cls._records(records)
        LOGGER.debug("Validated %d network records and %d roots.", len(entries), len(names))
        return cls._walk(names, entries)

    @staticmethod
    def _walk(roots: tuple[str, ...], entries: dict[str, tuple[str, ...]]) -> NetworkDependencyPreview:
        """Visit each reachable name once while retaining cyclic edges."""
        LOGGER.info("Preparing a partial network dependency preview.")
        pending = deque(roots)
        seen: set[str] = set()
        networks: list[str] = []
        missing: list[str] = []
        edges: list[tuple[str, str]] = []
        while pending:
            name = pending.popleft()
            if name in seen:
                continue
            seen.add(name)
            if name not in entries:
                missing.append(name)
                continue
            networks.append(name)
            for target in entries[name]:
                edges.append((name, target))
                pending.append(target)
        LOGGER.debug("Prepared %d networks and %d missing references.", len(networks), len(missing))
        return NetworkDependencyPreview(tuple(networks), tuple(missing), tuple(edges))
