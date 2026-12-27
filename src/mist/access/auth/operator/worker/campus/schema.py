"""Bound the campus selection commands and their projected replies."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import ClassVar

from src.interfaces.campus_clone.discovery.identity.rules.identifiers import IdentifierRules
from src.interfaces.campus_clone.domain.plan.source import SwitchIds
from src.interfaces.campus_clone.planning.composition.services import ServiceMatches


class AccessDenied(ValueError):
    """Reject a changed operator, MSP grant, or resource owner."""


class TemplateRefusal(ValueError):
    """Limit private template diagnostics to known codes with local operator guidance."""

    MESSAGES = {
        "source_commands": "The worker cannot copy the source additional_config_cmds field.",
        "source_matching": "The source switch_matching field is unsupported. The worker cannot copy switch rules.",
        "source_switch_profiles": "Check source switch port_usages and VLANs. Use explicit access or trunk profiles.",
        "source_switch_snooping": "Check dhcp_snooping. The worker requires all_networks false and local VLAN names.",
        "source_switch_isolation": "The worker cannot verify the switch client isolation VLAN and uplink.",
        "source_switch_loopbacks": "Check switch VRF loopback pools for source overlaps and invalid address ranges.",
        "source_switch_fields": "The source switch template has unsupported or invalid fields. Check its settings.",
        "source_gateway_fields": "The source gateway template has unsupported or invalid fields. Check its settings.",
        "source_gateway_relay": "Check dhcpd_config. Specify relay modes, local networks, and server IP addresses.",
        "source_policy_services": "A gateway rule names an absent service. The worker cannot verify service groups.",
        "source_policy_tenants": "A rule tenant is not a gateway network. The worker cannot verify user tenants.",
        "source_policy_override": "A linked policy rule has overrides. The worker cannot verify override precedence.",
        "destination_switch_name": "The destination switch template name is in use. Choose a unique lab name.",
        "destination_gateway_name": "The destination gateway template name is in use. Choose a unique lab name.",
    }

    def __init__(self, reason: str) -> None:
        """Do not place an arbitrary field name in a worker response."""
        if reason not in self.MESSAGES:
            raise ValueError("Invalid template refusal code.")
        super().__init__(self.MESSAGES[reason])
        self.reason = reason

    def reply(self) -> dict[str, object]:
        """Exclude the message, source settings, and approval reference from the wire."""
        return {"ok": False, "reason": self.reason}

    @staticmethod
    def code(reply: object) -> str | None:
        """Do not trust partial replies or numeric substitutes for a Boolean."""
        if not isinstance(reply, dict) or reply.keys() != {"ok", "reason"} or reply["ok"] is not False:
            return None
        reason = reply["reason"]
        return reason if isinstance(reason, str) else None

    @classmethod
    def guidance(cls, code: str | None, family: str, *, selected: bool = False) -> str | None:
        """Reject a reason that the requested resource or operation cannot produce."""
        if code is None or (selected and code.startswith("destination_")):
            return None
        gateway = {  # Only a gateway or paired review reads gateway rules, relays, and gateway names.
            "source_gateway_fields",
            "source_gateway_relay",
            "source_policy_services",
            "source_policy_tenants",
            "source_policy_override",
            "destination_gateway_name",
        }
        if family == "switch" and code in gateway:
            return None
        if family == "gateway" and code not in gateway | {"source_commands"}:
            return None
        return cls.MESSAGES.get(code)


@dataclass(frozen=True, repr=False)
class CampusRequest:
    """Represent only the identifiers needed for one read, never an arbitrary path."""

    name: str
    scope: tuple[str, ...]
    matches: ServiceMatches | None = None
    switches: tuple[str, ...] = ()
    FIELDS: ClassVar[dict[str, tuple[str, ...]]] = {
        "msps": (),
        "organizations": ("msp_id",),
        "sites": ("msp_id", "org_id"),
        "devices": ("msp_id", "org_id", "site_id"),
        "fabric": ("msp_id", "org_id", "site_id"),
        "fabric_plan": ("msp_id", "org_id", "site_id"),
        "fabric_interfaces": ("msp_id", "org_id", "site_id", "switches"),
        "fabric_targets": ("msp_id", "org_id", "site_id", "switches"),
        "networks": ("msp_id", "org_id", "site_id"),
        "template_prefixes": ("msp_id", "org_id", "site_id"),
        "management_prefixes": ("msp_id", "org_id", "site_id"),
        "fabric_prefixes": ("msp_id", "org_id", "site_id"),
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
        return cls._selection(name, args, fields)

    @classmethod
    def _selection(cls, name: str, args: dict[str, object], fields: tuple[str, ...]) -> CampusRequest:
        """Keep non-identifier fields out of the authenticated site path."""
        if name in ("fabric_interfaces", "fabric_targets"):
            switches = SwitchIds.required(args["switches"])
            return cls(name, tuple(cls.identifier(args[key]) for key in fields[:-1]), switches=switches)
        matches = None
        if name == "service_check":
            matches = ServiceMatches.parse(args["matches"])
            CampusRows.bounded({"op": "campus", "name": name, "args": args})
            fields = fields[:-1]
        return cls(name, tuple(cls.identifier(args[key]) for key in fields), matches)

    def __post_init__(self) -> None:
        """Keep both device IDs distinct after UUID normalization."""
        if self.name == "router_plan" and self.scope[3] == self.scope[4]:
            raise ValueError("Select two distinct gateways.")
        if (self.name in ("fabric_interfaces", "fabric_targets")) != bool(self.switches):
            raise ValueError("Select switches only for an interface or lab membership report.")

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
