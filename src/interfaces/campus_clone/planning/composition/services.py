"""Resolve explicit template servers, application services, and network tenants."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address
from itertools import pairwise

from src.interfaces.campus_clone.domain.addressing.relay import GatewayRelays
from src.interfaces.campus_clone.planning.composition.names import GatewayTenants, TemplateNames
from src.interfaces.campus_clone.planning.routing.gateway.policy import GatewayPolicyPlanner, GatewayPolicySchema
from src.interfaces.campus_clone.planning.routing.gateway.schema import TemplateReferenceError
from src.interfaces.campus_clone.planning.routing.network import NetworkFields, NetworkPreviewPlanner
from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class TemplateServers:
    """Keep explicit server references separate from the subnets that define the allocation."""

    class RelayError(ValueError):
        """Identify an invalid relay without returning private network or server names."""

    SERVERS = ("dns_servers", "ntp_servers")
    LISTS = (*SERVERS, "dns_suffix")
    OVERRIDES = ("dnsOverride", "ntpOverride")
    hosts: tuple[tuple[str, tuple[IPv4Address | IPv6Address, ...]], ...]
    suffixes: tuple[str, ...] | None
    overrides: tuple[tuple[str, bool], ...]
    relays: GatewayRelays | None

    @staticmethod
    def relay_settings(raw: object) -> GatewayRelays:
        """Reject selectors and aliases of the global flag before resolving any local network."""
        relays = GatewayRelays.read(raw, NetworkFields.address, NetworkReferenceNames.network_labels)
        keys = {TemplateNames.key(item.name) for item in relays.entries}
        if len(keys) != len(relays.entries) or "enabled" in keys or any(set("*?[]") & set(key) for key in keys):
            raise ValueError("Use distinct literal DHCP relay network names.")
        return relays

    @staticmethod
    def _relays(record: dict[str, object]) -> GatewayRelays | None:
        """Require each relay family on an exact, unambiguous local network."""
        if "dhcpd_config" not in record:
            return None
        relays = TemplateServers.relay_settings(record["dhcpd_config"])
        networks = NamedRecords.index(record.get("networks", []))
        if len({TemplateNames.key(name) for name in networks}) != len(networks):
            raise ValueError("The DHCP relay network names are ambiguous.")
        for item in relays.entries:
            local = networks.get(item.name, {})
            if item.ipv4:
                NetworkFields.network(local.get("subnet"), 4)
            if item.ipv6:
                NetworkFields.network(local.get("subnet6"), 6)
        return relays

    @staticmethod
    def _items(value: object) -> tuple[str, ...]:
        """Retain the order and distinguish an empty list from an absent field."""
        if not isinstance(value, list) or len(value) > 256 or not all(isinstance(item, str) for item in value):
            raise ValueError("Check the DNS or NTP list and its size.")
        return tuple(value)

    @staticmethod
    def _suffix(value: str) -> str:
        """Accept ASCII domain labels without interpreting addresses or template expressions as domains."""
        labels = value.split(".")
        label = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
        if len(value) > 253 or labels[-1].isdigit() or not all(re.fullmatch(label, part) for part in labels):
            raise ValueError("Check the DNS search suffix.")
        return value

    @classmethod
    def read(cls, record: dict[str, object]) -> TemplateServers:
        """Validate supplied literals without a DNS lookup or an inherited default."""
        hosts = []
        for key in cls.SERVERS:
            if key in record:
                values = cls._items(record[key])
                hosts.append((key, tuple(NetworkFields.address(item, 6 if ":" in item else 4) for item in values)))
        suffixes = None
        if "dns_suffix" in record:
            suffixes = tuple(map(cls._suffix, cls._items(record["dns_suffix"])))
        overrides = []
        for key in cls.OVERRIDES:
            if key in record:
                flag = record[key]
                if not isinstance(flag, bool):
                    raise ValueError("Check the gateway DNS and NTP override flags.")
                overrides.append((key, flag))
        try:
            relays = cls._relays(record)
        except ValueError:
            LOGGER.error("The gateway DHCP relay or its local network is invalid.")
            raise cls.RelayError("Check the gateway DHCP relay settings.") from None
        return cls(tuple(hosts), suffixes, tuple(overrides), relays)

    def exclusions(self) -> set[str]:
        """Protect lab server addresses without assuming the size of the server network."""
        prefixes = {f"{address}/{address.max_prefixlen}" for _, hosts in self.hosts for address in hosts}
        if self.relays is not None:
            prefixes.update(self.relays.exclusions())
        return prefixes

    def translate(self, host: Callable[[str], str]) -> dict[str, object]:
        """Map every server through the reviewed prefixes and retain the search order."""

        def mapped(address: IPv4Address | IPv6Address) -> str:
            """Reject a missing translation or a change of IP family."""
            value = NetworkPreviewPlanner.translate_value(host, str(address))
            if NetworkFields.address(value, address.version) == address:
                raise ValueError("The server address did not change.")
            return value

        LOGGER.info("Translating explicit template DNS, NTP, and DHCP relay settings.")
        result: dict[str, object] = dict(self.overrides)
        if self.relays is not None:
            result["dhcpd_config"] = self.relays.translate(mapped)
        if self.suffixes is not None:
            result["dns_suffix"] = list(self.suffixes)
        for key, addresses in self.hosts:
            result[key] = list(map(mapped, addresses))
        LOGGER.debug("Translated %d template server fields.", len(result))
        return result


class NamedRecords:
    """Keep the original record order and reject ambiguous names before reference checks."""

    @staticmethod
    def index(records: object) -> dict[str, dict[str, object]]:
        """Require a bounded list with a unique name for each record."""
        if not isinstance(records, list) or len(records) > 256:
            raise ValueError("Invalid template record list.")
        result: dict[str, dict[str, object]] = {}
        for record in records:
            if not isinstance(record, dict) or not NetworkReferenceNames.network_labels([record.get("name")]):
                raise ValueError("Invalid template record name.")
            name = record["name"]
            if name in result:
                raise ValueError("Duplicate template record name.")
            result[name] = record
        return result

    @staticmethod
    def names(value: object) -> list[str]:
        """Do not interpret an empty match as a wildcard."""
        if not isinstance(value, list) or not value or not NetworkReferenceNames.network_labels(value):
            raise ValueError("Invalid application reference list.")
        if len(value) > 256 or len(set(value)) != len(value):
            raise ValueError("Excess or duplicate application references.")
        return value


class ApplicationServices:
    """Translate custom subnets and retain explicit application matches in policy order."""

    class TenantError(TemplateReferenceError):
        """Identify a rule tenant that is not a template network, such as a user tenant, which no API defines."""

    class ProtocolRules:
        """Keep explicit custom matches distinct from the Mist defaults for an absent list."""

        @classmethod
        def check(cls, rules: object) -> None:
            """Reject incomplete lists rather than omitting an unsupported rule."""
            if not isinstance(rules, list) or not 1 <= len(rules) <= 256:
                raise ValueError("Check the custom service rule count.")
            LOGGER.info("Checking custom service protocols and ports.")
            for rule in rules:
                if not isinstance(rule, dict) or set(rule) - {"protocol", "port_range"}:
                    raise ValueError("Check the custom service rule fields.")
                protocol = rule.get("protocol")
                if not cls.valid_protocol(protocol):
                    raise ValueError("Check the custom service protocol.")
                if "port_range" in rule:
                    cls._ports(protocol, rule["port_range"])
            LOGGER.debug("Checked %d ordered custom service rules.", len(rules))

        @staticmethod
        def valid_protocol(value: object) -> bool:
            """Require the colon for numeric IP protocols so a port cannot replace a protocol."""
            if value in ("https", "tcp", "udp", "icmp", "gre", "any"):
                return True
            return isinstance(value, str) and bool(re.fullmatch(r":[1-9][0-9]{0,2}", value)) and int(value[1:]) <= 254

        @classmethod
        def _ports(cls, protocol: object, value: object) -> None:
            """Check overlap on a sorted copy without changing the source order."""
            # A full selector has 256 ranges of the form 10000-65535 and 255 separators.
            if protocol not in ("tcp", "udp") or not isinstance(value, str) or not 1 <= len(value) <= 3071:
                raise ValueError("Check the custom service port selector.")
            parts = value.split(",")
            if len(parts) > 256:
                raise ValueError("Check the custom service port count.")
            intervals = sorted(cls._interval(part) for part in parts)
            if any(left[1] >= right[0] for left, right in pairwise(intervals)):
                raise ValueError("Remove overlapping custom service ports.")

        @staticmethod
        def _interval(part: str) -> tuple[int, int]:
            """Check inclusive range limits without expanding the individual ports."""
            match = re.fullmatch(r"([1-9][0-9]{0,4})(?:-([1-9][0-9]{0,4}))?", part)
            if match is None:
                raise ValueError("Check the custom service port format.")
            start = int(match[1])
            end = int(match[2] or match[1])
            if not start <= end <= 65535:
                raise ValueError("Check the custom service port limits.")
            return start, end

    @staticmethod
    def _controls(record: dict[str, object]) -> set[str]:
        """Validate only supplied service controls so that zero and absence remain distinct."""
        limits = {"client_limit_down", "client_limit_up", "service_limit_down", "service_limit_up"}
        flags = {"sle_enabled", "ssr_relaxed_tcp_state_enforcement"}
        for name in limits.intersection(record):
            value = record[name]
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 107374182:
                raise ValueError("Check the application service limit.")
        for name in flags.intersection(record):
            if not isinstance(record[name], bool):
                raise ValueError("Check the application service flag.")
        if "failover_policy" in record and record["failover_policy"] not in ("none", "revertible", "non_revertible"):
            raise ValueError("Check the application service failover policy.")
        return (limits | flags | {"failover_policy"}).intersection(record)

    @staticmethod
    def validate(record: dict[str, object]) -> tuple[str, list[str]]:
        """Check source matches without applying the destination address rules."""
        mode = record.get("type")
        if not isinstance(mode, str) or mode not in ("apps", "app_categories", "custom"):
            raise ValueError("Unsupported application service type.")
        field = "addresses" if mode == "custom" else mode
        required = {"name", "type", field} | ApplicationServices._controls(record)
        if mode == "custom" and "specs" in record:
            ApplicationServices.ProtocolRules.check(record["specs"])
            required.add("specs")
        if mode == "app_categories" and "app_subcategories" in record:
            NamedRecords.names(record["app_subcategories"])
            required.add("app_subcategories")
        if set(record) != required:
            raise ValueError("Unsupported application service settings.")
        values = record[field]
        if mode != "custom":
            return field, NamedRecords.names(values)
        return field, ApplicationServices._addresses(values)

    @staticmethod
    def _addresses(values: object) -> list[str]:
        """Require a bounded list of distinct canonical source subnets."""
        if not isinstance(values, list) or not values or not all(isinstance(item, str) for item in values):
            raise ValueError("Invalid custom application subnets.")
        if len(values) > 256 or len(set(values)) != len(values):
            raise ValueError("Excess or duplicate service subnets.")
        return [str(GatewayPolicySchema.network(item)) for item in values]

    @classmethod
    def translate(cls, record: dict[str, object], subnet: Callable[[str], str]) -> dict[str, object]:
        """Translate the whole match range, not only its first host."""
        field, values = cls.validate(record)
        if field == "addresses":
            values = [GatewayPolicyPlanner.translate(item, subnet) for item in values]
        return deepcopy({**record, field: values})  # Isolate all ordered matches from later inventory changes.

    @staticmethod
    def _rule_options(policy: dict[str, object]) -> None:
        """Accept explicit choices without inferring defaults or copying organization references."""
        required = {"name", "action", "services", "tenants"}
        if set(policy) - {"local_routing", "appqoe"} != required or policy["action"] not in ("allow", "deny"):
            raise ValueError("Unsupported service policy settings.")
        if "local_routing" in policy and not isinstance(policy["local_routing"], bool):
            raise ValueError("Check the local routing flag in the service policy.")
        if "appqoe" in policy:
            quality = policy["appqoe"]
            if not isinstance(quality, dict) or set(quality) != {"enabled"} or not isinstance(quality["enabled"], bool):
                raise ValueError("Check the application QoE flag in the service policy.")

    @staticmethod
    def policies(records: object, services: set[str], networks: set[str]) -> list[dict[str, object]]:
        """Keep explicit allow and deny decisions only when every match resolves locally."""
        LOGGER.info("Checking service policy references against supplied services and networks.")
        policies = NamedRecords.index(records)
        for policy in policies.values():
            ApplicationServices._rule_options(policy)
            if not services.issuperset(NamedRecords.names(policy["services"])):
                raise TemplateReferenceError("Supply each service that a gateway template policy references.")
            if not networks.issuperset(NamedRecords.names(policy["tenants"])):  # A user tenant has no local record.
                raise ApplicationServices.TenantError(
                    "Supply each policy tenant as a network in the same gateway template."
                )
        LOGGER.debug("Checked %d service policies in input order.", len(policies))
        return deepcopy(list(policies.values()))


class ServiceDependencies:
    """Keep only verified services used by an assigned gateway policy."""

    @staticmethod
    def linked(settings: dict[str, object], value: object) -> tuple[str, ...]:
        """Require the same unique linked names in the order of the expanded rules."""
        if isinstance(value, list) and not value:
            return ()
        names = NamedRecords.names(value)
        rules = NamedRecords.index(settings.get("service_policies"))
        if len({TemplateNames.key(name) for name in rules}) != len(rules):
            raise ValueError("The linked rules have ambiguous names.")
        selected = set(names)
        if [name for name in rules if name in selected] != names:
            raise ValueError("Check the order and names of linked gateway rules.")
        return tuple(names)

    @staticmethod
    def references(settings: dict[str, object]) -> tuple[str, ...]:
        """Preserve rule order and resolve a shared match once."""
        policies = NamedRecords.index(settings.get("service_policies", []))
        names = dict.fromkeys(name for rule in policies.values() for name in NamedRecords.names(rule.get("services")))
        if len(names) > 256 or len({TemplateNames.key(name) for name in names}) != len(names):
            raise ValueError("Check the number and spelling of the gateway service names.")
        return tuple(names)

    @classmethod
    def checked(cls, settings: dict[str, object], services: object) -> tuple[str, ...]:
        """Require exact dependency coverage before a worker sends or a client accepts settings."""
        index = NamedRecords.index(services)
        if tuple(index) != cls.references(settings):
            raise ValueError("The service definitions differ from the gateway policy references.")
        if not index:
            return ()
        networks = NamedRecords.index(settings.get("networks", []))
        local = set(networks).union(GatewayTenants.read(networks).names())
        ApplicationServices.policies(settings["service_policies"], set(index), local)
        for record in index.values():
            ApplicationServices.validate(record)
        return tuple(json.dumps(record, sort_keys=True, allow_nan=False) for record in index.values())


@dataclass(frozen=True, slots=True, repr=False)
class ServiceMatches:
    """Bind a lab comparison to the translated proposal without exchanging lab settings."""

    pairs: tuple[tuple[str, str], ...]

    @staticmethod
    def fingerprint(settings: dict[str, object]) -> str:
        """Ignore object key order but preserve every match, option, and list position."""
        canonical = json.dumps(settings, sort_keys=True, allow_nan=False)
        return hashlib.sha256(canonical.encode("ascii")).hexdigest()

    @classmethod
    def parse(cls, rows: object) -> ServiceMatches:
        """Reject empty, ambiguous, and malformed requests before the first SDK call."""
        if not isinstance(rows, list) or not 1 <= len(rows) <= 256:
            raise ValueError("Supply one to 256 application service comparisons.")
        pairs = tuple(cls._pair(row) for row in rows)
        names = NamedRecords.names([name for name, _ in pairs])
        if len({TemplateNames.key(name) for name in names}) != len(names):
            raise ValueError("The service comparison names are ambiguous.")
        return cls(pairs)

    @staticmethod
    def _pair(row: object) -> tuple[str, str]:
        """Accept only a name and one canonical SHA-256 fingerprint."""
        if not isinstance(row, list) or len(row) != 2:
            raise ValueError("Invalid service comparison fields.")
        name, digest = row
        if not isinstance(name, str) or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("Invalid service comparison name or fingerprint.")
        return name, digest

    @classmethod
    def proposed(cls, routing: str) -> list[list[str]]:
        """Use the translated service subnets, not the source definitions."""
        services = NamedRecords.index(json.loads(routing)["templates"]["services"])
        return [[name, cls.fingerprint(record)] for name, record in services.items()]

    @classmethod
    def status(cls, pair: tuple[str, str], candidates: list[dict[str, object]]) -> str:
        """Distinguish a spelling conflict from a different definition or a missing name."""
        name, expected = pair
        if not candidates:
            return "missing"
        if len(candidates) != 1 or candidates[0].get("name") != name:
            return "ambiguous"
        return "matching" if cls.fingerprint(candidates[0]) == expected else "different"
