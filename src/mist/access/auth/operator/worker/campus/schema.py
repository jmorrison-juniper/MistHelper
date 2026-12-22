"""Bound the campus selection commands and their projected replies."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import ClassVar

from src.interfaces.campus_clone.discovery.identity.rules.identifiers import IdentifierRules
from src.interfaces.campus_clone.planning.composition.services import ServiceMatches


class AccessDenied(ValueError):
    """Reject a changed operator, MSP grant, or resource owner."""


@dataclass(frozen=True, repr=False)
class CampusRequest:
    """Represent only the identifiers needed for one read, never an arbitrary path."""

    name: str
    scope: tuple[str, ...]
    matches: ServiceMatches | None = None
    FIELDS: ClassVar[dict[str, tuple[str, ...]]] = {
        "msps": (),
        "organizations": ("msp_id",),
        "sites": ("msp_id", "org_id"),
        "devices": ("msp_id", "org_id", "site_id"),
        "fabric": ("msp_id", "org_id", "site_id"),
        "fabric_plan": ("msp_id", "org_id", "site_id"),
        "networks": ("msp_id", "org_id", "site_id"),
        "template_prefixes": ("msp_id", "org_id", "site_id"),
        "management_prefixes": ("msp_id", "org_id", "site_id"),
        "switch_plan": ("msp_id", "org_id", "site_id"),
        "gateway_plan": ("msp_id", "org_id", "site_id"),
        "router_plan": ("msp_id", "org_id", "site_id", "first", "second"),
        "service_check": ("msp_id", "org_id", "site_id", "matches"),
        "templates": ("msp_id", "org_id", "site_id"),
    }

    @classmethod
    def parse(cls, message: object) -> CampusRequest:
        """Check the complete command before the worker reads the profile."""
        if not isinstance(message, dict) or set(message) != {"op", "name", "args"}:
            raise ValueError("Invalid campus command.")
        name, args = message["name"], message["args"]
        if message["op"] != "campus" or not isinstance(name, str) or name not in cls.FIELDS:
            raise ValueError("Unknown campus command.")
        fields = cls.FIELDS[name]
        if not isinstance(args, dict) or set(args) != set(fields):
            raise ValueError("Invalid campus scope.")
        matches = None
        if name == "service_check":
            matches = ServiceMatches.parse(args["matches"])
            CampusRows.bounded(message)
            fields = fields[:-1]
        return cls(name, tuple(cls.identifier(args[key]) for key in fields), matches)

    def __post_init__(self) -> None:
        """Keep both device IDs distinct after UUID normalization."""
        if self.name == "router_plan" and self.scope[3] == self.scope[4]:
            raise ValueError("Select two distinct gateways.")

    @staticmethod
    def identifier(value: object) -> str:
        """Accept only UUID text that cannot change a request path."""
        return IdentifierRules().uuid(value, "campus identifier").lower()

    def site_report(self, fields: dict[str, object]) -> dict[str, object]:
        """Bind private observations to the original site without claiming complete configuration."""
        _, organization, site = self.scope[:3]
        return CampusRows.bounded({**fields, "ok": True, "complete": False, "org_id": organization, "site_id": site})


@dataclass(frozen=True, repr=False)
class CampusRows:
    """Hold only selectable MSP, organization, or site names."""

    entries: tuple[tuple[str, str | None], ...]

    def reply(self) -> dict[str, object]:
        """Reject excess data instead of presenting a partial selection."""
        if len(self.entries) > 2000:
            raise ValueError("Too many campus choices.")
        rows = [{"id": identifier, "name": text} for identifier, text in self.entries]
        if any(text is not None and len(text) > 256 for _, text in self.entries):
            raise ValueError("Campus label too long.")
        return self.bounded({"ok": True, "rows": rows})

    @staticmethod
    def bounded(reply: dict[str, object]) -> dict[str, object]:
        """Apply one wire limit to selections and template evidence."""
        if len(json.dumps(reply, ensure_ascii=True)) > 60_000:  # Keep the entire ASCII reply within one worker line.
            raise ValueError("Campus reply too large.")
        return reply
