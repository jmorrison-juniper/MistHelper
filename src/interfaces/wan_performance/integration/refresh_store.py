"""Bound WAN-only refreshes across workers using the existing configured Redis."""

import json
import logging
import secrets
from datetime import datetime

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from src.foundation.persistence.db import DatabaseConfig
from src.interfaces.wan_performance.domain.identity import GatewayIdentity, IdentityValidator

logger = logging.getLogger(__name__)


class RefreshLease:
    """Retain an org cooldown after work so immediate refreshes cannot bypass it."""

    def __init__(self, client: redis.Redis, org_id: str, token: str) -> None:
        """Keep an opaque owner token out of logs and cache records."""
        self.client = client
        self.key = f"misthelper:wan:v1:refresh:{org_id}"
        self.token = token

    def check(self) -> None:
        """Refuse each subsequent request when ownership expires or changes."""
        if self.client.get(self.key) != self.token or self.client.ttl(self.key) < 60:
            raise ConnectionError("WAN refresh lease expired or changed owner.")


class RefreshStore:
    """Separate recent snapshots from durable history and fail closed on outage."""

    def __init__(self, client: redis.Redis) -> None:
        """Accept the configured public Redis client for deterministic tests."""
        self.client = client

    @classmethod
    def connect(cls, config: DatabaseConfig) -> RefreshStore:
        """Use the existing Redis endpoint with finite connection and command waits."""
        if config.standalone_mode:
            raise ConnectionError("WAN refresh is unavailable without shared Redis.")
        return cls(
            redis.Redis(
                host=config.redis_host,
                port=config.redis_port,
                password=config.redis_password or None,
                decode_responses=True,
                socket_connect_timeout=1,
                socket_timeout=1,
                retry_on_timeout=False,
                retry=Retry(NoBackoff(), 0),
            )
        )

    def acquire(self, org_id: str) -> RefreshLease:
        """Allow at most one bounded WAN refresh every five minutes per org."""
        IdentityValidator.identifier(org_id, "org_id")
        token = secrets.token_hex(32)
        logger.info("Acquire shared WAN refresh admission for organization %s.", org_id)
        if not self.client.set(f"misthelper:wan:v1:refresh:{org_id}", token, nx=True, ex=300):
            raise ConnectionError("WAN refresh cooldown is active. Use the cached snapshot.")
        logger.debug("Shared WAN refresh admission granted.")
        return RefreshLease(self.client, org_id, token)

    def cached(self, org_id: str, gateway: GatewayIdentity | None = None) -> dict[str, object] | None:
        """Return the newer of the selected gateway entry and the organization snapshot."""
        IdentityValidator.identifier(org_id, "org_id")
        organization = self._read(f"misthelper:wan:v1:snapshot:{org_id}", org_id)  # Read the organization snapshot.
        if gateway is None:  # An organization read needs no gateway comparison.
            return organization
        scoped = self._read(self._gateway_key(org_id, gateway), org_id)  # Read the selected gateway entry.
        if scoped is None:  # Use the organization snapshot when no gateway entry exists.
            return organization
        if organization is None or self._collected(scoped) >= self._collected(organization):  # Keep the newer entry.
            return scoped
        return organization

    @staticmethod
    def _collected(snapshot: dict[str, object]) -> datetime:
        """Read the collection time of one cached entry so the newer entry can win."""
        return datetime.fromisoformat(str(snapshot["collected_at_utc"]))

    def _read(self, key: str, org_id: str) -> dict[str, object] | None:
        """Decode one cached entry and refuse another tenant or synthetic provenance."""
        raw = self.client.get(key)
        if raw is None:
            return None
        snapshot = json.loads(raw)
        if not isinstance(snapshot, dict) or snapshot.get("org_id") != org_id or snapshot.get("provenance") != "live":
            raise ValueError("WAN cached snapshot has invalid organization or live provenance.")
        return snapshot

    def publish(self, org_id: str, snapshot: dict[str, object]) -> None:
        """Cache only a complete live org snapshot for one hour, never history."""
        if snapshot.get("provenance") != "live":
            raise ValueError("WAN cache requires live provenance.")
        if snapshot.get("org_id") != IdentityValidator.identifier(org_id, "org_id"):
            raise ValueError("WAN cache organization does not match.")
        logger.info("Write the recent WAN snapshot cache for organization %s.", org_id)
        self.client.set(
            f"misthelper:wan:v1:snapshot:{org_id}", json.dumps(snapshot, allow_nan=False, sort_keys=True), ex=3600
        )
        logger.debug("Cached the recent WAN snapshot.")

    def publish_gateway(self, org_id: str, target: GatewayIdentity, snapshot: dict[str, object]) -> None:
        """Cache the selected gateway's live snapshot for one hour without replacing the organization entry."""
        if snapshot.get("provenance") != "live":
            raise ValueError("WAN gateway cache requires live provenance.")
        if snapshot.get("org_id") != IdentityValidator.identifier(org_id, "org_id"):
            raise ValueError("WAN gateway cache organization does not match.")
        self._require_gateway_rows(snapshot, target)  # Refuse rows from another site or gateway before any write.
        logger.info("Write the recent WAN gateway snapshot cache for the selected gateway.")
        scoped = {**snapshot, "scope": "gateway"}  # Mark the entry so pages label it as the selected gateway.
        self.client.set(self._gateway_key(org_id, target), json.dumps(scoped, allow_nan=False, sort_keys=True), ex=3600)
        logger.debug("Cached the recent selected gateway snapshot.")

    @staticmethod
    def _gateway_key(org_id: str, target: GatewayIdentity) -> str:
        """Scope the key by organization, site, and gateway so no other entry changes."""
        return f"misthelper:wan:v1:gateway-snapshot:{org_id}:{target.site.site_id}:{target.gateway_id}"

    @staticmethod
    def _require_gateway_rows(snapshot: dict[str, object], target: GatewayIdentity) -> None:
        """Refuse port or peer rows that name another site or gateway."""
        for key in ("ports", "peers"):  # Check each row list of the selected gateway entry.
            rows = snapshot.get(key)
            if not isinstance(rows, list):  # Refuse a missing or malformed row list.
                raise ValueError("WAN gateway snapshot rows must be lists.")
            for row in rows:  # Compare each row with the selected gateway identity.
                if not isinstance(row, dict):
                    raise ValueError("WAN gateway snapshot rows must be objects.")
                site_id, mac = row.get("site_id"), row.get("mac")  # Read scope fields that may be absent.
                if (not IdentityValidator.is_missing(site_id) and site_id != target.site.site_id) or (
                    not IdentityValidator.is_missing(mac) and mac != target.gateway_id
                ):
                    raise ValueError("WAN gateway snapshot rows do not match the selected gateway.")
