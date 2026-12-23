"""Exercise real worker commands against a fixed set of synthetic SDK responses."""

import json
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import requests
from mistapi import APISession

from src.mist.access.auth.operator.identity.identity import OperatorIdentity

USER, MSP, PROD, WEST, LAB, EAST, FLOOR, NEW, OTHER = (str(UUID(int=index)) for index in range(1, 10))
DESTINATION = f"/api/v1/orgs/{LAB}/networktemplates"
GATEWAYS = f"/api/v1/orgs/{LAB}/gatewaytemplates"
LAB_NETWORKS = f"/api/v1/orgs/{LAB}/networks"
LAB_DERIVED = f"/api/v1/sites/{EAST}/networktemplates/derived"
SITES = f"/api/v1/orgs/{LAB}/sites"
PROFILES = f"/api/v1/orgs/{LAB}/deviceprofiles"
NEW_SITE = str(UUID(int=101))
TRANSLATED = {"name": "lab-floor", "networks": {"users": {"vlan_id": 40, "subnet": "172.20.1.0/24"}}}


class CampusTransport:
    """Keep a separate inventory for each private worker without constructing a second planner."""

    def __init__(self) -> None:
        """Use the real SDK functions and replace only their transport."""
        self.session = Mock(spec=APISession)
        self.session._session = requests.Session()
        self.session._MAX_429_RETRIES = 3
        self.session.mist_get.side_effect = self.read
        self.session.mist_post.side_effect = self.create
        self.identity = OperatorIdentity(USER, "operator@example.invalid", {}, True)
        self.grant = {"scope": "msp", "msp_id": MSP, "role": "admin"}
        self.detail = {"id": FLOOR, "org_id": PROD, "name": "floor"}
        self.detail["networks"] = {"users": {"vlan_id": 40, "subnet": "10.0.0.0/24"}}
        self.target: list[dict[str, object]] = []
        self.expected_switch = TRANSLATED
        self.gateway = {
            "id": OTHER,
            "org_id": PROD,
            "name": "edge",
            "type": "standalone",
            "router_id": "10.0.0.2",
            "networks": [{"name": "users", "subnet": "10.0.0.0/24", "gateway": "10.0.0.1"}],
        }
        self.gateways: list[dict[str, object]] = []
        self.profiles: list[dict[str, object]] = []
        self.profile_reads: list[str] = []
        self.lab_gateways: list[dict[str, object]] = []
        self.services: list[dict[str, object]] = []
        self.lab_services: list[dict[str, object]] = []
        self.policies: dict[str, list[dict[str, object]]] = {}
        self.networks: list[dict[str, object]] = []
        self.source_networks: list[dict[str, object]] = [
            {
                "id": OTHER,
                "org_id": PROD,
                "name": "users",
                "vlan_id": 40,
                "subnet": "10.0.0.0/24",
                "gateway": "10.0.0.9",
            },
            {"id": FLOOR, "org_id": PROD, "name": "voice", "routed_for_networks": ["users", "transit"]},
        ]
        self.source_sites: list[dict[str, object]] = [{"id": WEST, "org_id": PROD, "name": "West"}]
        self.source_site = {"id": WEST, "org_id": PROD, "networktemplate_id": FLOOR, "gatewaytemplate_id": OTHER}
        self.source_gateways = [{"id": OTHER, "org_id": PROD}]
        self.lab_sites: list[dict[str, object]] = [{"id": EAST, "org_id": LAB, "name": "East"}]
        self.lab_site = {"id": EAST, "org_id": LAB}
        self.lab_settings: dict[str, object] = {"site_id": EAST, "org_id": LAB}
        self.derived = [{"id": FLOOR, "org_id": PROD}]
        self.lab_derived: list[dict[str, object]] = []
        self.devices = {
            WEST: [
                {"id": FLOOR, "site_id": WEST, "type": "switch", "model": "EX4400-48P", "mac": "02:00:00:00:00:AB"},
                {"id": OTHER, "site_id": WEST, "type": "gateway"},
            ],
            EAST: [{"id": NEW, "site_id": EAST, "type": "switch", "model": "EX4100-48P"}],
        }
        self.fabric = {"id": OTHER, "site_id": WEST, "org_id": PROD, "for_site": True}
        self.options = {
            "underlay": {"subnet": "10.1.0.0/24", "as_base": 64512},
            "vs_instances": {"blue": {"networks": ["users"]}},
        }
        self.members = [{"mac": "0200000000ab", "role": "border"}, {"mac": "0200000000cc", "role": "access"}]
        self.lab_fabric: list[dict[str, object]] = []
        self.organization_fabric: list[dict[str, object]] = []
        self.paths: list[str] = []

    def mapped_switches(self) -> None:
        """Keep the same model on both sides so that only explicit pairs determine the link direction."""
        model = {"type": "switch", "model": "EX4400-48P"}
        self.devices[WEST][1] = {**model, "site_id": WEST, "id": OTHER, "mac": "0200000000cc"}
        self.devices[EAST] = [
            {**model, "site_id": EAST, "id": NEW, "mac": "020000000011"},
            {**model, "site_id": EAST, "id": USER, "mac": "020000000012"},
        ]
        self.members[0].update(pod=2, evpn_id=7, downlinks=["0200000000cc"], esilaglinks=[])
        self.members[1].update(uplinks=["0200000000ab"])

    def build_switches(self) -> None:
        """Supply complete infrastructure without a virtual switch or an assigned lab topology."""
        self.mapped_switches()
        for site, index, usage in (
            (WEST, 0, "downlink"),
            (WEST, 1, "uplink"),
            (EAST, 0, "uplink"),
            (EAST, 1, "uplink"),
        ):
            self.devices[site][index]["port_config"] = {
                "xe-0/0/41": {"usage": f"evpn_{usage}", "description": "PRIVATE-PORT"}
            }
        self.fabric["pod_names"] = {"1": "Building A", "2": "Distribution"}
        self.members[0]["config"] = {"port_config": {"xe-0/0/41": {"usage": "evpn_uplink"}}}
        self.fabric["switch_configs"] = {
            "02:00:00:00:00:AB": {
                "port_config": {"xe-0/0/41": {"usage": "evpn_downlink", "description": "PRIVATE-OVERRIDE"}}
            }
        }
        self.members[0].update(pods=[3, 1], router_id="10.2.0.9", downlink_ips=["10.1.0.5/31"])
        self.options.pop("vs_instances")
        self.options.update(routed_at="edge", overlay={"as": 64530}, auto_router_id_subnet="10.2.0.0/24")
        self.session.mist_post.side_effect = self.generate

    def generate(self, uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Return generated data without changing either simulated site."""
        assert uri == f"/api/v1/sites/{EAST}/evpn_topologies" and body["overwrite"] is False
        assert set(body) == {"name", "switches", "evpn_options", "pod_names", "overwrite"}
        assert body["pod_names"] == {"1": "Building A", "2": "Distribution"}
        assert self.session._MAX_429_RETRIES == self.session._session.max_redirects == 0
        assert body["switches"] == [
            {
                "mac": "020000000012",
                "role": "border",
                "pod": 2,
                "pods": [3, 1],
                "downlinks": ["020000000011"],
                "esilaglinks": [],
            },
            {"mac": "020000000011", "role": "access", "uplinks": ["020000000012"]},
        ]
        assert body["evpn_options"] == {
            "underlay": {"subnet": "172.20.1.0/24", "as_base": 64512},
            "overlay": {"as": 64530},
            "routed_at": "edge",
            "auto_router_id_subnet": "172.20.2.0/24",
        }
        data = json.loads(json.dumps(body))
        data["switches"][0].update(router_id="172.20.2.9", downlink_ips=["172.20.1.5/31"])
        data["switches"][1].update(router_id="172.20.2.10")
        return SimpleNamespace(status_code=200, proxy_error=False, data=data, next=None)

    def dual_routers(self) -> None:
        """Use identical names for different policies to detect cross-router substitution."""
        routers = []
        for offset, identifier in enumerate((OTHER, USER), start=2):
            neighbor = {"neighbor_as": 64520 + offset, "import_policy": "edge"}
            group = {
                "via": "lan",
                "type": "external",
                "local_as": 64510 + offset,
                "bfd_multiplier": offset + 1,
                "networks": ["users"],
                "neighbors": {f"10.0.0.{offset + 10}": neighbor},
            }
            term = {"matching": {"prefix": ["10.0.0.128/25"]}, "actions": {"accept": offset == 2}}
            routers.append(
                {
                    "id": identifier,
                    "org_id": PROD,
                    "site_id": WEST,
                    "type": "gateway",
                    "model": "SSR120",
                    "router_id": f"10.0.0.{offset}",
                    "bgp_config": {"inside": group},
                    "notes": "PRIVATE-DEVICE",
                    "routing_policies": {"edge": {"terms": [term]}},
                }
            )
        self.devices[WEST][1:] = routers

    def router_interfaces(self, *, ipv6: bool) -> None:
        """Keep two independent host offsets on the same fabric network."""
        self.dual_routers()
        network = {"name": "users", "subnet": "10.0.0.0/24"}
        if ipv6:
            network["subnet6"] = "2001:db8:1::/64"
            self.source_networks[0]["subnet6"] = network["subnet6"]
        for number, router in enumerate(self.devices[WEST][1:], 1):
            router["networks"] = [network.copy()]
            settings = {
                "type": "static",
                "ip": f"10.0.0.6{number}",
                "netmask": "24",
                "secondary_ips": [f"10.0.0.7{number}/24"],
            }
            if ipv6:
                settings.update(type6="static", ip6=f"2001:db8:1::6{number}", netmask6="/64")
            router["ip_configs"] = {"users": settings}

    def shared_switch(self) -> None:
        """Use the same VLAN and both router prefixes for the switch interface."""
        network = {"vlan_id": 40, "subnet": "10.0.0.0/24", "subnet6": "2001:db8:1::/64"}
        settings = {"type": "static", "ip": "10.0.0.17", "type6": "static", "ip6": "2001:db8:1::17"}
        self.devices[WEST][0].update(org_id=PROD, networks={"users": network}, other_ip_configs={"users": settings})

    def application_policy(self) -> None:
        """Use explicit service dependencies and one unrelated private record."""
        self.gateway["service_policies"] = [
            {"name": "first", "action": "deny", "services": ["tools", "office"], "tenants": ["users"]},
            {"name": "last", "action": "allow", "services": ["voice", "tools"], "tenants": ["users"]},
        ]
        self.services = [
            {"org_id": PROD, "id": FLOOR, "name": "office", "type": "apps", "apps": ["office365"]},
            {"org_id": PROD, "id": OTHER, "name": "voice", "type": "app_categories", "app_categories": ["Media"]},
            {"org_id": PROD, "id": NEW, "name": "tools", "type": "custom", "addresses": ["10.0.0.64/26"]},
            {"org_id": PROD, "id": WEST, "name": "unrelated", "description": "PRIVATE-MARKER"},
        ]

    def matched_services(self) -> None:
        """Give the lab independent service identities and a translated custom rule."""
        self.application_policy()
        self.gateway["service_policies"][0].update(local_routing=False, appqoe={"enabled": True})
        self.gateway["service_policies"][1].update(local_routing=True, appqoe={"enabled": False})
        self.services[1]["app_subcategories"] = ["Video", "Audio"]
        self.services[1].update(failover_policy="non_revertible", sle_enabled=False)
        self.services[2].update(client_limit_down=0, service_limit_up=300000, ssr_relaxed_tcp_state_enforcement=True)
        self.services[2]["specs"] = [{"protocol": "tcp", "port_range": "8080,8443"}]
        self.lab_services = [
            {**row, "org_id": LAB, "id": str(UUID(int=300 + index))} for index, row in enumerate(self.services[:3])
        ]
        self.lab_services[2]["addresses"] = ["172.20.1.64/26"]
        self.derived_services = {
            WEST: [{**row, "site_id": WEST} for row in self.services[:3]],
            EAST: [{**row, "site_id": EAST} for row in self.lab_services],
        }

    def link_policy(self) -> None:
        """Give the first rule separate source and lab identities without sharing mutable evidence."""
        first = self.gateway["service_policies"][0]
        for index, (owner, site) in enumerate(((PROD, WEST), (LAB, EAST)), 601):
            rule = {**deepcopy(first), "org_id": owner, "id": str(UUID(int=index))}
            self.policies[owner] = [rule]
            self.policies[site] = [{**deepcopy(rule), "site_id": site}]
        self.gateway["service_policies"][0] = {"servicepolicy_id": self.policies[PROD][0]["id"]}

    def _sites(self) -> dict[str, object]:
        """Return site data for only the two selected organizations."""
        return {
            f"/api/v1/orgs/{PROD}/sites": self.source_sites,
            f"/api/v1/orgs/{LAB}/sites": self.lab_sites,
            f"/api/v1/sites/{WEST}": self.source_site.copy(),
            f"/api/v1/sites/{EAST}": self.lab_site,
            **{f"/api/v1/sites/{NEW_SITE}": row for row in self.lab_sites if row["id"] == NEW_SITE},
            f"/api/v1/sites/{EAST}/setting": self.lab_settings,
            **{f"/api/v1/sites/{site}/devices": devices for site, devices in self.devices.items()},
            f"/api/v1/sites/{WEST}/evpn_topologies": [self.fabric],
            f"/api/v1/sites/{WEST}/evpn_topologies/{OTHER}": {
                **self.fabric,
                "switches": self.members,
                "evpn_options": self.options,
            },
            f"/api/v1/sites/{EAST}/evpn_topologies": self.lab_fabric,
            f"/api/v1/orgs/{LAB}/evpn_topologies": self.organization_fabric,
            **{f"/api/v1/orgs/{LAB}/evpn_topologies/{row['id']}": row for row in self.organization_fabric},
            **{f"/api/v1/sites/{EAST}/evpn_topologies/{row['id']}": row for row in self.lab_fabric},
            f"/api/v1/sites/{WEST}/gatewaytemplates/derived": self.source_gateways,
            f"/api/v1/sites/{EAST}/gatewaytemplates/derived": self.lab_gateways,
            f"/api/v1/sites/{WEST}/sitetemplates/derived": [],
            f"/api/v1/sites/{EAST}/sitetemplates/derived": [{"id": NEW, "org_id": LAB}],
            f"/api/v1/sites/{WEST}/networktemplates/derived": self.derived,
            LAB_DERIVED: self.lab_derived,
        }

    def read(self, uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Refuse any path outside the selected MSP and both sites."""
        self.paths.append(uri)
        if "/servicepolicies" in uri:
            key = uri.split("/")[4]
            derived = key in (WEST, EAST)
            expected = f"sites/{key}/servicepolicies/derived" if derived else f"orgs/{key}/servicepolicies"
            assert uri == f"/api/v1/{expected}"
            assert query == ({"resolve": "True"} if derived else {"limit": "1000", "page": "1"})
            data = self.policies[key]
            headers = {"X-Page-Page": "1", "X-Page-Limit": "1000", "X-Page-Total": str(len(data))}
            return SimpleNamespace(status_code=200, proxy_error=False, headers=headers, data=deepcopy(data), next=None)
        if uri.endswith("/services/derived"):
            site = uri.split("/")[4]
            assert site in (WEST, EAST) and query == {"resolve": "True"}
            data = self.derived_services[site]
            return SimpleNamespace(status_code=200, proxy_error=False, headers={}, data=data, next=None)
        if uri == PROFILES:
            assert query and query["type"] in ("ap", "gateway", "switch")
            self.profile_reads.append(query["type"])
        if uri == f"/api/v1/orgs/{LAB}/evpn_topologies":
            assert query == {"for_site": "false", "limit": "6", "page": "1"}
        profile = {"id": self.identity.mist_user_id, "email": self.identity.email, "privileges": [self.grant]}
        rows = {
            "/api/v1/self": profile,
            f"/api/v1/msps/{MSP}/orgs": [
                {"id": PROD, "msp_id": MSP, "name": "Production"},
                {"id": LAB, "msp_id": MSP, "name": "Test"},
            ],
            **self._sites(),
            f"/api/v1/orgs/{PROD}/networktemplates/{FLOOR}": self.detail,
            DESTINATION: self.target,
            f"/api/v1/orgs/{PROD}/gatewaytemplates/{OTHER}": self.gateway,
            GATEWAYS: self.gateways,
            PROFILES: [row for row in self.profiles if row["type"] == (query or {}).get("type")],
            **{f"{PROFILES}/{row['id']}": row for row in self.profiles},
            **{f"{GATEWAYS}/{row['id']}": row for row in self.gateways},
            f"/api/v1/orgs/{PROD}/networks": self.source_networks,
            f"/api/v1/orgs/{PROD}/services": self.services,
            f"/api/v1/orgs/{LAB}/services": self.lab_services,
            LAB_NETWORKS: self.networks,
            **{f"{DESTINATION}/{row['id']}": row for row in self.target},
        }
        data = rows[uri]
        total = len(data) if isinstance(data, list) else 1
        headers = {"X-Page-Page": "1", "X-Page-Limit": (query or {}).get("limit", "100"), "X-Page-Total": str(total)}
        return SimpleNamespace(status_code=200, proxy_error=False, headers=headers, data=data, next=None)

    def create(self, uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Prove that a single POST uses the translated body and never attaches a device."""
        assert self.paths[-1] == uri and uri in (DESTINATION, GATEWAYS, SITES, PROFILES)
        assert self.session._MAX_429_RETRIES == self.session._session.max_redirects == 0
        row = {"org_id": LAB, "id": NEW, **body}
        if uri == PROFILES:
            assert self.profile_reads[-3:] == ["ap", "switch", "gateway"]
            assert body["type"] in ("switch", "gateway") and not {"id", "org_id", "site_id"}.intersection(body)
            if body["type"] == "switch":
                assert set(body) == {"name", "type", "networks", "other_ip_configs"}
            row["id"] = str(UUID(int=201 + len(self.profiles)))
            self.profiles.append(row.copy())
        elif uri == SITES:
            assert body == {
                "name": "lab-floor",
                "networktemplate_id": self.target[0]["id"],
                "gatewaytemplate_id": self.gateways[0]["id"],
            }
            row["id"] = NEW_SITE
            self.lab_sites.append(row.copy())
        elif uri == GATEWAYS:
            assert body["type"] == "standalone" and body["name"].startswith("lab-")
            if self.policies:
                assert body["service_policies"] == [
                    {"servicepolicy_id": self.policies[LAB][0]["id"]},
                    self.gateway["service_policies"][1],
                ]
            self.gateways.append(row)
        else:
            assert body == self.expected_switch
            self.target.append(row)
        return SimpleNamespace(status_code=200, proxy_error=False, data=row, next=None)
