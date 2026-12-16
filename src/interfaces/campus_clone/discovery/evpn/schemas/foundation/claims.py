"""Hold the claims that each EVPN read result states it cannot prove."""

from __future__ import annotations

LIST_NOT_PROVEN: tuple[str, ...] = (
    "complete inventory",
    "consistent snapshot",
    "write authorization",
    "organization-level permission",
)  # Claims that a paged list read cannot prove
DETAIL_NOT_PROVEN: tuple[str, ...] = (
    "consistent snapshot with the list",
    "write authorization",
    "configuration safety",
    "destination conflict",
)  # Claims that one topology read cannot prove
