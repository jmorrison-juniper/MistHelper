"""Validate the secret-free subset of the Mist gateway BGP schema for via=lan."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import ClassVar

from src.interfaces.campus_clone.planning.routing.gateway.errors import GatewayBgpError
from src.interfaces.campus_clone.planning.routing.gateway.rules import GatewayAddress, GatewayBgpValue
from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames


class TemplateReferenceError(ValueError):
    """Report only fixed reference failures, never a value from a template or device."""


@dataclass(frozen=True, repr=False)
class FabricDocument:
    """Separate the supplied EVPN options and network records from gateway settings."""

    options: dict[str, object]
    networks: tuple[object, ...]

    @classmethod
    def parse(cls, value: object) -> FabricDocument:
        """Require both containers so a missing section cannot look like an empty inventory."""
        if not isinstance(value, dict) or set(value) != {"options", "networks"}:
            raise ValueError("Supply EVPN options and networks together.")
        options, networks = value["options"], value["networks"]
        if not isinstance(options, dict) or not isinstance(networks, list) or not (options or networks):
            raise ValueError("Supply at least one EVPN option or network.")
        return cls(options, tuple(networks))


@dataclass(frozen=True, repr=False)
class GatewayDocument:
    """Bind an optional pair of LAN gateways to the same fabric preview."""

    gateways: dict[str, object]
    policies: dict[str, object]
    fabric: FabricDocument | None
    templates: dict[str, object] | None = None

    @staticmethod
    def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
        """Reject duplicate keys before JSON can discard a gateway, peer, or policy."""
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate field in the gateway preview")
        return result

    @classmethod
    def parse(cls, text: str) -> GatewayDocument:
        """Bound the input before parsing and refuse unrecognized sections."""
        if not isinstance(text, str) or not 1 <= len(text) <= 8192:
            raise ValueError("Invalid gateway preview size")
        data = json.loads(text, object_pairs_hook=cls._unique)
        if not isinstance(data, dict):
            raise ValueError("Invalid gateway preview fields")
        fabric = FabricDocument.parse(data.pop("fabric")) if "fabric" in data else None
        templates = cls._templates(data)
        if not data and (fabric is not None or templates):
            return cls({}, {}, fabric, templates)
        return cls._pair(data, fabric, templates)

    @staticmethod
    def _templates(data: dict[str, object]) -> dict[str, object] | None:
        """Distinguish an absent section from an empty or null template selection."""
        if "templates" not in data:
            return None
        templates = data.pop("templates")
        if not isinstance(templates, dict) or not templates:
            raise ValueError("Supply a nonempty template object.")
        return templates

    @classmethod
    def _pair(
        cls, data: dict[str, object], fabric: FabricDocument | None, templates: dict[str, object] | None
    ) -> GatewayDocument:
        """Keep the two-router requirement independent of optional EVPN settings."""
        if set(data) != {"gateways", "policies"}:
            raise ValueError("Supply both gateways and their policies.")
        gateways, policies = data["gateways"], data["policies"]
        if not isinstance(gateways, dict) or len(gateways) != 2:
            raise ValueError("The preview requires two gateways")
        if not isinstance(policies, dict) or not all(NetworkReferenceNames.label(name) for name in policies):
            raise ValueError("Invalid routing policy names")
        return cls(gateways, policies, fabric, templates)

    @staticmethod
    def require_policies(settings: dict[str, object], policies: Mapping[str, object]) -> None:
        """Reject missing policy references on a gateway or one of its neighbors."""
        fields = ("import", "export", "import_policy", "export_policy")
        neighbors = settings.get("neighbors", {})
        if not isinstance(neighbors, dict):
            raise ValueError("Invalid translated neighbors")
        for record in (settings, *neighbors.values()):
            if any(key in record and record[key] not in policies for key in fields):
                raise TemplateReferenceError("Supply each routing policy in the same gateway pair or template.")


class GatewayBgpSchema:
    """Validate every source field before any address translation begins."""

    class Fields:
        """Define the supported fields and the maximum neighbor count."""

        MAX_NEIGHBORS: ClassVar[int] = 10000  # Bound the neighbor map to a reviewable size
        CONFIG_FIELDS: ClassVar[dict[str, str]] = {
            "via": "via",  # Transport, required and limited to lan
            "type": "type",  # Session type, required
            "local_as": "local_as",  # Local AS, required
            "bfd_minimum_interval": "bfd",  # Explicit BFD minimum interval, never defaulted
            "bfd_multiplier": "multiplier",  # Explicit BFD multiplier, never defaulted
            "disable_bfd": "bool",  # Explicit BFD disable flag, never defaulted
            "hold_time": "hold",  # Session hold time timer
            "graceful_restart_time": "graceful",  # Session graceful restart timer
            "import": "label",  # Routing policy for imported routes
            "export": "label",  # Routing policy for exported routes
            "import_policy": "label",  # Default import policy
            "export_policy": "label",  # Default export policy
            "networks": "network_labels",  # Network names only, never IP addresses or prefixes
            "extended_v4_nexthop": "bool",  # IPv4 next hop for IPv6 neighbors
            "no_private_as": "bool",  # Withhold private AS numbers from the neighbor
            "no_readvertise_to_overlay": "bool",  # Withhold learned routes from the overlay
        }
        CONFIG_REQUIRED: ClassVar[frozenset[str]] = frozenset({"via", "type", "local_as"})  # Required for via=lan
        NEIGHBOR_FIELDS: ClassVar[dict[str, str]] = {
            "neighbor_as": "asn",  # Neighbor AS, required
            "disabled": "bool",  # Administrative shutdown flag for this neighbor
            "hold_time": "hold",  # Neighbor hold time timer
            "import_policy": "label",  # Neighbor import policy
            "export_policy": "label",  # Neighbor export policy
            "multihop_ttl": "ttl",  # Neighbor TTL for a non-directly connected peer
        }
        NEIGHBOR_REQUIRED: ClassVar[frozenset[str]] = frozenset({"neighbor_as"})  # Required for each neighbor

    @classmethod
    def fields(cls, data: object, allowed: dict[str, str], required: frozenset[str]) -> dict[str, object]:
        """Copy only supported fields with valid values and reject any missing required field."""
        if not isinstance(data, dict) or not all(isinstance(key, str) for key in data):  # Require text keys
            raise GatewayBgpError.reject("Invalid gateway BGP configuration.")
        if set(data) - allowed.keys() or not required.issubset(data):  # Reject unknown, secret, or missing fields
            raise GatewayBgpError.reject("Unsupported or missing gateway BGP field.")
        result: dict[str, object] = {}  # Hold the validated copy of the fields
        for key, value in data.items():  # Check each supplied field in turn
            if not GatewayBgpValue.valid(value, allowed[key]):  # Stop at the first value outside its limits
                raise GatewayBgpError.reject("Invalid gateway BGP field.")
            result[key] = value.copy() if isinstance(value, list) else value  # Copy lists to keep the source unchanged
        return result

    @staticmethod
    def check_bfd(config: dict[str, object]) -> None:
        """Reject disable_bfd with an explicit BFD value, because the schema defines no precedence."""
        bfd_keys = ("bfd_minimum_interval", "bfd_multiplier")  # Name the two BFD values that can conflict
        explicit_bfd = any(config.get(key) is not None for key in bfd_keys)  # Detect an explicit BFD value
        if config.get("disable_bfd") is True and explicit_bfd:  # Stop when the two settings contradict each other
            raise GatewayBgpError.reject("Gateway BGP disable_bfd conflicts with an explicit BFD value.")

    @classmethod
    def validate(cls, raw: object) -> tuple[dict[str, object], dict[str, dict[str, object]]]:
        """Validate the session fields and the neighbor map before any translation."""
        if not isinstance(raw, dict) or "neighbors" not in raw:  # Require a mapping that holds the neighbors
            raise GatewayBgpError.reject("Invalid gateway BGP configuration or missing neighbors.")
        config_source = {key: value for key, value in raw.items() if key != "neighbors"}  # Separate session fields
        config = cls.fields(config_source, cls.Fields.CONFIG_FIELDS, cls.Fields.CONFIG_REQUIRED)
        cls.check_bfd(config)  # Reject contradictory BFD settings before neighbor work
        neighbors = cls.neighbors(raw["neighbors"], config)  # Validate neighbors against the session type
        return config, neighbors

    @classmethod
    def neighbors(cls, raw: object, config: dict[str, object]) -> dict[str, dict[str, object]]:
        """Validate neighbor addresses, neighbor settings, and the session AS relationship."""
        if not isinstance(raw, dict) or not raw or len(raw) > cls.Fields.MAX_NEIGHBORS:  # Bound the neighbor map
            raise GatewayBgpError.reject("Invalid gateway BGP neighbors.")
        result: dict[str, dict[str, object]] = {}  # Hold the validated neighbor map
        for address, settings in raw.items():  # Check each neighbor in turn
            GatewayAddress.address(address)  # Reject a malformed or scoped neighbor address
            neighbor = cls.fields(settings, cls.Fields.NEIGHBOR_FIELDS, cls.Fields.NEIGHBOR_REQUIRED)
            same_as = config["local_as"] == neighbor["neighbor_as"]  # Detect a same-AS peering for this neighbor
            if (config["type"] == "internal") != same_as:  # Reject a session type that does not match the AS pair
                raise GatewayBgpError.reject("Gateway BGP neighbor AS does not match the session type.")
            result[address] = neighbor  # Keep the validated settings under the source address
        return result
