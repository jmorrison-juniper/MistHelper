"""Protocol for the injected read-only identity request."""

from typing import Protocol  # Describe the SDK read function without naming its module


class SelfReader(Protocol):
    """Describe the injected read-only identity request."""

    def __call__(self, mist_session: object) -> object:
        """Return one SDK response."""
