"""Report gateway BGP preview rejections without disclosing configuration values."""

from __future__ import annotations

import logging

LOGGER = logging.getLogger(__name__)  # Name the logger after this module for operator traces


class GatewayBgpError(ValueError):
    """Report an unsupported gateway BGP preview without disclosing configuration values."""

    @classmethod
    def reject(cls, reason: str) -> GatewayBgpError:
        """Log a fixed rejection reason and return the error for the caller to raise."""
        LOGGER.error(
            "Rejected the gateway BGP preview: %s", reason
        )  # Record the reason without any configuration value
        return cls(reason)  # Return the error that carries only the fixed reason
