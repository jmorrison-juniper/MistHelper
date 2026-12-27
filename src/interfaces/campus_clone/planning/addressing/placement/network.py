"""Define the network type used by the placement rules."""

import ipaddress

NetworkType = ipaddress.IPv4Network | ipaddress.IPv6Network
