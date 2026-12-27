"""Error type for every site list failure. Messages name the field or the status, never a secret."""


class SiteDiscoveryError(ValueError):
    """Report the first invalid input, failed request, or inconsistent response."""
