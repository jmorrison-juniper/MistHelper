"""Error type that every device inventory check raises."""


class SiteDeviceInventoryError(ValueError):
    """Report the first invalid input, failed request, or inconsistent response."""
