"""Typed error for identity discovery. Its message never carries a response body or a transport detail."""


class IdentityDiscoveryError(ValueError):
    """Report a failed identity read without the response contents."""
