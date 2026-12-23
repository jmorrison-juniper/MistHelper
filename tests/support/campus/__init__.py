"""Share synthetic Mist transport data without importing the test runner in a private worker."""

OFFLINE_HTTP = """
import socket
from unittest.mock import patch
with patch.object(socket, "has_ipv6", False):  # Prevent the HTTP library from binding ::1 before the network guard.
    from tests.unit.mist_access_auth_operator.worker.fake_mist_http import install_network_block
install_network_block()  # Reject connections and DNS requests for the rest of this synthetic process.
import importlib
import sys
def defer_catalog(parent: str, module: str, names: object) -> bool:
    '''Keep unused SDK operations and credential stores outside the offline login path.'''
    if parent == "mistapi.__api_session":
        return module in {"hvac", "keyring"}
    return parent.startswith("mistapi.api.v1") and module.startswith("mistapi.api.v1")
previous_mode = sys.get_lazy_imports()
previous_filter = sys.get_lazy_imports_filter()
try:
    sys.set_lazy_imports_filter(defer_catalog)
    sys.set_lazy_imports("all")
    for catalog in ("self", "orgs", "sites", "msps"):
        importlib.import_module("mistapi.api.v1." + catalog)  # Load the real SDK indexes, not all their operations.
finally:
    sys.set_lazy_imports(previous_mode)  # The application must use its normal import policy.
    sys.set_lazy_imports_filter(previous_filter)
"""
