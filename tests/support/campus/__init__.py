"""Share synthetic Mist transport data without importing the test runner in a private worker."""

OFFLINE_HTTP = """
import socket
from unittest.mock import patch
with patch.object(socket, "has_ipv6", False):  # Prevent the HTTP library from binding ::1 before the network guard.
    from tests.unit.mist_access_auth_operator.worker.fake_mist_http import install_network_block
install_network_block()  # Reject connections and DNS requests for the rest of this synthetic process.
"""
