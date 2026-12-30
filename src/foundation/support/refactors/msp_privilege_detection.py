"""Read MSP grants without changing the active session.

Use ``lookup_msp_privileges`` to distinguish a failed profile read from an account without grants.
Use ``detect_msp_privileges`` when the caller needs only the grant list.
"""

from __future__ import annotations  # Enable postponed evaluation for forward-ref typing on 3.10+

import logging  # Structured action logging per Constitution VII
from dataclasses import dataclass  # Keep the result and the grants from the same profile read.
from typing import Any  # session + priv-grant values are dynamically typed at the mistapi seam

logger = logging.getLogger(__name__)  # Keep refactor logs tied to this module.


@dataclass(frozen=True)
class MspPrivilegeLookup:
    """Distinguish unverified access from a profile with no MSP grants."""

    succeeded: bool  # Only a valid profile can establish the scope.
    grants: list[dict[str, Any]]  # Retain the grant format that inventory and login share.


def _extract_msp_name(response: Any) -> str | None:
    """Return the 'name' string from an MSP details response, or None when absent/malformed."""
    logger.debug("_extract_msp_name: entry")  # BEFORE: trace helper entry
    data = getattr(response, "data", None)  # Unwrap the response payload if present
    if not isinstance(data, dict):  # Need a dict payload to read the name field
        logger.debug("_extract_msp_name: response.data is not a dict, returning None")  # AFTER: no-data trace
        return None  # Malformed or empty response
    name = data.get("name")  # Extract the MSP's name field
    result = name if isinstance(name, str) else None  # Return the name only if it is a valid string
    logger.debug("_extract_msp_name: exit -- name=%s", "<set>" if result else "None")  # AFTER: success trace
    return result  # Yield the resolved name (or None when absent)


def _fetch_msp_name(msp_id: str, session: Any) -> str | None:
    """Fetch MSP name from the MSP details API when not carried inside the privilege grant."""
    logger.info("Reading the missing MSP name.")  # Do not log the identifier from the profile.
    if session is None:  # No active session to query with
        logger.debug("_fetch_msp_name: no session, returning None")  # AFTER: no-session trace
        return None  # Cannot look anything up
    try:  # API call and payload parsing may fail. Degrade to None on any error
        import mistapi.api.v1.msps.msps as msps_api  # Lazy import of MSP details endpoint

        response = msps_api.getMspDetails(session, msp_id)  # Fetch the MSP record by ID via the shared session
        result = _extract_msp_name(response)  # Pull the name from the payload (None when absent/malformed)
        logger.debug("_fetch_msp_name: exit -- result=%s", "<set>" if result else "None")  # AFTER: success trace
        return result  # Hand back the resolved name (or None)
    except (AttributeError, ImportError, LookupError, OSError, RuntimeError, TypeError, ValueError) as error:
        logger.error("MSP name lookup failed: %s.", type(error).__name__)  # Exclude private request details.
        return None  # Default to None when the name cannot be resolved


def _msp_resolve_name(msp_id: str, priv: dict[str, Any], session: Any) -> str:
    """Resolve a human-readable MSP name from a grant, falling back to the MSP API or a short id label."""
    logger.info("Resolving the MSP display name.")  # Keep the profile out of the log.
    msp_name = priv.get("msp_name") or priv.get("name")  # The API uses different keys across versions.
    if not msp_name or msp_name == "Unknown":  # Name absent or placeholder.
        resolved = _fetch_msp_name(msp_id, session) or f"MSP-{msp_id[:8]}"  # Look it up, else derive short label.
        logger.debug("Resolved a missing MSP display name.")  # Only report the outcome.
        return resolved  # Return the fallback name
    logger.debug("_msp_resolve_name: exit -- using grant-provided name")  # AFTER: happy-path trace
    return str(msp_name)  # The grant already carried a usable name (str-coerced for return typing)


def _msp_parse_one_privilege(priv: Any, session: Any) -> dict[str, Any] | None:
    """Parse one privilege grant into a normalized MSP record, or None when it is not a valid MSP grant."""
    logger.info("Checking the profile entry for an MSP grant.")  # Do not print the grant.
    if not (isinstance(priv, dict) and priv.get("msp_id")):  # Only MSP-scoped dict grants qualify.
        logger.debug("_msp_parse_one_privilege: not an MSP grant, returning None")  # AFTER: non-msp trace
        return None  # Not an MSP grant. Skip it.
    msp_id = priv.get("msp_id")  # Extract the MSP identifier.
    if not msp_id or not isinstance(msp_id, str):  # Guard against missing/invalid IDs.
        logger.debug("_msp_parse_one_privilege: msp_id missing or non-str, returning None")  # AFTER: bad-id trace
        return None  # Skip malformed grants.
    msp_name = _msp_resolve_name(msp_id, priv, session)  # Resolve the human-readable MSP name (using session).
    msp_info: dict[str, Any] = {  # Build a normalized record for this MSP grant.
        "msp_id": msp_id,  # The MSP's unique identifier.
        "msp_name": msp_name,  # Human-readable MSP name.
        "role": priv.get("role", "unknown"),  # The user's role within this MSP.
        "scope": priv.get("scope", "unknown"),  # The scope of the grant.
    }
    logger.debug("_msp_parse_one_privilege: exit -- built normalized MSP record")  # AFTER: success trace
    return msp_info  # Hand back the normalized MSP record.


