"""Prepare an incomplete gateway BGP preview that never authorizes a Mist write."""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from src.interfaces.campus_clone.planning.routing.gateway.errors import GatewayBgpError
from src.interfaces.campus_clone.planning.routing.gateway.rules import GatewayAddress
from src.interfaces.campus_clone.planning.routing.gateway.schema import GatewayBgpSchema

LOGGER = logging.getLogger(__name__)  # Name the logger after this module for operator traces


@dataclass(frozen=True)
class GatewayBgpPreview:
    """Hold an incomplete preview that cannot authorize a destination write."""

    configuration: dict[str, object] = field(repr=False)  # Hide translated addresses and policy names from repr output
    complete: Literal[False] = field(default=False, init=False)  # Dependencies are not proven complete
    write_authorized: Literal[False] = field(default=False, init=False)  # The preview never authorizes a write


class GatewayBgpPlanner:
    """Translate validated gateway BGP neighbor addresses in an incomplete preview."""

    @staticmethod
    def destination(source: str, translate: Callable[[str], str]) -> str:
        """Call the injected translation and reject a failed or cross-family result."""
        LOGGER.info("Translating a gateway BGP neighbor address for the preview.")  # Log before the injected call
        translated: str | None  # Hold the translated address or None after a failure
        try:
            translated = translate(source)  # Call the injected address translation
        except ValueError:
            translated = None  # Mark the failure without keeping the provider error text
        if translated is None:  # Stop when the translation did not produce a value
            raise GatewayBgpError.reject("A gateway BGP neighbor address translation failed.")
        LOGGER.debug("Received a translated gateway BGP neighbor address.")  # Log the result without the address
        translated_family = GatewayAddress.address(translated).version  # Read the IP family of the result
        if translated_family != GatewayAddress.address(source).version:  # Compare the IP families
            raise GatewayBgpError.reject("A gateway BGP neighbor address translation changes the address family.")
        return translated

    @classmethod
    def translate(
        cls, neighbors: dict[str, dict[str, object]], translate: Callable[[str], str]
    ) -> dict[str, dict[str, object]]:
        """Reject failed, colliding, unchanged, and cross-family translations."""
        result: dict[str, dict[str, object]] = {}  # Hold the translated neighbor map
        for source, settings in neighbors.items():  # Translate each neighbor in turn
            destination = cls.destination(source, translate)  # Translate and check one address
            collides = destination in neighbors or destination in result  # Detect a source or earlier destination match
            if collides:  # Reject a collision with a source or another destination
                raise GatewayBgpError.reject(
                    "A gateway BGP neighbor address translation conflicts with another address."
                )
            result[destination] = settings  # Keep the settings under the translated address
        return result

    def preview(self, source: object, translate: Callable[[str], str]) -> GatewayBgpPreview:
        """Return an incomplete preview that does not assert dependencies, permissions, or destination safety."""
        LOGGER.info("Validating gateway BGP settings for a read-only preview.")  # Log before validation
        config, neighbors = GatewayBgpSchema.validate(source)  # Validate every source field first
        LOGGER.debug("Validated the supported gateway BGP settings.")  # Log the validation outcome
        LOGGER.info("Translating gateway BGP neighbor addresses for the preview.")  # Log before translation
        config["neighbors"] = self.translate(neighbors, translate)  # Translate the validated neighbor map
        LOGGER.debug("Prepared an incomplete gateway BGP preview.")  # Log the outcome
        return GatewayBgpPreview(config)  # Return the preview that cannot authorize a write
