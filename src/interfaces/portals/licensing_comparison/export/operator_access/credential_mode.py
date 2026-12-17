"""Validate the credential source before licensing routes become available."""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class OperatorSettings:
    """Keep the explicit account mode and the bounded browser-session policy."""

    mode: str
    ttl_seconds: int
    max_sessions: int = 10


class CredentialModeResolver:
    """Reject ambiguous credential sources and unsupported process routing."""

    @classmethod
    def resolve(cls, config: Mapping[str, object], environment: Mapping[str, str] | None = None) -> OperatorSettings:
        """Read application overrides without inspecting the shared Mist session."""
        source = os.environ if environment is None else environment
        values = {
            key: config[key] if key in config else source[key]
            for key in (
                "MISTHELPER_LICENSING_CREDENTIAL_MODE",
                "MISTHELPER_OPERATOR_SESSION_TTL_SECONDS",
                "WEB_CONCURRENCY",
            )
            if key in config or key in source
        }
        mode = cls._mode(values.get("MISTHELPER_LICENSING_CREDENTIAL_MODE", "operator"))
        lifetime = cls._integer(values, "MISTHELPER_OPERATOR_SESSION_TTL_SECONDS", 28800, (900, 43200))
        if mode == "operator" and cls._integer(values, "WEB_CONCURRENCY", 1, (1, 128)) != 1:
            logger.error("Operator licensing requires one application worker.")
            raise ValueError("multiple_workers_detected")
        logger.debug("Resolved the licensing credential mode as %s.", mode)
        return OperatorSettings(mode, lifetime)

    @staticmethod
    def _mode(value: object) -> str:
        """Require one exact mode instead of a credential fallback."""
        if not isinstance(value, str) or value not in ("operator", "shared_environment"):
            logger.error("The licensing credential mode is invalid.")
            raise ValueError("invalid_credential_mode")
        return value

    @staticmethod
    def _integer(values: Mapping[str, object], key: str, default: int, bounds: tuple[int, int]) -> int:
        """Reject invalid lifetime or worker-count settings without printing their values."""
        value = values.get(key, default)
        reason = "invalid_session_lifetime" if key.endswith("TTL_SECONDS") else "invalid_worker_count"
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            logger.error("Operator setting %s has an invalid type.", key)
            raise ValueError(reason)
        try:
            number = int(value)
        except ValueError:
            logger.error("Operator setting %s is not a whole number.", key)
            raise ValueError(reason) from None
        if not bounds[0] <= number <= bounds[1]:
            logger.error("Operator setting %s exceeds its supported bounds.", key)
            raise ValueError(reason)
        return number
