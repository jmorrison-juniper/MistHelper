"""Browser identity cookie: its name, the shape of its value, and the table key derived from a value."""

from __future__ import annotations

import hashlib  # Digest of the identity, so the raw value is never a table key
import secrets  # Random identity, unguessable by another browser


class BrowserIdentity:
    """Creates, checks, and keys the opaque cookie that binds each sign-in request to one browser."""

    COOKIE_NAME = "misthelper_operator_browser"  # Opaque browser identity, set before the first sign-in
    MAX_LENGTH = 128  # Longer cookie values are treated as absent

    @staticmethod
    def new_token() -> str:
        """Return a new random identity with 32 random bytes, URL-safe text."""
        return secrets.token_urlsafe(32)  # Unguessable, so one browser cannot take another browser's identity

    @classmethod
    def is_valid(cls, value: str | None) -> bool:
        """Return True for a non-empty value within the length limit. Only the shape is checked."""
        return isinstance(value, str) and 0 < len(value) <= cls.MAX_LENGTH  # Missing, empty, or long values fail

    @staticmethod
    def key_of(token: str) -> str:
        """Return the table key for an identity. Only its digest is stored."""
        return hashlib.sha256(token.encode("utf-8")).hexdigest()  # One-way key, so the raw identity stays out of memory


def cookie_name_for_port(web_port: object, cookie_name: str = BrowserIdentity.COOKIE_NAME) -> str:
    """Return one operator cookie name for one portal port.

    Cookies share one jar per host, so ports must not share a name. The port comes only from the validated portal
    configuration, and the cookie name comes from a fixed application constant. A missing or invalid port raises.
    """
    if type(web_port) is not int or not 1024 <= web_port <= 65535:  # Only a configured listening port is trusted
        raise ValueError("web port is missing or invalid")  # Fixed message, no value echoed
    if not cookie_name:  # Empty names cannot identify a portal cookie
        raise ValueError("cookie name is missing or invalid")  # Fixed message, no value echoed
    return f"{cookie_name}_{web_port}"  # The host-wide browser jar separates this portal from other ports
