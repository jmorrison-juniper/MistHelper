"""Package for read-only EVPN topology discovery of one organization.

The package holds the record and request schemas, the response validators, the bounded discovery
class, and the factory that composes them. It has no write path, no menu operation, and no portal
route. Build a discovery with `EvpnDiscoveryFactory.build_read_only` from `factory.py`.
"""
