"""Error types raised by the operator authentication module."""


class OperatorAuthenticationError(Exception):
    """Raised when Mist does not verify an operator, or the input is unusable."""


class OperatorAccessDenied(Exception):
    """Raised when a verified operator asks for an organization it may not reach."""