def _msp_extract_from_user_data(user_data: dict[str, Any], session: Any) -> list[dict[str, Any]]:
    """Extract all MSP-scoped privilege records from a getSelf user-data payload."""
    logger.debug("_msp_extract_from_user_data: entry")  # BEFORE: trace extract entry
    privileges = user_data.get("privileges", [])  # Pull the list of privilege grants.
    logger.debug("MSP detection: parsing %s privilege entries", len(privileges))  # Log how many grants we'll scan.
    detected_msps: list[dict[str, Any]] = []  # Accumulate any MSP-scoped privileges we find.
    for priv in privileges:  # Examine each privilege grant.
        msp_info = _msp_parse_one_privilege(priv, session)  # Normalize this grant (None when not an MSP grant).
        if msp_info is not None:  # The grant was a valid MSP grant.
            detected_msps.append(msp_info)  # Record it.
    logger.debug("_msp_extract_from_user_data: exit -- found %d MSP grant(s)", len(detected_msps))  # AFTER trace
    return detected_msps  # Return every MSP grant found in the payload.


def _msp_fetch_user_data(session: Any) -> dict[str, Any] | None:
    """Require a successful profile response before the grant list can determine scope."""
    import mistapi.api.v1.self.self as self_api  # Load the SDK only for an active session.

    logger.info("Reading the Mist profile to check MSP access.")  # Identify the read without account data.
    response = self_api.getSelf(session)  # Use the active session and its rate limits.
    status = getattr(response, "status_code", None)  # A transport failure can omit the status.
    if status is None and not hasattr(response, "data"):  # No response fields exist.
        logger.warning("MSP profile lookup failed: getSelf returned no response.")  # Distinguish missing data.
        return None  # Do not infer a scope.
    if not isinstance(status, int) or isinstance(status, bool):  # Do not echo an arbitrary status value.
        logger.warning("MSP profile lookup failed: getSelf returned no HTTP status.")  # No verified outcome.
        return None  # A body alone does not prove success.
    if not 200 <= status < 300:  # Error responses can also contain JSON objects.
        logger.warning("MSP profile lookup failed: getSelf returned HTTP %s. MSP access is not confirmed.", status)
        return None  # Ignore the error body.
    data = getattr(response, "data", None)  # A successful response can still lack a body.
    if not isinstance(data, dict):  # A proxy can return text instead of a profile.
        logger.warning("MSP profile lookup failed: profile body is not a JSON object. HTTP %d.", status)
        return None  # Reject non-profile data.
    if not isinstance(data.get("privileges"), list):  # An empty list is valid. A missing list is not.
        logger.warning("MSP profile lookup failed: profile has no privileges list. HTTP %d.", status)
        return None  # Do not substitute an empty list.
    logger.debug("Verified the MSP profile response with HTTP %d.", status)  # Record only the status.
    return data  # Preserve the existing grant parser.


def lookup_msp_privileges(session: Any) -> MspPrivilegeLookup:
    """Return the profile outcome and the grants that detect_msp_privileges exposes as a list."""
    if not session:  # A disconnected session cannot prove the account scope.
        logger.warning("MSP profile lookup failed: no active session.")  # Explain why the request did not run.
        return MspPrivilegeLookup(False, [])  # Do not contact Mist.
    try:  # Keep the SDK failure separate from a successful empty result.
        data = _msp_fetch_user_data(session)  # Validate one profile read.
    except (AttributeError, ImportError, LookupError, OSError, RuntimeError, TypeError, ValueError) as error:
        logger.warning("MSP profile lookup failed: getSelf raised %s.", type(error).__name__)  # Exclude the message.
        return MspPrivilegeLookup(False, [])  # No profile is available.
    if data is None:  # The response check already reported the reason.
        return MspPrivilegeLookup(False, [])  # Keep one warning per failure.
    logger.info("Extracting MSP grants from the verified profile.")  # Separate validation from grant parsing.
    grants = _msp_extract_from_user_data(data, session)  # Keep the current grant format.
    logger.debug("MSP profile lookup succeeded with %d MSP grant(s).", len(grants))  # Report only the count.
    return MspPrivilegeLookup(True, grants)  # Zero grants now mean confirmed absence.


def detect_msp_privileges(session: Any) -> list[dict[str, Any]]:
    """Return only grants. Use lookup_msp_privileges when the caller must verify absence."""
    return lookup_msp_privileges(session).grants  # Session and login callers store a list.
