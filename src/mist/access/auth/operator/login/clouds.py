"""Cloud choices for operator sign-in, read from the installed mistapi cloud catalog.

The host list comes only from ``mistapi``. No host is typed in this repository, so a
catalog update in the pinned package reaches the sign-in form without a code change.
The four ``set_cloud`` literals are not used, because mistapi keeps them inside a
function body and exposes no constant for them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from mistapi.__api_session import CLOUDS  # Installed catalog of Mist clouds, one dict per cloud


@dataclass(frozen=True)
class CloudChoice:
    """One cloud the operator may select on the sign-in form."""

    short: str  # Display name from the catalog, for example "EMEA 01"
    host: str  # API host the worker must use, for example "api.eu.mist.com"


def _read_choices(catalog: list[Mapping[str, Any]]) -> tuple[CloudChoice, ...]:
    """Build the choices from the catalog, and fail closed when an entry has the wrong shape."""
    choices: list[CloudChoice] = []  # Validated entries only
    for entry in catalog:  # Each catalog row must carry both text fields
        short, host = entry.get("short"), entry.get("host")  # Required fields
        if not (isinstance(short, str) and short and isinstance(host, str) and host):  # Shape check
            raise RuntimeError("mistapi cloud catalog has an entry without short and host text")  # Fail closed
        choices.append(CloudChoice(short=short, host=host))  # Keep the validated pair
    if not choices:  # An empty catalog would offer no cloud at all
        raise RuntimeError("mistapi cloud catalog is empty")  # Fail closed
    return tuple(choices)  # Immutable snapshot


class OperatorCloudCatalog:
    """Public accessor for the cloud choices and the host validation of operator sign-in."""

    _CHOICES: tuple[CloudChoice, ...] = _read_choices(CLOUDS)  # Read once, when the module loads
    _HOSTS: frozenset[str] = frozenset(choice.host for choice in _CHOICES)  # Set for fast validation

    @classmethod
    def choices(cls) -> list[dict[str, str]]:
        """Return a fresh list of ``{"short": ..., "host": ...}`` dicts, in catalog order."""
        return [{"short": choice.short, "host": choice.host} for choice in cls._CHOICES]  # Copies only

    @classmethod
    def accepts(cls, host: str | None) -> bool:
        """Return True only when the host is exactly one catalog host."""
        return isinstance(host, str) and host in cls._HOSTS  # Exact match, no normalization
