"""Validate switch and gateway routing terms before translating policy prefixes."""

import ipaddress
import logging
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Literal
from unicodedata import normalize

from src.interfaces.campus_clone.planning.routing.gateway.rules import GatewayBgpValue
from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames

LOGGER = logging.getLogger(__name__)


class GatewayPolicyError(ValueError):
    """Report an unsupported or invalid gateway routing policy preview."""


@dataclass(frozen=True)
class GatewayPolicyPreview:
    """Hold an incomplete policy preview that cannot authorize a destination write."""

    configuration: dict[str, object] = field(repr=False)
    complete: Literal[False] = field(default=False, init=False)
    write_authorized: Literal[False] = field(default=False, init=False)


class PolicyAttributes:
    """Keep literal BGP attributes separate from IP prefixes and unresolved variables."""

    @staticmethod
    def decimal(text: str, maximum: int) -> bool:
        """Bound the conversion and require canonical ASCII decimal text."""
        if not 1 <= len(text) <= 10 or not text.isascii() or not text.isdecimal():
            return False
        return str(int(text)) == text and int(text) <= maximum

    @classmethod
    def community(cls, value: object) -> bool:
        """Accept a 32-bit community or two 16-bit fields without converting the spelling."""
        if not isinstance(value, str) or len(value) > 11:
            return False
        fields = value.split(":")
        if len(fields) == 1:
            return cls.decimal(value, 4294967295)
        return len(fields) == 2 and all(cls.decimal(item, 65535) for item in fields)

    @classmethod
    def prepend(cls, value: object) -> bool:
        """Preserve repeated AS numbers because each repetition changes the advertised path."""
        if not isinstance(value, str) or len(value) > 2815:
            return False
        path = value.split(" ")
        return len(path) <= 256 and all(cls.decimal(item, 4294967294) and item != "0" for item in path)

    @classmethod
    def check(cls, attribute: str, value: object) -> None:
        """Validate the entire attribute before the planner copies the ordered term."""
        if attribute == "local_preference":
            if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 4294967294:
                raise GatewayPolicyError("Invalid routing policy local preference.")
            return
        if not isinstance(value, list) or len(value) > 256:
            raise GatewayPolicyError("Invalid routing policy attribute list.")
        checks: dict[str, Callable[[object], bool]] = {
            "community": cls.community,
            "prepend_as_path": cls.prepend,
            "as_path": lambda item: GatewayBgpValue.valid(item, "asn"),
        }
        if not all(checks[attribute](item) for item in value):
            raise GatewayPolicyError("Invalid routing policy attribute.")


class GatewayPolicySchema:
    """Validate a limited policy subset before any prefix translation."""

    class MatchFields:
        """Validate explicit protocol, network name, and prefix match values."""

        @staticmethod
        def references(value: object) -> None:
            """Reject unresolved or duplicated network names."""
            if not NetworkReferenceNames.network_labels(value):
                raise GatewayPolicyError("The gateway policy network references are invalid")
            if isinstance(value, list) and len(value) != len(set(value)):
                raise GatewayPolicyError("The gateway policy network references are duplicated")

        @staticmethod
        def protocols(value: object, *, switch: bool) -> None:
            """Keep EVPN switch matches separate from gateway aggregate matches."""
            allowed = {"evpn" if switch else "aggregate", "bgp", "direct", "ospf", "static"}
            if not isinstance(value, list) or not all(isinstance(item, str) and item in allowed for item in value):
                raise GatewayPolicyError("The gateway policy protocols are invalid")

        @staticmethod
        def prefixes(value: object) -> None:
            """Validate each prefix before any translation starts."""
            if not isinstance(value, list) or len(value) > 256:
                raise GatewayPolicyError("The gateway policy prefixes are invalid")
            for prefix in value:
                GatewayPolicySchema.network(prefix)

    @staticmethod
    def network(value: object) -> ipaddress.IPv4Network | ipaddress.IPv6Network:
        """Accept only canonical network prefixes with explicit prefix lengths."""
        parsed = None
        if isinstance(value, str) and "/" in value and "%" not in value:
            try:
                parsed = ipaddress.ip_network(value, strict=True)
            except ValueError:
                parsed = None
        if parsed is None or str(parsed) != value:
            raise GatewayPolicyError("The gateway policy prefix is invalid or unsupported")
        return parsed

    @classmethod
    def matching(cls, value: object, *, switch: bool) -> None:
        """Reject criteria that the preview cannot validate or translate."""
        allowed = {"prefix", "protocol", "as_path", "community"}
        if not switch:
            allowed.add("network")
        if not isinstance(value, dict) or set(value) - allowed:
            raise GatewayPolicyError("The routing policy match contains unsupported fields")
        for attribute in {"as_path", "community"}.intersection(value):
            PolicyAttributes.check(attribute, value[attribute])
        if "network" in value:
            cls.MatchFields.references(value["network"])
        if "protocol" in value:
            cls.MatchFields.protocols(value["protocol"], switch=switch)
        if "prefix" in value:
            cls.MatchFields.prefixes(value["prefix"])

    @classmethod
    def validate(cls, source: object, *, switch: bool = False) -> dict[str, object]:
        """Validate all ordered terms and return an independent configuration copy."""
        if not isinstance(source, dict) or set(source) != {"terms"}:
            raise GatewayPolicyError("The gateway policy fields are invalid or unsupported")
        terms = source["terms"]
        if not isinstance(terms, list) or not int(switch) <= len(terms) <= 128:
            raise GatewayPolicyError("The routing policy terms are invalid")
        names: set[str] = set()
        for index, term in enumerate(terms):
            if not isinstance(term, dict) or term in terms[:index]:
                raise GatewayPolicyError("The routing policy term is invalid or duplicated")
            cls.term(term, names if switch else None)
        return deepcopy(source)

    @classmethod
    def term(cls, term: dict[str, object], names: set[str] | None) -> None:
        """Validate each supplied match and action without adding defaults."""
        switch = names is not None  # An empty set identifies the first switch term, not a gateway.
        if names is not None:
            name = term.get("name")
            if not isinstance(name, str) or not NetworkReferenceNames.network_labels([name]):
                raise GatewayPolicyError("Invalid switch routing term name.")
            key = normalize("NFKC", name).casefold().strip()
            if not key or key in names:
                raise GatewayPolicyError("Ambiguous switch routing term name.")
            names.add(key)
        allowed = {"matching", "actions", "name"} if switch else {"matching", "actions"}
        if set(term) - allowed:
            raise GatewayPolicyError("Unknown routing policy term field.")
        if "matching" in term:
            cls.matching(term["matching"], switch=switch)
        if "actions" in term:
            cls.actions(term["actions"], switch=switch)

    @staticmethod
    def actions(value: object, *, switch: bool) -> None:
        """Preserve explicit decisions and BGP actions without inserting default actions."""
        flags = {"accept"} if switch else {"accept", "next_term", "next_policy"}
        attributes = {"community", "local_preference", "prepend_as_path"}
        if not isinstance(value, dict) or set(value) - flags - attributes:
            raise GatewayPolicyError("The routing policy actions contain unsupported fields")
        if any(not isinstance(value[key], bool) for key in flags.intersection(value)):
            raise GatewayPolicyError("The routing policy action is invalid")
        for attribute in attributes.intersection(value):
            PolicyAttributes.check(attribute, value[attribute])


