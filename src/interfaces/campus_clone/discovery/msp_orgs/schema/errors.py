"""Error type that every MSP organization discovery module raises."""


class MspOrgDiscoveryError(ValueError):
    """Report the first invalid input, failed request, or malformed response."""
