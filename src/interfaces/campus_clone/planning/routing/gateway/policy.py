"""Prepare a limited gateway routing policy preview without authorizing writes."""

import ipaddress
import logging
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Literal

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
        def protocols(value: object) -> None:
            """Accept only the protocol values documented for gateway policies."""
            allowed = {"aggregate", "bgp", "direct", "ospf", "static"}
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
    def matching(cls, value: object) -> None:
        """Reject criteria that the preview cannot validate or translate."""
        if not isinstance(value, dict) or set(value) - {"prefix", "network", "protocol"}:
            raise GatewayPolicyError("The gateway policy match contains unsupported fields")
        if "network" in value:
            cls.MatchFields.references(value["network"])
        if "protocol" in value:
            cls.MatchFields.protocols(value["protocol"])
        if "prefix" in value:
            cls.MatchFields.prefixes(value["prefix"])

    @classmethod
    def validate(cls, source: object) -> dict[str, object]:
        """Validate all ordered terms and return an independent configuration copy."""
        if not isinstance(source, dict) or set(source) != {"terms"}:
            raise GatewayPolicyError("The gateway policy fields are invalid or unsupported")
        terms = source["terms"]
        if not isinstance(terms, list) or len(terms) > 128:
            raise GatewayPolicyError("The gateway policy terms are invalid")
        for index, term in enumerate(terms):
            if not isinstance(term, dict) or set(term) - {"matching", "actions"} or term in terms[:index]:
                raise GatewayPolicyError("The gateway policy term is invalid or duplicated")
            cls.term(term)
        return deepcopy(source)

    @classmethod
    def term(cls, term: dict[str, object]) -> None:
        """Validate each supplied match and action without adding defaults."""
        if "matching" in term:
            cls.matching(term["matching"])
        if "actions" in term:
            cls.actions(term["actions"])

    @staticmethod
    def actions(value: object) -> None:
        """Preserve only explicit decision flags without inventing defaults."""
        if not isinstance(value, dict) or set(value) - {"accept", "next_term", "next_policy"}:
            raise GatewayPolicyError("The gateway policy actions contain unsupported fields")
        if any(not isinstance(flag, bool) for flag in value.values()):
            raise GatewayPolicyError("The gateway policy action is invalid")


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
    def preview(cls, source: object, translator: Callable[[str], str]) -> GatewayPolicyPreview:
        """Validate the full policy before preparing its read-only translated preview."""
        if not callable(translator):
            raise GatewayPolicyError("The gateway policy prefix translator is invalid")
        LOGGER.info("Validating a gateway routing policy for a read-only preview")
        configuration = GatewayPolicySchema.validate(source)
        LOGGER.debug("Validated the supported gateway routing policy fields")
        LOGGER.info("Translating the gateway routing policy prefixes")
        cls.translate_terms(configuration, translator)
        LOGGER.debug("Prepared an incomplete gateway routing policy preview")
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