class GatewayPolicyPlanner:
    """Translate supported prefixes in an incomplete gateway policy preview."""

    @staticmethod
    def translate(prefix: str, translator: Callable[[str], str]) -> str:
        """Reject failed, overlapping, cross-family, or resized prefix translations."""
        source = GatewayPolicySchema.network(prefix)
        destination_text = None
        try:
            destination_text = translator(prefix)
        except ValueError:
            LOGGER.error("The gateway policy prefix translation failed")
        destination = GatewayPolicySchema.network(destination_text)
        if source.version != destination.version or source.prefixlen != destination.prefixlen:
            raise GatewayPolicyError("The gateway policy prefix translation changes its family or size")
        if source.overlaps(destination):
            raise GatewayPolicyError("The gateway policy prefix translation overlaps the source")
        return str(destination)

    @classmethod
    def preview(cls, source: object, translator: Callable[[str], str], *, switch: bool = False) -> GatewayPolicyPreview:
        """Validate the full policy before preparing its read-only translated preview."""
        if not callable(translator):
            raise GatewayPolicyError("The gateway policy prefix translator is invalid")
        LOGGER.info("Checking a %s routing policy.", "switch" if switch else "gateway")
        configuration = GatewayPolicySchema.validate(source, switch=switch)
        LOGGER.debug("Verified the routing policy fields.")
        LOGGER.info("Translating the routing policy prefixes.")
        cls.translate_terms(configuration, translator)
        LOGGER.debug("Prepared a routing policy preview.")
        return GatewayPolicyPreview(configuration)

    @classmethod
    def translate_terms(cls, configuration: dict[str, object], translator: Callable[[str], str]) -> None:
        """Translate each prefix without changing the order of the policy terms."""
        terms = configuration["terms"]
        if not isinstance(terms, list):
            raise GatewayPolicyError("The validated gateway policy terms are invalid")
        prefixes = [prefix for term in terms for prefix in term.get("matching", {}).get("prefix", [])]
        if len(prefixes) > 256:
            raise GatewayPolicyError("The gateway policy has too many prefixes")
        mappings = cls.mappings(prefixes, translator)
        for term in terms:
            matching = term.get("matching", {})
            if "prefix" in matching:
                matching["prefix"] = [mappings[prefix] for prefix in matching["prefix"]]

    @classmethod
    def mappings(cls, prefixes: list[str], translator: Callable[[str], str]) -> dict[str, str]:
        """Reject overlapping distinct source and destination prefixes within the policy."""
        sources = list(dict.fromkeys(prefixes))
        source_networks = [GatewayPolicySchema.network(prefix) for prefix in sources]
        for index, source in enumerate(source_networks):
            if any(source.overlaps(other) for other in source_networks[:index]):
                raise GatewayPolicyError("The gateway policy source prefixes overlap")
        destinations: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
        result: dict[str, str] = {}
        for prefix in sources:
            translated = cls.translate(prefix, translator)
            destination = GatewayPolicySchema.network(translated)
            if any(destination.overlaps(other) for other in source_networks + destinations):
                raise GatewayPolicyError("The gateway policy destination prefixes overlap")
            result[prefix] = translated
            destinations.append(destination)
        return result
