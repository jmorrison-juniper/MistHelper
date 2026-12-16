"""Hold the error type that every EVPN discovery schema and validator raises."""

from __future__ import annotations


class EvpnDiscoveryError(ValueError):
    """Report the first invalid input, failed request, or inconsistent response."""
