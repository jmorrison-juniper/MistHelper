<!-- The tool python -m scripts.menu_api_map writes this page. Do not edit it by hand. -->

# Menu API endpoints: destructive

This page lists the Mist API endpoints of the 51 menu options in the `destructive` category.
A menu option in this category changes the Mist cloud configuration.

The index page explains how to read the map: [Menu API endpoint map](Menu-API-Endpoints).

Warning: a menu option in this category changes the live Mist cloud configuration. Make a change plan before you run one. The change can stop client traffic at a site.

## Overview

The overview diagram shows the SDK families that the menu options of this category use.
Each family node shows the number of menu options that use that family.
A menu option with three endpoints or more has a second diagram in its section.
That diagram links the menu option to the classes that send the requests, and each class to its endpoints.

```mermaid
flowchart LR
    root["destructive: 51 menu<br/>options"]
    root --> f_sites_devices["sites/devices<br/>27 menu options"]
    root --> f_orgs_sites["orgs/sites<br/>25 menu options"]
    root --> f_sites_stats["sites/stats<br/>16 menu options"]
    root --> f_orgs_gatewaytemplates["orgs/gatewaytemplates<br/>13 menu options"]
    root --> f_orgs_inventory["orgs/inventory<br/>12 menu options"]
    root --> f_orgs_deviceprofiles["orgs/deviceprofiles<br/>7 menu options"]
    root --> f_orgs_devices["orgs/devices<br/>7 menu options"]
    root --> f_sites_setting["sites/setting<br/>7 menu options"]
    root --> f_msps_orgs["msps/orgs<br/>5 menu options"]
    root --> f_orgs_ssr["orgs/ssr<br/>4 menu options"]
    root --> f_sites_sites["sites/sites<br/>4 menu options"]
    root --> f_orgs_orgs["orgs/orgs<br/>3 menu options"]
    root --> more["35 more families"]
```

## Menu 154

- Title: DESTRUCTIVE: Advanced AP firmware upgrade with mode selection - upgrade by site list/selection or by Gateway Template assignment
- Handler: `lambda: _build_firmware_manager(MainEntrypoint.context.apisession, ConfigUtils.get_cached_or_prompted_org_id()).execute_firmware_upgrade_with_mode_selection()`
- Shared helpers: [`CacheUtils`](Menu-API-Endpoints#cacheutils), [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`PromptUtils`](Menu-API-Endpoints#promptutils), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver), [`SourceDependencyResolverService`](Menu-API-Endpoints#sourcedependencyresolverservice)
- Endpoints: 17

```mermaid
flowchart LR
    menu["Menu 154:<br/>DESTRUCTIVE:<br/>Advanced AP firmware<br/>upg..."]
    menu --> c1["BulkAPFirmware<br/>Upgrader"]
    c1 --> e1["GET<br/>/api/v1/const<br/>/device_models"]
    c1 --> e2["GET<br/>/api/v1/orgs<br/>/{org_id}/devices<br/>/versions"]
    c1 --> e3["GET<br/>/api/v1/sites<br/>/{site_id}/devices"]
    c1 --> e4["POST<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/upgrade"]
    c1 --> e5["PUT<br/>/api/v1/sites<br/>/{site_id}/setting"]
    c1 --> e6["GET<br/>/api/v1/sites<br/>/{site_id}/stats<br/>/devices"]
    menu --> c2["FirmwareUpgradeStatusChecker"]
    c2 --> e7["GET<br/>/api/v1/orgs<br/>/{org_id}/devices<br/>/events/search"]
    c2 --> e8["GET<br/>/api/v1/orgs<br/>/{org_id}/logs<br/>/search"]
    c2 --> e9["GET<br/>/api/v1/orgs<br/>/{org_id}/ssr<br/>/upgrade"]
    c2 --> e10["GET<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/upgrade"]
    c2 --> e11["GET<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/upgrade<br/>/{upgrade_id}"]
    menu --> c3["FirmwareManager"]
    c3 --> e12["GET<br/>/api/v1/msps<br/>/{msp_id}/orgs"]
    menu --> more["5 more endpoints in<br/>the table"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/const/device_models` | [`const.device_models.listDeviceModels`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/constants/models/list-device-models) | [`BulkAPFirmwareUpgrader._request_device_models`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/bulk_ap_upgrader.py) | Reference |
| GET | `/api/v1/msps/{msp_id}/orgs` | [`msps.orgs.listMspOrgs`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/msps/orgs/list-msp-orgs) | [`FirmwareManager._fetch_msp_org_list`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/firmware_manager.py) | Call |
| GET | `/api/v1/orgs/{org_id}/devices/events/search` | [`orgs.devices.searchOrgDeviceEvents`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/devices/search-org-device-events) | [`FirmwareUpgradeStatusChecker._fetch_device_upgrade_events_24h`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/firmware_manager.py) | Call |
| GET | `/api/v1/orgs/{org_id}/devices/upgrade` | [`orgs.devices.listOrgDeviceUpgrades`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/list-org-device-upgrades) | [`FirmwareManager._fetch_org_upgrade_jobs`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/firmware_manager.py) | Call |
| GET | `/api/v1/orgs/{org_id}/devices/upgrade/{upgrade_id}` | [`orgs.devices.getOrgDeviceUpgrade`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/get-org-device-upgrade) | [`FirmwareManager._print_upgrade_job_detail_block`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/firmware_manager.py) | Call |
| GET | `/api/v1/orgs/{org_id}/devices/versions` | [`orgs.devices.listOrgAvailableDeviceVersions`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/list-org-available-device-versions) | [`BulkAPFirmwareUpgrader._step4_fetch_available_firmware`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/bulk_ap_upgrader.py) | Call |
| GET | `/api/v1/orgs/{org_id}/gatewaytemplates` | [`orgs.gatewaytemplates.listOrgGatewayTemplates`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/list-org-gateway-templates) | [`GatewayExportUtils.templates`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/gateway_export_utils.py) | Call |
| GET | `/api/v1/orgs/{org_id}/logs/search` | [`orgs.logs.listOrgAuditLogs`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/logs/list-org-audit-logs) | [`FirmwareUpgradeStatusChecker._fetch_audit_logs_24h`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/firmware_manager.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`APICoreFetchUtils.all_sites_with_limit`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/access/api/api_core_fetch_utils.py) | Call |
| GET | `/api/v1/orgs/{org_id}/ssr/upgrade` | [`orgs.ssr.listOrgSsrUpgrades`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/list-org-ssr-upgrades) | [`FirmwareUpgradeStatusChecker._fetch_ssr_upgrades_payload`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/firmware_manager.py) | Call |
| GET | `/api/v1/orgs/{org_id}/stats/devices` | [`orgs.stats.listOrgDevicesStats`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/stats/devices/list-org-devices-stats) | [`FirmwareManager._fetch_device_stats_for_monitoring`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/firmware_manager.py) | Call |
| GET | `/api/v1/sites/{site_id}/devices` | [`sites.devices.listSiteDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/list-site-devices) | [`BulkAPFirmwareUpgrader._request_site_aps`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/bulk_ap_upgrader.py) | Call |
| GET | `/api/v1/sites/{site_id}/devices/upgrade` | [`sites.devices.listSiteDeviceUpgrades`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/list-site-device-upgrades) | [`FirmwareUpgradeStatusChecker._check_single_site_upgrades`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/firmware_manager.py) | Call |
| POST | `/api/v1/sites/{site_id}/devices/upgrade` | [`sites.devices.upgradeSiteDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/upgrade-site-devices) | [`BulkAPFirmwareUpgrader._post_single_version_upgrade`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/bulk_ap_upgrader.py) | Call |
| GET | `/api/v1/sites/{site_id}/devices/upgrade/{upgrade_id}` | [`sites.devices.getSiteDeviceUpgrade`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/get-site-device-upgrade) | [`FirmwareUpgradeStatusChecker._safe_get_site_upgrade_data`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/firmware_manager.py) | Call |
| PUT | `/api/v1/sites/{site_id}/setting` | [`sites.setting.updateSiteSettings`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/setting/update-site-settings) | [`BulkAPFirmwareUpgrader._apply_settings_to_sites`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/bulk_ap_upgrader.py) | Call |
| GET | `/api/v1/sites/{site_id}/stats/devices` | [`sites.stats.listSiteDevicesStats`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/stats/devices/list-site-devices-stats) | [`BulkAPFirmwareUpgrader._call_site_stats_api`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/bulk_ap_upgrader.py) | Call |

## Menu 155

- Title: DESTRUCTIVE: Advanced Switch firmware upgrade with mode selection - upgrade by site list/selection or by Gateway Template assignment
- Handler: `lambda: _build_firmware_manager(MainEntrypoint.context.apisession, ConfigUtils.get_cached_or_prompted_org_id()).execute_switch_firmware_upgrade_with_mode_sel...`
- Shared helpers: [`CacheUtils`](Menu-API-Endpoints#cacheutils), [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`PromptUtils`](Menu-API-Endpoints#promptutils), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver), [`SourceDependencyResolverService`](Menu-API-Endpoints#sourcedependencyresolverservice)
- Endpoints: 7

```mermaid
flowchart LR
    menu["Menu 155:<br/>DESTRUCTIVE:<br/>Advanced Switch<br/>firmware..."]
    menu --> c1["BulkSwitchFirmware<br/>Upgrader"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}"]
    c1 --> e2["GET<br/>/api/v1/orgs<br/>/{org_id}/devices<br/>/versions"]
    c1 --> e3["GET<br/>/api/v1/orgs<br/>/{org_id}/inventory"]
    c1 --> e4["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
    c1 --> e5["GET<br/>/api/v1/sites<br/>/{site_id}/devices"]
    c1 --> e6["POST<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/upgrade"]
    menu --> c2["GatewayExportUtils"]
    c2 --> e7["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}` | [`orgs.orgs.getOrg`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/get-org) | [`BulkSwitchFirmwareUpgrader._validate_organization`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/bulk_switch_upgrader.py) | Call |
| GET | `/api/v1/orgs/{org_id}/devices/versions` | [`orgs.devices.listOrgAvailableDeviceVersions`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/list-org-available-device-versions) | [`BulkSwitchFirmwareUpgrader._fetch_firmware_from_api`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/bulk_switch_upgrader.py) | Call |
| GET | `/api/v1/orgs/{org_id}/gatewaytemplates` | [`orgs.gatewaytemplates.listOrgGatewayTemplates`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/list-org-gateway-templates) | [`GatewayExportUtils.templates`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/gateway_export_utils.py) | Call |
| GET | `/api/v1/orgs/{org_id}/inventory` | [`orgs.inventory.getOrgInventory`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/inventory/get-org-inventory) | [`BulkSwitchFirmwareUpgrader._call_inventory_api`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/bulk_switch_upgrader.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`BulkSwitchFirmwareUpgrader._interactive_site_selection`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/bulk_switch_upgrader.py) | Call |
| GET | `/api/v1/sites/{site_id}/devices` | [`sites.devices.listSiteDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/list-site-devices) | [`BulkSwitchFirmwareUpgrader._get_site_switches`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/bulk_switch_upgrader.py) | Call |
| POST | `/api/v1/sites/{site_id}/devices/upgrade` | [`sites.devices.upgradeSiteDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/upgrade-site-devices) | [`BulkSwitchFirmwareUpgrader._call_upgrade_api`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/bulk_switch_upgrader.py) | Call |

## Menu 156

- Title: DESTRUCTIVE: Advanced SSR firmware upgrade with mode selection - upgrade by site list/selection or by Gateway Template assignment
- Handler: `lambda: _build_firmware_manager(MainEntrypoint.context.apisession, ConfigUtils.get_cached_or_prompted_org_id()).execute_ssr_firmware_upgrade_with_mode_select...`
- Shared helpers: [`CacheUtils`](Menu-API-Endpoints#cacheutils), [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`PromptUtils`](Menu-API-Endpoints#promptutils), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver), [`SourceDependencyResolverService`](Menu-API-Endpoints#sourcedependencyresolverservice)
- Endpoints: 8

```mermaid
flowchart LR
    menu["Menu 156:<br/>DESTRUCTIVE:<br/>Advanced SSR<br/>firmware up..."]
    menu --> c1["FirmwareManager"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}"]
    c1 --> e2["GET<br/>/api/v1/orgs<br/>/{org_id}/inventory"]
    c1 --> e3["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
    c1 --> e4["POST<br/>/api/v1/orgs<br/>/{org_id}/ssr<br/>/upgrade"]
    c1 --> e5["GET<br/>/api/v1/orgs<br/>/{org_id}/ssr<br/>/versions"]
    c1 --> e6["GET<br/>/api/v1/sites<br/>/{site_id}/devices"]
    menu --> c2["GatewayExportUtils"]
    c2 --> e7["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates"]
    menu --> c3["RunningFirmware<br/>VersionResolver"]
    c3 --> e8["GET<br/>/api/v1/sites<br/>/{site_id}/stats<br/>/devices"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}` | [`orgs.orgs.getOrg`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/get-org) | [`FirmwareManager._validate_org_for_ssr_upgrade`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/firmware_manager.py) | Call |
| GET | `/api/v1/orgs/{org_id}/gatewaytemplates` | [`orgs.gatewaytemplates.listOrgGatewayTemplates`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/list-org-gateway-templates) | [`GatewayExportUtils.templates`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/gateway_export_utils.py) | Call |
| GET | `/api/v1/orgs/{org_id}/inventory` | [`orgs.inventory.getOrgInventory`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/inventory/get-org-inventory) | [`FirmwareManager._fetch_org_gateway_inventory`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/firmware_manager.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`FirmwareManager._select_ssr_sites_for_upgrade`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/firmware_manager.py) | Call |
| POST | `/api/v1/orgs/{org_id}/ssr/upgrade` | [`orgs.ssr.upgradeOrgSsrs`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/upgrade-org-ssrs) | [`FirmwareManager._call_ssr_upgrade_api`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/firmware_manager.py) | Call |
| GET | `/api/v1/orgs/{org_id}/ssr/versions` | [`orgs.ssr.listOrgAvailableSsrVersions`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/list-org-available-ssr-versions) | [`FirmwareManager._fetch_ssr_version_rows`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/firmware_manager.py) | Call |
| GET | `/api/v1/sites/{site_id}/devices` | [`sites.devices.listSiteDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/list-site-devices) | [`FirmwareManager._fetch_site_gateway_devices`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/firmware_manager.py) | Call |
| GET | `/api/v1/sites/{site_id}/stats/devices` | [`sites.stats.listSiteDevicesStats`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/stats/devices/list-site-devices-stats) | [`RunningFirmwareVersionResolver._resolve_stats_fn`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/running_version.py) | Reference |

## Menu 157

- Title: DESTRUCTIVE: Org-Level AP Firmware Upgrade - Efficient multi-site upgrade using org-level API (1 call per version vs 1 per site), MSP multi-org support, supports --dry-run
- Handler: `lambda: _build_org_ap_upgrader().run()`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver)
- Endpoints: 7

```mermaid
flowchart LR
    menu["Menu 157:<br/>DESTRUCTIVE:<br/>Org-Level AP<br/>Firmware Up..."]
    menu --> c1["OrgLevelAPFirmware<br/>Upgrader"]
    c1 --> e1["GET<br/>/api/v1/msps<br/>/{msp_id}/orgs"]
    c1 --> e2["POST<br/>/api/v1/orgs<br/>/{org_id}/devices<br/>/upgrade"]
    c1 --> e3["GET<br/>/api/v1/orgs<br/>/{org_id}/devices<br/>/versions"]
    c1 --> e4["GET<br/>/api/v1/orgs<br/>/{org_id}/inventory"]
    c1 --> e5["GET<br/>/api/v1/orgs<br/>/{org_id}/stats<br/>/devices"]
    c1 --> e6["GET<br/>/api/v1/sites<br/>/{site_id}/devices"]
    menu --> c2["APICoreFetchUtils"]
    c2 --> e7["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/msps/{msp_id}/orgs` | [`msps.orgs.listMspOrgs`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/msps/orgs/list-msp-orgs) | [`OrgLevelAPFirmwareUpgrader._call_list_msp_orgs`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/org_ap_upgrader.py) | Call |
| POST | `/api/v1/orgs/{org_id}/devices/upgrade` | [`orgs.devices.upgradeOrgDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/upgrade-org-devices) | [`OrgLevelAPFirmwareUpgrader._execute_single_version_upgrade`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/org_ap_upgrader.py) | Call |
| GET | `/api/v1/orgs/{org_id}/devices/versions` | [`orgs.devices.listOrgAvailableDeviceVersions`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/list-org-available-device-versions) | [`OrgLevelAPFirmwareUpgrader._load_available_versions`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/org_ap_upgrader.py) | Call |
| GET | `/api/v1/orgs/{org_id}/inventory` | [`orgs.inventory.getOrgInventory`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/inventory/get-org-inventory) | [`OrgLevelAPFirmwareUpgrader._call_get_org_inventory`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/org_ap_upgrader.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`APICoreFetchUtils.all_sites_with_limit`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/access/api/api_core_fetch_utils.py) | Call |
| GET | `/api/v1/orgs/{org_id}/stats/devices` | [`orgs.stats.listOrgDevicesStats`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/stats/devices/list-org-devices-stats) | [`OrgLevelAPFirmwareUpgrader._fetch_ap_stats_data`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/org_ap_upgrader.py) | Call |
| GET | `/api/v1/sites/{site_id}/devices` | [`sites.devices.listSiteDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/list-site-devices) | [`OrgLevelAPFirmwareUpgrader._call_list_site_devices`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/org_ap_upgrader.py) | Call |

## Menu 158

- Title: DESTRUCTIVE: Reboot all devices associated with templates listed in GatewayTemplateRebootList.CSV and log results
- Handler: `DeviceRebootManager.by_gateway_template_list`
- Shared helpers: [`CacheUtils`](Menu-API-Endpoints#cacheutils), [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver)
- Endpoints: 8

```mermaid
flowchart LR
    menu["Menu 158:<br/>DESTRUCTIVE: Reboot<br/>all devices assoc..."]
    menu --> c1["GatewayExportUtils"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates"]
    c1 --> e2["GET<br/>/api/v1/sites<br/>/{site_id}/devices"]
    c1 --> e3["GET<br/>/api/v1/sites<br/>/{site_id}/stats<br/>/ports/search"]
    menu --> c2["APIFetchUtils"]
    c2 --> e4["GET<br/>/api/v1/orgs<br/>/{org_id}/inventory"]
    c2 --> e5["GET<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/{device_id}"]
    menu --> c3["DeviceRebootManager"]
    c3 --> e6["POST<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/{device_id}/restart"]
    menu --> c4["OrgInventoryExporter"]
    c4 --> e7["GET<br/>/api/v1/orgs<br/>/{org_id}/devices"]
    menu --> c5["OrgSiteExporter"]
    c5 --> e8["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/devices` | [`orgs.devices.listOrgDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/devices/list-org-devices) | [`OrgInventoryExporter.devices`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/exporting/export/org_inventory_exporter.py) | Reference |
| GET | `/api/v1/orgs/{org_id}/gatewaytemplates` | [`orgs.gatewaytemplates.listOrgGatewayTemplates`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/list-org-gateway-templates) | [`GatewayExportUtils.templates`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/gateway_export_utils.py) | Call |
| GET | `/api/v1/orgs/{org_id}/inventory` | [`orgs.inventory.getOrgInventory`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/inventory/get-org-inventory) | [`APIFetchUtils._gw_load_inventory`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/access/api/api_fetch_utils.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`OrgSiteExporter.sites`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/exporting/export/org_site_exporter.py) | Reference |
| GET | `/api/v1/sites/{site_id}/devices` | [`sites.devices.listSiteDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/list-site-devices) | [`GatewayExportUtils.device_configs`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/gateway_export_utils.py) | Name |
| GET | `/api/v1/sites/{site_id}/devices/{device_id}` | [`sites.devices.getSiteDevice`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/get-site-device) | [`APIFetchUtils._gw_fetch_one_config`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/access/api/api_fetch_utils.py) | Call |
| POST | `/api/v1/sites/{site_id}/devices/{device_id}/restart` | [`sites.devices.restartSiteDevice`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/common/restart-site-device) | [`DeviceRebootManager._reboot_one_device`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/device_reboot_manager.py) | Call |
| GET | `/api/v1/sites/{site_id}/stats/ports/search` | [`sites.stats.searchSiteSwOrGwPorts`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/stats/ports/search-site-sw-or-gw-ports) | [`GatewayExportUtils._save_filtered_port_configs`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/gateway_export_utils.py) | Name |

## Menu 159

- Title: Bounce Switch/Gateway Port (y/N confirmation)
- Handler: `lambda: _get_duc_instance().bounce_port()`
- Shared helpers: [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`PromptUtils`](Menu-API-Endpoints#promptutils)
- Endpoints: 3

```mermaid
flowchart LR
    menu["Menu 159: Bounce<br/>Switch/Gateway Port<br/>y/N confir..."]
    menu --> c1["_UtilityCommands<br/>Action"]
    c1 --> e1["POST<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/{device_id}<br/>/bounce_port"]
    menu --> c2["_UtilityCommands<br/>Selection"]
    c2 --> e2["GET<br/>/api/v1/sites<br/>/{site_id}/stats<br/>/devices/{device_id}"]
    menu --> c3["_UtilityCommands<br/>Websocket"]
    c3 --> e3["WS<br/>/sites/{site_id}<br/>/devices/{device_id}<br/>/cmd"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| POST | `/api/v1/sites/{site_id}/devices/{device_id}/bounce_port` | [`sites.devices.bounceDevicePort`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/common/bounce-device-port) | [`_UtilityCommandsAction._invoke_port_bounce`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_action.py) | Reference |
| GET | `/api/v1/sites/{site_id}/stats/devices/{device_id}` | [`sites.stats.getSiteDeviceStats`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/stats/devices/get-site-device-stats) | [`_UtilityCommandsSelection._get_device_info`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_selection.py) | Call |
| WS | `/sites/{site_id}/devices/{device_id}/cmd` | None (WebSocket channel) | [`_UtilityCommandsWebsocket._prepare_ws_channel`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_websocket.py) | Channel |

## Menu 160

- Title: Reprovision Switch/Gateway (y/N confirmation)
- Handler: `lambda: _get_duc_instance().reprovision_device()`
- Shared helpers: [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`PromptUtils`](Menu-API-Endpoints#promptutils)
- Endpoints: 2

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| POST | `/api/v1/sites/{site_id}/devices/{device_id}/reprovision` | [`sites.devices.reprovisionSiteOctermDevice`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/common/reprovision-site-octerm-device) | [`_UtilityCommandsAction._invoke_reprovision`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_action.py) | Call |
| GET | `/api/v1/sites/{site_id}/stats/devices/{device_id}` | [`sites.stats.getSiteDeviceStats`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/stats/devices/get-site-device-stats) | [`_UtilityCommandsSelection._get_device_info`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_selection.py) | Call |

## Menu 161

- Title: DESTRUCTIVE: Convert a virtual chassis switch to virtual MAC (interactive, supports --dry-run)
- Handler: `lambda dry_run=False: _configure_virtual_chassis_manager().launch_convert_single(dry_run=dry_run)`
- Shared helpers: [`CacheUtils`](Menu-API-Endpoints#cacheutils), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`PromptUtils`](Menu-API-Endpoints#promptutils), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver)
- Endpoints: 4

```mermaid
flowchart LR
    menu["Menu 161:<br/>DESTRUCTIVE: Convert<br/>a virtual chassi..."]
    menu --> c1["VirtualChassisManager"]
    c1 --> e1["GET<br/>/api/v1/sites<br/>/{site_id}"]
    c1 --> e2["POST<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/{device_id}/vc<br/>/convert_to_virtualmac"]
    menu --> c2["OrgInventoryExporter"]
    c2 --> e3["GET<br/>/api/v1/orgs<br/>/{org_id}/inventory"]
    menu --> c3["OrgSiteExporter"]
    c3 --> e4["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/inventory` | [`orgs.inventory.getOrgInventory`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/inventory/get-org-inventory) | [`OrgInventoryExporter.inventory`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/exporting/export/org_inventory_exporter.py) | Reference |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`OrgSiteExporter.sites`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/exporting/export/org_site_exporter.py) | Reference |
| GET | `/api/v1/sites/{site_id}` | [`sites.sites.getSiteInfo`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/get-site-info) | [`VirtualChassisManager._get_site_name`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/virtual_chassis.py) | Call |
| POST | `/api/v1/sites/{site_id}/devices/{device_id}/vc/convert_to_virtualmac` | [`sites.devices.convertSiteVirtualChassisToVirtualMac`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/wired/virtual-chassis/convert-site-virtual-chassis-to-virtual-mac) | [`VirtualChassisManager._execute_conversion`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/virtual_chassis.py) | Call |

## Menu 162

- Title: DESTRUCTIVE: Convert all virtual chassis switches in sites listed in VCConvert.CSV (bulk operation)
- Handler: `lambda: _configure_virtual_chassis_manager().launch_convert_by_site_list()`
- Shared helpers: [`CacheUtils`](Menu-API-Endpoints#cacheutils), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver)
- Endpoints: 3

```mermaid
flowchart LR
    menu["Menu 162:<br/>DESTRUCTIVE: Convert<br/>all virtual chas..."]
    menu --> c1["OrgInventoryExporter"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}/inventory"]
    menu --> c2["OrgSiteExporter"]
    c2 --> e2["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
    menu --> c3["VirtualChassisManager"]
    c3 --> e3["POST<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/{device_id}/vc<br/>/convert_to_virtualmac"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/inventory` | [`orgs.inventory.getOrgInventory`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/inventory/get-org-inventory) | [`OrgInventoryExporter.inventory`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/exporting/export/org_inventory_exporter.py) | Reference |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`OrgSiteExporter.sites`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/exporting/export/org_site_exporter.py) | Reference |
| POST | `/api/v1/sites/{site_id}/devices/{device_id}/vc/convert_to_virtualmac` | [`sites.devices.convertSiteVirtualChassisToVirtualMac`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/wired/virtual-chassis/convert-site-virtual-chassis-to-virtual-mac) | [`VirtualChassisManager._call_convert_api`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/virtual_chassis.py) | Call |

## Menu 163

- Title: DESTRUCTIVE: Update Gateway Templates to Use WAN2 Variable - Replace hardcoded 'ge-0/0/1' references with {{wan2_interface}} variable (Requires uppercase 'MIGRATE' confirmation, supports --dry-run)
- Handler: `_dispatch_gateway_wan2_variable_migration`
- Shared helpers: [`CacheUtils`](Menu-API-Endpoints#cacheutils), [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver)
- Endpoints: 7

```mermaid
flowchart LR
    menu["Menu 163:<br/>DESTRUCTIVE: Update<br/>Gateway Templates..."]
    menu --> c1["_Wan2VariableDevice"]
    c1 --> e1["GET<br/>/api/v1/sites<br/>/{site_id}/devices"]
    c1 --> e2["GET<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/{device_id}"]
    c1 --> e3["PUT<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/{device_id}"]
    menu --> c2["_Wan2Variable<br/>Template"]
    c2 --> e4["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates<br/>/{gatewaytemplate_id}"]
    c2 --> e5["PUT<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates<br/>/{gatewaytemplate_id}"]
    menu --> c3["GatewayExportUtils"]
    c3 --> e6["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates"]
    menu --> c4["OrgSiteExporter"]
    c4 --> e7["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/gatewaytemplates` | [`orgs.gatewaytemplates.listOrgGatewayTemplates`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/list-org-gateway-templates) | [`GatewayExportUtils.templates`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/gateway_export_utils.py) | Call |
| GET | `/api/v1/orgs/{org_id}/gatewaytemplates/{gatewaytemplate_id}` | [`orgs.gatewaytemplates.getOrgGatewayTemplate`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/get-org-gateway-template) | [`_Wan2VariableTemplate._get_template_config_dict`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/_wan2_variable_template.py) | Call |
| PUT | `/api/v1/orgs/{org_id}/gatewaytemplates/{gatewaytemplate_id}` | [`orgs.gatewaytemplates.updateOrgGatewayTemplate`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/update-org-gateway-template) | [`_Wan2VariableTemplate._commit_template_or_dry_run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/_wan2_variable_template.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`OrgSiteExporter.sites`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/exporting/export/org_site_exporter.py) | Reference |
| GET | `/api/v1/sites/{site_id}/devices` | [`sites.devices.listSiteDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/list-site-devices) | [`_Wan2VariableDevice._scan_one_site`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/_wan2_variable_device.py) | Call |
| GET | `/api/v1/sites/{site_id}/devices/{device_id}` | [`sites.devices.getSiteDevice`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/get-site-device) | [`_Wan2VariableDevice._check_device_override`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/_wan2_variable_device.py) | Call |
| PUT | `/api/v1/sites/{site_id}/devices/{device_id}` | [`sites.devices.updateSiteDevice`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/update-site-device) | [`_Wan2VariableDevice._commit_device_or_dry_run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/_wan2_variable_device.py) | Call |

## Menu 164

- Title: DESTRUCTIVE: Apply Gateway Template Configuration - Replicate extracted configs to other templates (Requires uppercase 'APPLY' confirmation)
- Handler: `lambda: GlobalImportManager.GatewayTemplateConfigManagerFactory().build().apply()`
- Shared helpers: [`CacheUtils`](Menu-API-Endpoints#cacheutils), [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver)
- Endpoints: 4

```mermaid
flowchart LR
    menu["Menu 164:<br/>DESTRUCTIVE: Apply<br/>Gateway Template<br/>C..."]
    menu --> c1["GatewayTemplateConfigManager"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates"]
    c1 --> e2["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates<br/>/{gatewaytemplate_id}"]
    c1 --> e3["PUT<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates<br/>/{gatewaytemplate_id}"]
    menu --> c2["OrgSiteExporter"]
    c2 --> e4["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/gatewaytemplates` | [`orgs.gatewaytemplates.listOrgGatewayTemplates`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/list-org-gateway-templates) | [`GatewayTemplateConfigManager._fetch_templates`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/template_config.py) | Call |
| GET | `/api/v1/orgs/{org_id}/gatewaytemplates/{gatewaytemplate_id}` | [`orgs.gatewaytemplates.getOrgGatewayTemplate`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/get-org-gateway-template) | [`GatewayTemplateConfigManager._fetch_single_config`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/template_config.py) | Call |
| PUT | `/api/v1/orgs/{org_id}/gatewaytemplates/{gatewaytemplate_id}` | [`orgs.gatewaytemplates.updateOrgGatewayTemplate`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/update-org-gateway-template) | [`GatewayTemplateConfigManager._push_template_update`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/template_config.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`OrgSiteExporter.sites`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/exporting/export/org_site_exporter.py) | Reference |

## Menu 165

- Title: DESTRUCTIVE: Clone Gateway Template by State and Country - Create state/country-specific templates and assign sites (Requires uppercase 'CLONE' confirmation)
- Handler: `lambda: GlobalImportManager.GatewayTemplateConfigManagerFactory().build().clone_by_location()`
- Shared helpers: [`CacheUtils`](Menu-API-Endpoints#cacheutils), [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver)
- Endpoints: 5

```mermaid
flowchart LR
    menu["Menu 165:<br/>DESTRUCTIVE: Clone<br/>Gateway Template<br/>b..."]
    menu --> c1["GatewayTemplateConfigManager"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates"]
    c1 --> e2["POST<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates"]
    c1 --> e3["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates<br/>/{gatewaytemplate_id}"]
    c1 --> e4["PUT<br/>/api/v1/sites<br/>/{site_id}"]
    menu --> c2["OrgSiteExporter"]
    c2 --> e5["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/gatewaytemplates` | [`orgs.gatewaytemplates.listOrgGatewayTemplates`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/list-org-gateway-templates) | [`GatewayTemplateConfigManager._get_existing_template_names`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/template_config.py) | Call |
| POST | `/api/v1/orgs/{org_id}/gatewaytemplates` | [`orgs.gatewaytemplates.createOrgGatewayTemplate`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/create-org-gateway-template) | [`GatewayTemplateConfigManager._create_single_template`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/template_config.py) | Call |
| GET | `/api/v1/orgs/{org_id}/gatewaytemplates/{gatewaytemplate_id}` | [`orgs.gatewaytemplates.getOrgGatewayTemplate`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/get-org-gateway-template) | [`GatewayTemplateConfigManager._call_get_template`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/template_config.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`OrgSiteExporter.sites`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/exporting/export/org_site_exporter.py) | Reference |
| PUT | `/api/v1/sites/{site_id}` | [`sites.sites.updateSiteInfo`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/update-site-info) | [`GatewayTemplateConfigManager._update_site_template`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/template_config.py) | Call |

## Menu 166

- Title: DESTRUCTIVE: Configure WAN Probe Override on Gateway Templates - Set ICMP probe IPs and profile for all WAN interfaces (Requires uppercase 'APPLY' confirmation, supports --dry-run)
- Handler: `lambda dry_run=False: WANProbeConfigManager.configure(dry_run=dry_run)`
- Shared helpers: [`CacheUtils`](Menu-API-Endpoints#cacheutils), [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`RateLimitingUtils`](Menu-API-Endpoints#ratelimitingutils), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver)
- Endpoints: 4

```mermaid
flowchart LR
    menu["Menu 166:<br/>DESTRUCTIVE:<br/>Configure WAN Probe<br/>Over..."]
    menu --> c1["WANProbeConfigManager"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates<br/>/{gatewaytemplate_id}"]
    c1 --> e2["PUT<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates<br/>/{gatewaytemplate_id}"]
    menu --> c2["GatewayExportUtils"]
    c2 --> e3["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates"]
    menu --> c3["OrgSiteExporter"]
    c3 --> e4["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/gatewaytemplates` | [`orgs.gatewaytemplates.listOrgGatewayTemplates`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/list-org-gateway-templates) | [`GatewayExportUtils.templates`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/gateway_export_utils.py) | Call |
| GET | `/api/v1/orgs/{org_id}/gatewaytemplates/{gatewaytemplate_id}` | [`orgs.gatewaytemplates.getOrgGatewayTemplate`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/get-org-gateway-template) | [`WANProbeConfigManager._fetch_template_config`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/foundation/support/refactors/wanprobe_config_manager.py) | Call |
| PUT | `/api/v1/orgs/{org_id}/gatewaytemplates/{gatewaytemplate_id}` | [`orgs.gatewaytemplates.updateOrgGatewayTemplate`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/update-org-gateway-template) | [`WANProbeConfigManager._persist_template_update`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/foundation/support/refactors/wanprobe_config_manager.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`OrgSiteExporter.sites`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/exporting/export/org_site_exporter.py) | Reference |

## Menu 167

- Title: DESTRUCTIVE: Configure WAN Probe on Device Port Overrides - Set ICMP probe on device-level WAN overrides only (Requires uppercase 'APPLY' confirmation, supports --dry-run)
- Handler: `lambda dry_run=False: WANProbeDeviceOverrideManager.configure(dry_run=dry_run)`
- Shared helpers: [`CacheUtils`](Menu-API-Endpoints#cacheutils), [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver)
- Endpoints: 5

```mermaid
flowchart LR
    menu["Menu 167:<br/>DESTRUCTIVE:<br/>Configure WAN Probe<br/>on D..."]
    menu --> c1["WANProbeDeviceOverrideManager"]
    c1 --> e1["GET<br/>/api/v1/sites<br/>/{site_id}/devices"]
    c1 --> e2["GET<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/{device_id}"]
    c1 --> e3["PUT<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/{device_id}"]
    menu --> c2["GatewayExportUtils"]
    c2 --> e4["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates"]
    menu --> c3["OrgSiteExporter"]
    c3 --> e5["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/gatewaytemplates` | [`orgs.gatewaytemplates.listOrgGatewayTemplates`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/list-org-gateway-templates) | [`GatewayExportUtils.templates`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/gateway_export_utils.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`OrgSiteExporter.sites`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/exporting/export/org_site_exporter.py) | Reference |
| GET | `/api/v1/sites/{site_id}/devices` | [`sites.devices.listSiteDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/list-site-devices) | [`WANProbeDeviceOverrideManager._scan_single_site`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/wan_probe_device_override_manager.py) | Call |
| GET | `/api/v1/sites/{site_id}/devices/{device_id}` | [`sites.devices.getSiteDevice`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/get-site-device) | [`WANProbeDeviceOverrideManager._fetch_device_config`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/wan_probe_device_override_manager.py) | Call |
| PUT | `/api/v1/sites/{site_id}/devices/{device_id}` | [`sites.devices.updateSiteDevice`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/update-site-device) | [`WANProbeDeviceOverrideManager._commit_device_update`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/wan_probe_device_override_manager.py) | Call |

## Menu 168

- Title: Site Auto-Upgrade Configuration - Configure AP auto-upgrade settings for sites with MSP multi-org support (supports --dry-run)
- Handler: `lambda: SiteAutoUpgradeConfigurator.execute(apisession=MainEntrypoint.context.apisession, msp_privileges=MainEntrypoint.context.msp_privileges if MainEntrypo...`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver)
- Endpoints: 5

```mermaid
flowchart LR
    menu["Menu 168: Site<br/>Auto-Upgrade<br/>Configuration -<br/>Con..."]
    menu --> c1["SiteAutoUpgradeConfigurator"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}/devices<br/>/versions"]
    c1 --> e2["GET<br/>/api/v1/sites<br/>/{site_id}/setting"]
    menu --> c2["APICoreFetchUtils"]
    c2 --> e3["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
    menu --> c3["OrgLevelAPFirmware<br/>Upgrader"]
    c3 --> e4["GET<br/>/api/v1/msps<br/>/{msp_id}/orgs"]
    menu --> c4["_perform_site<br/>_settings_update"]
    c4 --> e5["PUT<br/>/api/v1/sites<br/>/{site_id}/setting"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/msps/{msp_id}/orgs` | [`msps.orgs.listMspOrgs`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/msps/orgs/list-msp-orgs) | [`OrgLevelAPFirmwareUpgrader._call_list_msp_orgs`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/org_ap_upgrader.py) | Call |
| GET | `/api/v1/orgs/{org_id}/devices/versions` | [`orgs.devices.listOrgAvailableDeviceVersions`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/list-org-available-device-versions) | [`SiteAutoUpgradeConfigurator._fetch_available_versions_payload`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/site_auto_upgrade.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`APICoreFetchUtils.all_sites_with_limit`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/access/api/api_core_fetch_utils.py) | Call |
| GET | `/api/v1/sites/{site_id}/setting` | [`sites.setting.getSiteSetting`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/setting/get-site-setting) | [`SiteAutoUpgradeConfigurator._read_site_settings_payload`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/site_auto_upgrade.py) | Call |
| PUT | `/api/v1/sites/{site_id}/setting` | [`sites.setting.updateSiteSettings`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/setting/update-site-settings) | [`_perform_site_settings_update`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/site_auto_upgrade.py) | Call |

## Menu 169

- Title: DESTRUCTIVE: Site Analytics Configuration - Apply standard RTSA/Rogue/Engagement/Occupancy settings to deviating sites
- Handler: `lambda: ExtractedSiteAnalyticsConfigurator.execute(SiteAnalyticsConfiguratorDeps(apisession=MainEntrypoint.context.apisession, mistapi=mistapi, get_org_id_fn...`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver)
- Endpoints: 3

```mermaid
flowchart LR
    menu["Menu 169:<br/>DESTRUCTIVE: Site<br/>Analytics<br/>Configura..."]
    menu --> c1["SiteAnalyticsConfigurator"]
    c1 --> e1["GET<br/>/api/v1/sites<br/>/{site_id}/setting"]
    c1 --> e2["PUT<br/>/api/v1/sites<br/>/{site_id}/setting"]
    menu --> c2["APICoreFetchUtils"]
    c2 --> e3["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`APICoreFetchUtils.all_sites_with_limit`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/access/api/api_core_fetch_utils.py) | Call |
| GET | `/api/v1/sites/{site_id}/setting` | [`sites.setting.getSiteSetting`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/setting/get-site-setting) | [`SiteAnalyticsConfigurator._fetch_current_settings`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/intelligence/analytics/site/site_analytics_configurator.py) | Call |
| PUT | `/api/v1/sites/{site_id}/setting` | [`sites.setting.updateSiteSettings`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/setting/update-site-settings) | [`SiteAnalyticsConfigurator._push_updated_settings`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/intelligence/analytics/site/site_analytics_configurator.py) | Call |

## Menu 170

- Title: Bulk RADIUS WLAN Configuration - Configure auth_servers_timeout, auth_servers_retries, fast_dot1x_timers for org-level RADIUS WLANs
- Handler: `lambda dry_run=False: BulkRadiusWLANConfigManager().manage(dry_run=dry_run)`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`RateLimitingUtils`](Menu-API-Endpoints#ratelimitingutils), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver)
- Endpoints: 3

```mermaid
flowchart LR
    menu["Menu 170: Bulk<br/>RADIUS WLAN<br/>Configuration -<br/>Conf..."]
    menu --> c1["BulkRadiusWLANConfigManager"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}/wlans"]
    c1 --> e2["PUT<br/>/api/v1/orgs<br/>/{org_id}/wlans<br/>/{wlan_id}"]
    c1 --> e3["GET<br/>/api/v1/sites<br/>/{site_id}/wlans"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/wlans` | [`orgs.wlans.listOrgWlans`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/wlans/list-org-wlans) | [`BulkRadiusWLANConfigManager._scan_org_wlans`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/site/bulk_radius_wlan_config_manager.py) | Call |
| PUT | `/api/v1/orgs/{org_id}/wlans/{wlan_id}` | [`orgs.wlans.updateOrgWlan`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/wlans/update-org-wlan) | [`BulkRadiusWLANConfigManager._call_wlan_update_api`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/site/bulk_radius_wlan_config_manager.py) | Call |
| GET | `/api/v1/sites/{site_id}/wlans` | [`sites.wlans.listSiteWlans`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/wlans/list-site-wlans) | [`BulkRadiusWLANConfigManager._export_scan_snapshot`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/site/bulk_radius_wlan_config_manager.py) | Name |

## Menu 171

- Title: DESTRUCTIVE: Create 137 test sites from NorthAmericanTestSites.csv - Real landmarks across 13 North American countries (Requires uppercase 'CREATE' confirmation)
- Handler: `lambda: _configure_site_config_manager().create_test_sites_from_csv()`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`RateLimitingUtils`](Menu-API-Endpoints#ratelimitingutils)
- Endpoints: 1

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| POST | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.createOrgSite`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/create-org-site) | [`SiteConfigManager._create_single_site`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/site/site_config_manager.py) | Call |

## Menu 172

- Title: DESTRUCTIVE: Create country-specific RF templates and assign sites to matching templates (Requires uppercase 'CREATE' confirmation)
- Handler: `lambda: _configure_site_config_manager().create_country_rf_templates_and_assign()`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`RateLimitingUtils`](Menu-API-Endpoints#ratelimitingutils)
- Endpoints: 6

```mermaid
flowchart LR
    menu["Menu 172:<br/>DESTRUCTIVE: Create<br/>country-specific..."]
    menu --> c1["SiteConfigManager"]
    c1 --> e1["POST<br/>/api/v1/orgs<br/>/{org_id}<br/>/deviceprofiles<br/>/{deviceprofile_id}<br/>/assign"]
    c1 --> e2["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/rftemplates"]
    c1 --> e3["POST<br/>/api/v1/orgs<br/>/{org_id}<br/>/rftemplates"]
    c1 --> e4["PUT<br/>/api/v1/orgs<br/>/{org_id}<br/>/rftemplates<br/>/{rftemplate_id}"]
    c1 --> e5["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
    c1 --> e6["PUT<br/>/api/v1/sites<br/>/{site_id}"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| POST | `/api/v1/orgs/{org_id}/deviceprofiles/{deviceprofile_id}/assign` | [`orgs.deviceprofiles.assignOrgDeviceProfile`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/device-profiles/assign-org-device-profile) | [`SiteConfigManager._report_rf_template_results`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/site/site_config_manager.py) | Name |
| GET | `/api/v1/orgs/{org_id}/rftemplates` | [`orgs.rftemplates.listOrgRfTemplates`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/rf-templates/list-org-rf-templates) | [`SiteConfigManager._fetch_existing_rf_templates`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/site/site_config_manager.py) | Call |
| POST | `/api/v1/orgs/{org_id}/rftemplates` | [`orgs.rftemplates.createOrgRfTemplate`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/rf-templates/create-org-rf-template) | [`SiteConfigManager._create_one_rf_template`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/site/site_config_manager.py) | Call |
| PUT | `/api/v1/orgs/{org_id}/rftemplates/{rftemplate_id}` | [`orgs.rftemplates.updateOrgRfTemplate`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/rf-templates/update-org-rf-template) | [`SiteConfigManager._update_one_rf_template`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/site/site_config_manager.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`SiteConfigManager._fetch_org_sites_for_rf`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/site/site_config_manager.py) | Call |
| PUT | `/api/v1/sites/{site_id}` | [`sites.sites.updateSiteInfo`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/update-site-info) | [`SiteConfigManager._assign_one_site_to_template`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/site/site_config_manager.py) | Call |

## Menu 173

- Title: DESTRUCTIVE: Scan org for AP models and create Device Profile per model with inherit/auto settings (Requires uppercase 'CREATE' confirmation)
- Handler: `lambda: _configure_site_config_manager().create_ap_model_device_profiles()`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`RateLimitingUtils`](Menu-API-Endpoints#ratelimitingutils)
- Endpoints: 3

```mermaid
flowchart LR
    menu["Menu 173:<br/>DESTRUCTIVE: Scan<br/>org for AP models<br/>a..."]
    menu --> c1["SiteConfigManager"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/deviceprofiles"]
    c1 --> e2["POST<br/>/api/v1/orgs<br/>/{org_id}<br/>/deviceprofiles"]
    c1 --> e3["GET<br/>/api/v1/orgs<br/>/{org_id}/inventory"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/deviceprofiles` | [`orgs.deviceprofiles.listOrgDeviceProfiles`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/device-profiles/list-org-device-profiles) | [`SiteConfigManager._get_existing_device_profiles`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/site/site_config_manager.py) | Call |
| POST | `/api/v1/orgs/{org_id}/deviceprofiles` | [`orgs.deviceprofiles.createOrgDeviceProfile`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/device-profiles/create-org-device-profile) | [`SiteConfigManager._create_one_device_profile`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/site/site_config_manager.py) | Call |
| GET | `/api/v1/orgs/{org_id}/inventory` | [`orgs.inventory.getOrgInventory`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/inventory/get-org-inventory) | [`SiteConfigManager._fetch_org_ap_inventory`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/site/site_config_manager.py) | Call |

## Menu 174

- Title: DESTRUCTIVE: Assign APs to Device Profiles matching their model type (AP-{model}) - Skips APs without matching profiles (Requires uppercase 'ASSIGN' confirmation)
- Handler: `lambda: _configure_site_config_manager().assign_aps_to_matching_device_profiles()`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`RateLimitingUtils`](Menu-API-Endpoints#ratelimitingutils)
- Endpoints: 3

```mermaid
flowchart LR
    menu["Menu 174:<br/>DESTRUCTIVE: Assign<br/>APs to Device Pro..."]
    menu --> c1["SiteConfigManager"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/deviceprofiles"]
    c1 --> e2["POST<br/>/api/v1/orgs<br/>/{org_id}<br/>/deviceprofiles<br/>/{deviceprofile_id}<br/>/assign"]
    c1 --> e3["GET<br/>/api/v1/orgs<br/>/{org_id}/inventory"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/deviceprofiles` | [`orgs.deviceprofiles.listOrgDeviceProfiles`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/device-profiles/list-org-device-profiles) | [`SiteConfigManager._fetch_profile_map`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/site/site_config_manager.py) | Call |
| POST | `/api/v1/orgs/{org_id}/deviceprofiles/{deviceprofile_id}/assign` | [`orgs.deviceprofiles.assignOrgDeviceProfile`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/device-profiles/assign-org-device-profile) | [`SiteConfigManager._assign_one_ap_to_profile`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/site/site_config_manager.py) | Call |
| GET | `/api/v1/orgs/{org_id}/inventory` | [`orgs.inventory.getOrgInventory`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/inventory/get-org-inventory) | [`SiteConfigManager._fetch_ap_inventory`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/site/site_config_manager.py) | Call |

## Menu 175

- Title: Enhanced SSH Command Runner - Execute commands on remote network devices via SSH
- Handler: `lambda: SSHRunnerManager.interactive(_build_ssh_runner_deps())`
- Shared helpers: [`CacheUtils`](Menu-API-Endpoints#cacheutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint)
- Endpoints: 0

Menu 175 connects over SSH to the devices that the operator names. It sends no Mist API request.

## Menu 176

- Title: SSH Runner - Target gateways by template name (online gateways with management IPs only)
- Handler: `lambda: SSHRunnerManager.by_gateway_template(_build_ssh_runner_deps())`
- Shared helpers: [`CacheUtils`](Menu-API-Endpoints#cacheutils), [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver)
- Endpoints: 6

```mermaid
flowchart LR
    menu["Menu 176: SSH Runner<br/>- Target gateways by<br/>templ..."]
    menu --> c1["GatewayExportUtils"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates"]
    c1 --> e2["GET<br/>/api/v1/sites<br/>/{site_id}/devices"]
    c1 --> e3["GET<br/>/api/v1/sites<br/>/{site_id}/stats<br/>/ports/search"]
    menu --> c2["APICoreFetchUtils"]
    c2 --> e4["GET<br/>/api/v1/orgs<br/>/{org_id}/inventory"]
    c2 --> e5["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
    menu --> c3["APIFetchUtils"]
    c3 --> e6["GET<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/{device_id}"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/gatewaytemplates` | [`orgs.gatewaytemplates.listOrgGatewayTemplates`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/list-org-gateway-templates) | [`GatewayExportUtils.templates`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/gateway_export_utils.py) | Call |
| GET | `/api/v1/orgs/{org_id}/inventory` | [`orgs.inventory.getOrgInventory`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/inventory/get-org-inventory) | [`APICoreFetchUtils.all_inventory_with_limit`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/access/api/api_core_fetch_utils.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`APICoreFetchUtils.all_sites_with_limit`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/access/api/api_core_fetch_utils.py) | Call |
| GET | `/api/v1/sites/{site_id}/devices` | [`sites.devices.listSiteDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/list-site-devices) | [`GatewayExportUtils._finalise_management_ip_output`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/gateway_export_utils.py) | Name |
| GET | `/api/v1/sites/{site_id}/devices/{device_id}` | [`sites.devices.getSiteDevice`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/get-site-device) | [`APIFetchUtils._gw_fetch_one_config`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/access/api/api_fetch_utils.py) | Call |
| GET | `/api/v1/sites/{site_id}/stats/ports/search` | [`sites.stats.searchSiteSwOrGwPorts`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/stats/ports/search-site-sw-or-gw-ports) | [`GatewayExportUtils._save_filtered_port_configs`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/gateway_export_utils.py) | Name |

## Menu 177

- Title: DESTRUCTIVE: Clear ARP Cache (type CLEAR)
- Handler: `lambda: _get_duc_instance().clear_arp_cache()`
- Shared helpers: [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`PromptUtils`](Menu-API-Endpoints#promptutils)
- Endpoints: 2

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| POST | `/api/v1/sites/{site_id}/devices/{device_id}/clear_arp` | [`sites.devices.clearSiteSsrArpCache`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/wan/clear-site-ssr-arp-cache) | [`_UtilityCommandsClear._invoke_arp_clear`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_clear.py) | Call |
| GET | `/api/v1/sites/{site_id}/stats/devices/{device_id}` | [`sites.stats.getSiteDeviceStats`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/stats/devices/get-site-device-stats) | [`_UtilityCommandsSelection._get_device_info`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_selection.py) | Call |

## Menu 178

- Title: DESTRUCTIVE: Clear BGP Routes (type CLEAR)
- Handler: `lambda: _get_duc_instance().clear_bgp_routes()`
- Shared helpers: [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`PromptUtils`](Menu-API-Endpoints#promptutils)
- Endpoints: 2

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| POST | `/api/v1/sites/{site_id}/devices/{device_id}/clear_bgp` | [`sites.devices.clearSiteSsrBgpRoutes`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/wan/clear-site-ssr-bgp-routes) | [`_UtilityCommandsClear._invoke_bgp_clear`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_clear.py) | Call |
| GET | `/api/v1/sites/{site_id}/stats/devices/{device_id}` | [`sites.stats.getSiteDeviceStats`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/stats/devices/get-site-device-stats) | [`_UtilityCommandsSelection._get_device_info`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_selection.py) | Call |

## Menu 179

- Title: DESTRUCTIVE: Clear Session on SSR/SRX (type CLEAR)
- Handler: `lambda: _get_duc_instance().clear_session()`
- Shared helpers: [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`PromptUtils`](Menu-API-Endpoints#promptutils)
- Endpoints: 2

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| POST | `/api/v1/sites/{site_id}/devices/{device_id}/clear_session` | [`sites.devices.clearSiteDeviceSession`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/wan/clear-site-device-session) | [`_UtilityCommandsClear._invoke_session_clear`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_clear.py) | Call |
| GET | `/api/v1/sites/{site_id}/stats/devices/{device_id}` | [`sites.stats.getSiteDeviceStats`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/stats/devices/get-site-device-stats) | [`_UtilityCommandsSelection._get_device_info`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_selection.py) | Call |

## Menu 180

- Title: DESTRUCTIVE: Clear MAC Table (type CLEAR)
- Handler: `lambda: _get_duc_instance().clear_mac_table()`
- Shared helpers: [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`PromptUtils`](Menu-API-Endpoints#promptutils)
- Endpoints: 2

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| POST | `/api/v1/sites/{site_id}/devices/{device_id}/clear_mac_table` | [`sites.devices.clearSiteDeviceMacTable`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/common/clear-site-device-mac-table) | [`_UtilityCommandsClear._invoke_mac_clear`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_clear.py) | Call |
| GET | `/api/v1/sites/{site_id}/stats/devices/{device_id}` | [`sites.stats.getSiteDeviceStats`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/stats/devices/get-site-device-stats) | [`_UtilityCommandsSelection._get_device_info`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_selection.py) | Call |

## Menu 181

- Title: DESTRUCTIVE: Clear BPDU Errors on Switch (type CLEAR)
- Handler: `lambda: _get_duc_instance().clear_bpdu_error()`
- Shared helpers: [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`PromptUtils`](Menu-API-Endpoints#promptutils)
- Endpoints: 2

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| POST | `/api/v1/sites/{site_id}/devices/{device_id}/clear_bpdu_error` | [`sites.devices.clearBpduErrorsFromPortsOnSwitch`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/lan/clear-bpdu-errors-from-ports-on-switch) | [`_UtilityCommandsClear._invoke_bpdu_clear`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_clear.py) | Call |
| GET | `/api/v1/sites/{site_id}/stats/devices/{device_id}` | [`sites.stats.getSiteDeviceStats`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/stats/devices/get-site-device-stats) | [`_UtilityCommandsSelection._get_device_info`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_selection.py) | Call |

## Menu 182

- Title: DESTRUCTIVE: Clear Learned MACs from Switch Port (type CLEAR)
- Handler: `lambda: _get_duc_instance().clear_learned_macs()`
- Shared helpers: [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`PromptUtils`](Menu-API-Endpoints#promptutils)
- Endpoints: 2

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| POST | `/api/v1/sites/{site_id}/devices/{device_id}/clear_macs` | [`sites.devices.clearAllLearnedMacsFromPortOnSwitch`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/lan/clear-all-learned-macs-from-port-on-switch) | [`_UtilityCommandsClear._invoke_learned_mac_clear`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_clear.py) | Call |
| GET | `/api/v1/sites/{site_id}/stats/devices/{device_id}` | [`sites.stats.getSiteDeviceStats`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/stats/devices/get-site-device-stats) | [`_UtilityCommandsSelection._get_device_info`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_selection.py) | Call |

## Menu 183

- Title: DESTRUCTIVE: Clear Policy Hit Count on SSR (type CLEAR)
- Handler: `lambda: _get_duc_instance().clear_policy_hit_count()`
- Shared helpers: [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`PromptUtils`](Menu-API-Endpoints#promptutils)
- Endpoints: 2

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| POST | `/api/v1/sites/{site_id}/devices/{device_id}/clear_policy_hit_count` | [`sites.devices.clearSiteDevicePolicyHitCount`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/common/clear-site-device-policy-hit-count) | [`_UtilityCommandsClear._invoke_policy_clear`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_clear.py) | Call |
| GET | `/api/v1/sites/{site_id}/stats/devices/{device_id}` | [`sites.stats.getSiteDeviceStats`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/stats/devices/get-site-device-stats) | [`_UtilityCommandsSelection._get_device_info`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_selection.py) | Call |

## Menu 184

- Title: Release DHCP Lease on Switch/Gateway (y/N)
- Handler: `lambda: _get_duc_instance().release_dhcp_lease()`
- Shared helpers: [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`PromptUtils`](Menu-API-Endpoints#promptutils)
- Endpoints: 2

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| POST | `/api/v1/sites/{site_id}/devices/{device_id}/release_dhcp_leases` | [`sites.devices.releaseSiteDeviceDhcpLease`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/common/release-site-device-dhcp-lease) | [`_UtilityCommandsClear._invoke_dhcp_release`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_clear.py) | Call |
| GET | `/api/v1/sites/{site_id}/stats/devices/{device_id}` | [`sites.stats.getSiteDeviceStats`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/stats/devices/get-site-device-stats) | [`_UtilityCommandsSelection._get_device_info`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_selection.py) | Call |

## Menu 185

- Title: Release DHCP Lease on SSR/SRX (y/N)
- Handler: `lambda: _get_duc_instance().release_dhcp_ssr()`
- Shared helpers: [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`PromptUtils`](Menu-API-Endpoints#promptutils)
- Endpoints: 2

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| POST | `/api/v1/sites/{site_id}/devices/{device_id}/release_dhcp` | [`sites.devices.releaseSiteSsrDhcpLease`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/wan/release-site-ssr-dhcp-lease) | [`_UtilityCommandsClear._invoke_ssr_dhcp_release`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_clear.py) | Call |
| GET | `/api/v1/sites/{site_id}/stats/devices/{device_id}` | [`sites.stats.getSiteDeviceStats`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/stats/devices/get-site-device-stats) | [`_UtilityCommandsSelection._get_device_info`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/_utility_commands_selection.py) | Call |

## Menu 186

- Title: Clear CSV Cache Files (delete all generated cache CSVs)
- Handler: `CacheUtils.clear_cache`
- Endpoints: 0

Menu 186 deletes the local CSV cache files. It sends no API request.

## Menu 187

- Title: Import Org WAN/Gateway Config (cross-org migration with conflict detection)
- Handler: `lambda: cast(Any, OrgConfigMigrationManager)(MainEntrypoint.context.apisession, ConfigUtils.get_cached_or_prompted_org_id, InputUtils.safe_input).import_conf...`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint)
- Endpoints: 12

```mermaid
flowchart LR
    menu["Menu 187: Import Org<br/>WAN/Gateway Config<br/>cross-o..."]
    menu --> c1["OrgConfigMigrationManager"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/deviceprofiles"]
    c1 --> e2["POST<br/>/api/v1/orgs<br/>/{org_id}<br/>/deviceprofiles"]
    c1 --> e3["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates"]
    c1 --> e4["POST<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates"]
    c1 --> e5["GET<br/>/api/v1/orgs<br/>/{org_id}/networks"]
    c1 --> e6["POST<br/>/api/v1/orgs<br/>/{org_id}/networks"]
    c1 --> e7["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/servicepolicies"]
    c1 --> e8["POST<br/>/api/v1/orgs<br/>/{org_id}<br/>/servicepolicies"]
    c1 --> e9["GET<br/>/api/v1/orgs<br/>/{org_id}/services"]
    c1 --> e10["POST<br/>/api/v1/orgs<br/>/{org_id}/services"]
    c1 --> e11["GET<br/>/api/v1/orgs<br/>/{org_id}/vpns"]
    c1 --> e12["POST<br/>/api/v1/orgs<br/>/{org_id}/vpns"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/deviceprofiles` | [`orgs.deviceprofiles.listOrgDeviceProfiles`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/device-profiles/list-org-device-profiles) | [`OrgConfigMigrationManager.CONFIG_TYPES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_config_migration_manager.py) | Reference |
| POST | `/api/v1/orgs/{org_id}/deviceprofiles` | [`orgs.deviceprofiles.createOrgDeviceProfile`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/device-profiles/create-org-device-profile) | [`OrgConfigMigrationManager.CONFIG_TYPES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_config_migration_manager.py) | Reference |
| GET | `/api/v1/orgs/{org_id}/gatewaytemplates` | [`orgs.gatewaytemplates.listOrgGatewayTemplates`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/list-org-gateway-templates) | [`OrgConfigMigrationManager.CONFIG_TYPES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_config_migration_manager.py) | Reference |
| POST | `/api/v1/orgs/{org_id}/gatewaytemplates` | [`orgs.gatewaytemplates.createOrgGatewayTemplate`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/create-org-gateway-template) | [`OrgConfigMigrationManager.CONFIG_TYPES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_config_migration_manager.py) | Reference |
| GET | `/api/v1/orgs/{org_id}/networks` | [`orgs.networks.listOrgNetworks`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/networks/list-org-networks) | [`OrgConfigMigrationManager.CONFIG_TYPES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_config_migration_manager.py) | Reference |
| POST | `/api/v1/orgs/{org_id}/networks` | [`orgs.networks.createOrgNetwork`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/networks/create-org-network) | [`OrgConfigMigrationManager.CONFIG_TYPES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_config_migration_manager.py) | Reference |
| GET | `/api/v1/orgs/{org_id}/servicepolicies` | [`orgs.servicepolicies.listOrgServicePolicies`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/service-policies/list-org-service-policies) | [`OrgConfigMigrationManager.CONFIG_TYPES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_config_migration_manager.py) | Reference |
| POST | `/api/v1/orgs/{org_id}/servicepolicies` | [`orgs.servicepolicies.createOrgServicePolicy`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/service-policies/create-org-service-policy) | [`OrgConfigMigrationManager.CONFIG_TYPES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_config_migration_manager.py) | Reference |
| GET | `/api/v1/orgs/{org_id}/services` | [`orgs.services.listOrgServices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/services/list-org-services) | [`OrgConfigMigrationManager.CONFIG_TYPES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_config_migration_manager.py) | Reference |
| POST | `/api/v1/orgs/{org_id}/services` | [`orgs.services.createOrgService`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/services/create-org-service) | [`OrgConfigMigrationManager.CONFIG_TYPES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_config_migration_manager.py) | Reference |
| GET | `/api/v1/orgs/{org_id}/vpns` | [`orgs.vpns.listOrgVpns`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/vpns/list-org-vpns) | [`OrgConfigMigrationManager.CONFIG_TYPES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_config_migration_manager.py) | Reference |
| POST | `/api/v1/orgs/{org_id}/vpns` | [`orgs.vpns.createOrgVpn`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/vpns/create-org-vpn) | [`OrgConfigMigrationManager.CONFIG_TYPES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_config_migration_manager.py) | Reference |

## Menu 189

- Title: Create a new organization support ticket
- Handler: `OrgTicketManager.create_ticket`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`InputUtils`](Menu-API-Endpoints#inpututils), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver)
- Endpoints: 1

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| POST | `/api/v1/orgs/{org_id}/tickets` | [`orgs.tickets.createOrgTicket`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/tickets/create-org-ticket) | [`OrgTicketManager._submit_create_ticket`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_ticket_manager.py) | Call |

## Menu 190

- Title: Add a comment (with optional file attachment) to a support ticket
- Handler: `OrgTicketManager.add_comment`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`InputUtils`](Menu-API-Endpoints#inpututils), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver)
- Endpoints: 3

```mermaid
flowchart LR
    menu["Menu 190: Add a<br/>comment with<br/>optional file<br/>atta..."]
    menu --> c1["OrgTicketManager"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}/tickets"]
    c1 --> e2["POST<br/>/api/v1/orgs<br/>/{org_id}/tickets<br/>/{ticket_id}<br/>/comments"]
    c1 --> e3["POST<br/>/api/v1/orgs<br/>/{org_id}/tickets<br/>/{ticket_id}<br/>/comments"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/tickets` | [`orgs.tickets.listOrgTickets`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/tickets/list-org-tickets) | [`OrgTicketManager._fetch_tickets_for_selection`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_ticket_manager.py) | Call |
| POST | `/api/v1/orgs/{org_id}/tickets/{ticket_id}/comments` | [`orgs.tickets.addOrgTicketComment`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/tickets/add-org-ticket-comment) | [`OrgTicketManager._submit_text_comment`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_ticket_manager.py) | Call |
| POST | `/api/v1/orgs/{org_id}/tickets/{ticket_id}/comments` | [`orgs.tickets.addOrgTicketCommentFile`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/tickets/add-org-ticket-comment) | [`OrgTicketManager._submit_comment`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_ticket_manager.py) | Call |

## Menu 191

- Title: Update fields on an existing support ticket
- Handler: `OrgTicketManager.update_ticket`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`InputUtils`](Menu-API-Endpoints#inpututils), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver)
- Endpoints: 2

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/tickets` | [`orgs.tickets.listOrgTickets`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/tickets/list-org-tickets) | [`OrgTicketManager._fetch_tickets_for_selection`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_ticket_manager.py) | Call |
| PUT | `/api/v1/orgs/{org_id}/tickets/{ticket_id}` | [`orgs.tickets.updateOrgTicket`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/tickets/update-org-ticket) | [`OrgTicketManager._update_via_api`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_ticket_manager.py) | Call |

## Menu 194

- Title: DESTRUCTIVE: Clone Device Config to Gateway Template - Select a gateway, extract its local config, and create a new org gateway template (Requires typing 'CREATE' to confirm)
- Handler: `DeviceConfigTemplateClonerManager.clone`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils)
- Endpoints: 5

```mermaid
flowchart LR
    menu["Menu 194:<br/>DESTRUCTIVE: Clone<br/>Device Config to<br/>G..."]
    menu --> c1["DeviceConfigTemplateClonerManager"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates"]
    c1 --> e2["POST<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates"]
    c1 --> e3["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
    c1 --> e4["GET<br/>/api/v1/sites<br/>/{site_id}/devices"]
    c1 --> e5["GET<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/{device_id}"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/gatewaytemplates` | [`orgs.gatewaytemplates.listOrgGatewayTemplates`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/list-org-gateway-templates) | [`DeviceConfigTemplateClonerManager._fetch_existing_template_names`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/device_template_cloner.py) | Call |
| POST | `/api/v1/orgs/{org_id}/gatewaytemplates` | [`orgs.gatewaytemplates.createOrgGatewayTemplate`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/create-org-gateway-template) | [`DeviceConfigTemplateClonerManager._create_template`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/device_template_cloner.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`DeviceConfigTemplateClonerManager._list_sites`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/device_template_cloner.py) | Call |
| GET | `/api/v1/sites/{site_id}/devices` | [`sites.devices.listSiteDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/list-site-devices) | [`DeviceConfigTemplateClonerManager._list_gateways`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/device_template_cloner.py) | Call |
| GET | `/api/v1/sites/{site_id}/devices/{device_id}` | [`sites.devices.getSiteDevice`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/get-site-device) | [`DeviceConfigTemplateClonerManager._fetch_device_config`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/gateway/device_template_cloner.py) | Call |

## Menu 206

- Title: DESTRUCTIVE: Manage org Zscaler synthetic probes - Build/merge/swap synthetic_test.custom_probes from curated Zscaler catalogue
- Handler: `lambda: manage_org_synthetic_probes(MainEntrypoint.context.apisession, ConfigUtils.get_cached_or_prompted_org_id())`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint)
- Endpoints: 5

```mermaid
flowchart LR
    menu["Menu 206:<br/>DESTRUCTIVE: Manage<br/>org Zscaler synth..."]
    menu --> c1["SyntheticProbe<br/>SettingApplier"]
    c1 --> e1["PUT<br/>/api/v1/orgs<br/>/{org_id}/setting"]
    menu --> c2["_fetch_setting"]
    c2 --> e2["GET<br/>/api/v1/orgs<br/>/{org_id}/setting"]
    menu --> c3["_fetch_site_setting"]
    c3 --> e3["GET<br/>/api/v1/sites<br/>/{site_id}/setting"]
    menu --> c4["_list_org_sites"]
    c4 --> e4["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
    menu --> c5["_put_site_setting"]
    c5 --> e5["PUT<br/>/api/v1/sites<br/>/{site_id}/setting"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/setting` | [`orgs.setting.getOrgSettings`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/setting/get-org-settings) | [`_fetch_setting`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_synthetic_probes_manager.py) | Call |
| PUT | `/api/v1/orgs/{org_id}/setting` | [`orgs.setting.updateOrgSettings`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/setting/update-org-settings) | [`SyntheticProbeSettingApplier.write_setting`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_synthetic_probes_manager.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`_list_org_sites`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_synthetic_probes_manager.py) | Call |
| GET | `/api/v1/sites/{site_id}/setting` | [`sites.setting.getSiteSetting`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/setting/get-site-setting) | [`_fetch_site_setting`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_synthetic_probes_manager.py) | Call |
| PUT | `/api/v1/sites/{site_id}/setting` | [`sites.setting.updateSiteSettings`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/setting/update-site-settings) | [`_put_site_setting`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/org/org_synthetic_probes_manager.py) | Call |

## Menu 207

- Title: DESTRUCTIVE: Migrate APs between device profiles - Reassign every AP bound to a source device profile to a chosen target profile (Requires typing 'MIGRATE' or 'DRY-RUN' to confirm)
- Handler: `lambda: APProfileMigrationManager.migrate_aps_between_device_profiles(MainEntrypoint.context.apisession)`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`RateLimitingUtils`](Menu-API-Endpoints#ratelimitingutils)
- Endpoints: 4

```mermaid
flowchart LR
    menu["Menu 207:<br/>DESTRUCTIVE: Migrate<br/>APs between devi..."]
    menu --> c1["APProfileMigrationManager"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/deviceprofiles"]
    c1 --> e2["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
    c1 --> e3["GET<br/>/api/v1/sites<br/>/{site_id}/devices"]
    c1 --> e4["PUT<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/{device_id}"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/deviceprofiles` | [`orgs.deviceprofiles.listOrgDeviceProfiles`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/device-profiles/list-org-device-profiles) | [`APProfileMigrationManager._fetch_and_sort_ap_profiles`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/ap_profile_migration_manager.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`APProfileMigrationManager._discover_aps_on_source_profile`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/ap_profile_migration_manager.py) | Call |
| GET | `/api/v1/sites/{site_id}/devices` | [`sites.devices.listSiteDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/list-site-devices) | [`APProfileMigrationManager._discover_aps_on_source_profile`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/ap_profile_migration_manager.py) | Call |
| PUT | `/api/v1/sites/{site_id}/devices/{device_id}` | [`sites.devices.updateSiteDevice`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/update-site-device) | [`APProfileMigrationManager._reassign_one_ap`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/ap_profile_migration_manager.py) | Call |

## Menu 208

- Title: DESTRUCTIVE: Revert an AP profile migration from a backup file - Reassign each listed AP back to its original device profile (Requires typing 'REVERT' to confirm)
- Handler: `lambda: APProfileMigrationManager.revert_ap_profile_migration(MainEntrypoint.context.apisession)`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`RateLimitingUtils`](Menu-API-Endpoints#ratelimitingutils)
- Endpoints: 2

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/deviceprofiles/{deviceprofile_id}` | [`orgs.deviceprofiles.getOrgDeviceProfile`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/device-profiles/get-org-device-profile) | [`APProfileMigrationManager._verify_source_profile_exists`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/ap_profile_migration_manager.py) | Call |
| PUT | `/api/v1/sites/{site_id}/devices/{device_id}` | [`sites.devices.updateSiteDevice`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/update-site-device) | [`APProfileMigrationManager._revert_one_ap`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/ap_profile_migration_manager.py) | Call |

## Menu 239

- Title: Launch the upgrade capture portal on port 8056 (pre-check, upgrade, post-check)
- Handler: `lambda: _launch_capture_portal()`
- Endpoints: 20

```mermaid
flowchart LR
    menu["Menu 239: Launch the<br/>upgrade capture<br/>portal on..."]
    menu --> c1["_ENDPOINT_MODULES"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}/devices<br/>/upgrade<br/>/{upgrade_id}"]
    c1 --> e2["POST<br/>/api/v1/orgs<br/>/{org_id}/devices<br/>/upgrade<br/>/{upgrade_id}/cancel"]
    c1 --> e3["POST<br/>/api/v1/orgs<br/>/{org_id}/ssr<br/>/upgrade<br/>/{upgrade_id}/cancel"]
    c1 --> e4["GET<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/events/search"]
    c1 --> e5["GET<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/upgrade<br/>/{upgrade_id}"]
    c1 --> e6["POST<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/upgrade<br/>/{upgrade_id}/cancel"]
    c1 --> e7["GET<br/>/api/v1/sites<br/>/{site_id}/ssr<br/>/upgrade<br/>/{upgrade_id}"]
    menu --> c2["build_site_rows"]
    c2 --> e8["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
    c2 --> e9["GET<br/>/api/v1/orgs<br/>/{org_id}/stats<br/>/sites"]
    menu --> c3["AggregateUpgrade<br/>Service"]
    c3 --> e10["POST<br/>/api/v1/orgs<br/>/{org_id}/devices<br/>/upgrade"]
    menu --> c4["DEVICE_LISTING_ENDPO<br/>INT"]
    c4 --> e11["GET<br/>/api/v1/sites<br/>/{site_id}/devices"]
    menu --> c5["ENDPOINT_ORG_SSRS"]
    c5 --> e12["POST<br/>/api/v1/orgs<br/>/{org_id}/ssr<br/>/upgrade"]
    menu --> more["8 more endpoints in<br/>the table"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| POST | `/api/v1/orgs/{org_id}/devices/upgrade` | [`orgs.devices.upgradeOrgDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/upgrade-org-devices) | [`AggregateUpgradeService._cancellation_result`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/aggregate_upgrade_service.py) | Name |
| GET | `/api/v1/orgs/{org_id}/devices/upgrade/{upgrade_id}` | [`orgs.devices.getOrgDeviceUpgrade`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/get-org-device-upgrade) | [`_ENDPOINT_MODULES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/upgrade_service.py) | Name |
| POST | `/api/v1/orgs/{org_id}/devices/upgrade/{upgrade_id}/cancel` | [`orgs.devices.cancelOrgDeviceUpgrade`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/cancel-org-device-upgrade) | [`_ENDPOINT_MODULES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/upgrade_service.py) | Name |
| GET | `/api/v1/orgs/{org_id}/inventory` | [`orgs.inventory.getOrgInventory`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/inventory/get-org-inventory) | [`read_upgrade_org_inventory`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/portals/upgrade_portal/upgrade/options.py) | Reference |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`build_site_rows`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/portals/upgrade_portal/app/routes/select.py) | Name |
| POST | `/api/v1/orgs/{org_id}/ssr/upgrade` | [`orgs.ssr.upgradeOrgSsrs`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/upgrade-org-ssrs) | [`ENDPOINT_ORG_SSRS`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/upgrade_service.py) | Name |
| POST | `/api/v1/orgs/{org_id}/ssr/upgrade/{upgrade_id}/cancel` | [`orgs.ssr.cancelOrgSsrUpgrade`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/cancel-org-ssr-upgrade) | [`_ENDPOINT_MODULES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/upgrade_service.py) | Name |
| GET | `/api/v1/orgs/{org_id}/ssr/versions` | [`orgs.ssr.listOrgAvailableSsrVersions`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/list-org-available-ssr-versions) | [`_ssr_versions`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/upgrade_service.py) | Name |
| GET | `/api/v1/orgs/{org_id}/stats/devices` | [`orgs.stats.listOrgDevicesStats`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/stats/devices/list-org-devices-stats) | [`read_fleet_statistics`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/portals/upgrade_portal/upgrade/gate.py) | Reference |
| GET | `/api/v1/orgs/{org_id}/stats/sites` | [`orgs.stats.listOrgSiteStats`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/stats/sites/list-org-site-stats) | [`build_site_rows`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/portals/upgrade_portal/app/routes/select.py) | Name |
| GET | `/api/v1/self` | [`self.self.getSelf`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/self/account/get-self) | [`default_token_identity`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/portals/upgrade_portal/app/routes/auth.py) | Call |
| GET | `/api/v1/sites/{site_id}/devices` | [`sites.devices.listSiteDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/list-site-devices) | [`DEVICE_LISTING_ENDPOINT`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/running_version.py) | Name |
| GET | `/api/v1/sites/{site_id}/devices/events/search` | [`sites.devices.searchSiteDeviceEvents`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/search-site-device-events) | [`_ENDPOINT_MODULES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/upgrade_service.py) | Name |
| POST | `/api/v1/sites/{site_id}/devices/upgrade` | [`sites.devices.upgradeSiteDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/upgrade-site-devices) | [`ENDPOINT_SITE_DEVICES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/upgrade_service.py) | Name |
| GET | `/api/v1/sites/{site_id}/devices/upgrade/{upgrade_id}` | [`sites.devices.getSiteDeviceUpgrade`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/get-site-device-upgrade) | [`_ENDPOINT_MODULES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/upgrade_service.py) | Name |
| POST | `/api/v1/sites/{site_id}/devices/upgrade/{upgrade_id}/cancel` | [`sites.devices.cancelSiteDeviceUpgrade`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/cancel-site-device-upgrade) | [`_ENDPOINT_MODULES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/upgrade_service.py) | Name |
| GET | `/api/v1/sites/{site_id}/devices/versions` | [`sites.devices.listSiteAvailableDeviceVersions`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/list-site-available-device-versions) | [`_version_rows`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/upgrade_service.py) | Name |
| POST | `/api/v1/sites/{site_id}/devices/{device_id}/upgrade` | [`sites.devices.upgradeDevice`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/upgrade-device) | [`ENDPOINT_SITE_DEVICE`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/upgrade_service.py) | Name |
| GET | `/api/v1/sites/{site_id}/ssr/upgrade/{upgrade_id}` | [`sites.ssr.getSiteSsrUpgrade`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/get-site-ssr-upgrade) | [`_ENDPOINT_MODULES`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/upgrade_service.py) | Name |
| GET | `/api/v1/sites/{site_id}/stats/devices` | [`sites.stats.listSiteDevicesStats`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/stats/devices/list-site-devices-stats) | [`SiteStatsFirmwareEvidenceReader._read_site_statistics`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/portals/upgrade_portal/api/run_controls/routes.py) | Call |

## Menu 281

- Title: DESTRUCTIVE: Acknowledge recent unacknowledged alarms (Requires typing 'ACK <count>' to confirm, supports --dry-run)
- Handler: `lambda dry_run=False: AlertDigestOperation.run_acknowledge(dry_run=dry_run)`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver)
- Endpoints: 4

```mermaid
flowchart LR
    menu["Menu 281:<br/>DESTRUCTIVE:<br/>Acknowledge recent<br/>unack..."]
    menu --> c1["AlertDigestClient"]
    c1 --> e1["GET<br/>/api/v1/const<br/>/alarm_defs"]
    c1 --> e2["POST<br/>/api/v1/orgs<br/>/{org_id}/alarms/ack"]
    c1 --> e3["GET<br/>/api/v1/orgs<br/>/{org_id}/alarms<br/>/search"]
    c1 --> e4["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/const/alarm_defs` | [`const.alarm_defs.listAlarmDefinitions`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/constants/events/list-alarm-definitions) | [`AlertDigestClient.list_alarm_definitions`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/intelligence/reports/alert_digest/client.py) | Call |
| POST | `/api/v1/orgs/{org_id}/alarms/ack` | [`orgs.alarms.ackOrgMultipleAlarms`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/alarms/ack-org-multiple-alarms) | [`AlertDigestClient.acknowledge_alarms`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/intelligence/reports/alert_digest/client.py) | Call |
| GET | `/api/v1/orgs/{org_id}/alarms/search` | [`orgs.alarms.searchOrgAlarms`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/alarms/search-org-alarms) | [`AlertDigestClient._read_first_alarm_page`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/intelligence/reports/alert_digest/client.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`AlertDigestClient.list_org_sites`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/intelligence/reports/alert_digest/client.py) | Call |

## Menu 286

- Title: DESTRUCTIVE: Client CoA, reauthentication, and disconnect (Requires typing the target to confirm, supports --dry-run)
- Handler: `lambda dry_run=False: ClientSessionControl.run(MainEntrypoint.context.apisession, ConfigUtils.get_cached_or_prompted_org_id(), dry_run=dry_run)`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`PromptUtils`](Menu-API-Endpoints#promptutils)
- Endpoints: 5

```mermaid
flowchart LR
    menu["Menu 286:<br/>DESTRUCTIVE: Client<br/>CoA, reauthentica..."]
    menu --> c1["MistSessionControl<br/>ApiClient"]
    c1 --> e1["POST<br/>/api/v1/sites<br/>/{site_id}/clients<br/>/{client_mac}/coa"]
    c1 --> e2["POST<br/>/api/v1/sites<br/>/{site_id}/clients<br/>/{client_mac}<br/>/disconnect"]
    c1 --> e3["POST<br/>/api/v1/sites<br/>/{site_id}/clients<br/>/{client_mac}<br/>/unauthorize"]
    c1 --> e4["POST<br/>/api/v1/sites<br/>/{site_id}/rogues<br/>/{rogue_bssid}<br/>/deauth_clients"]
    c1 --> e5["POST<br/>/api/v1/sites<br/>/{site_id}<br/>/wired_clients<br/>/{client_mac}/coa"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| POST | `/api/v1/sites/{site_id}/clients/{client_mac}/coa` | [`sites.clients.reauthSiteDot1xWirelessClient`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/wi-fi/reauth-site-dot1x-wireless-client) | [`MistSessionControlApiClient._SDK_CALLS`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/client_session_control/actions.py) | Reference |
| POST | `/api/v1/sites/{site_id}/clients/{client_mac}/disconnect` | [`sites.clients.disconnectSiteWirelessClient`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/wi-fi/disconnect-site-wireless-client) | [`MistSessionControlApiClient._SDK_CALLS`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/client_session_control/actions.py) | Reference |
| POST | `/api/v1/sites/{site_id}/clients/{client_mac}/unauthorize` | [`sites.clients.unauthorizeSiteWirelessClient`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/wi-fi/unauthorize-site-wireless-client) | [`MistSessionControlApiClient._SDK_CALLS`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/client_session_control/actions.py) | Reference |
| POST | `/api/v1/sites/{site_id}/rogues/{rogue_bssid}/deauth_clients` | [`sites.rogues.deauthSiteWirelessClientsConnectedToARogue`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/wi-fi/deauth-site-wireless-clients-connected-to-a-rogue) | [`MistSessionControlApiClient._SDK_CALLS`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/client_session_control/actions.py) | Reference |
| POST | `/api/v1/sites/{site_id}/wired_clients/{client_mac}/coa` | [`sites.wired_clients.reauthSiteDot1xWiredClient`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/lan/reauth-site-dot1x-wired-client) | [`MistSessionControlApiClient._SDK_CALLS`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/device/client_session_control/actions.py) | Reference |

## Menu 287

- Title: DESTRUCTIVE: Replace a Mist inventory device for RMA (Requires typing 'REPLACE' to confirm, supports --dry-run)
- Handler: `lambda dry_run=False: DeviceReplaceOperation.run(dry_run=dry_run)`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`InputUtils`](Menu-API-Endpoints#inpututils)
- Endpoints: 3

```mermaid
flowchart LR
    menu["Menu 287:<br/>DESTRUCTIVE: Replace<br/>a Mist inventory..."]
    menu --> c1["DeviceReplaceClient"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}/inventory"]
    c1 --> e2["POST<br/>/api/v1/orgs<br/>/{org_id}/inventory<br/>/replace"]
    c1 --> e3["GET<br/>/api/v1/sites<br/>/{site_id}/devices<br/>/{device_id}"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}/inventory` | [`orgs.inventory.getOrgInventory`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/inventory/get-org-inventory) | [`DeviceReplaceClient.list_inventory`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/inventory/device_replace/client.py) | Call |
| POST | `/api/v1/orgs/{org_id}/inventory/replace` | [`orgs.inventory.replaceOrgDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/inventory/replace-org-devices) | [`DeviceReplaceClient.replace_device`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/inventory/device_replace/client.py) | Call |
| GET | `/api/v1/sites/{site_id}/devices/{device_id}` | [`sites.devices.getSiteDevice`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/get-site-device) | [`DeviceReplaceClient.get_old_configuration`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/inventory/device_replace/client.py) | Call |

## Menu 291

- Title: DESTRUCTIVE: Optimize or reset site RRM with before and after plan capture (Requires typing 'OPTIMIZE' or 'RESET' to confirm, dry-run unless --live-run is given)
- Handler: `lambda dry_run=RRM_DRY_RUN_DEFAULT: RrmResetOperation.run(dry_run=dry_run)`
- Shared helpers: [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`PromptUtils`](Menu-API-Endpoints#promptutils), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver), [`SourceDependencyResolverService`](Menu-API-Endpoints#sourcedependencyresolverservice)
- Endpoints: 2

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/sites/{site_id}/rrm/current` | [`sites.rrm.getSiteCurrentChannelPlanning`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/rrm/get-site-current-channel-planning) | [`RrmResetClient.get_current_plan`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/site/rrm_reset/client.py) | Call |
| POST | `/api/v1/sites/{site_id}/rrm/optimize` | [`sites.rrm.optimizeSiteRrm`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/wi-fi/optimize-site-rrm) | [`RrmResetClient.optimize`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/site/rrm_reset/client.py) | Call |

## Menu 292

- Title: DESTRUCTIVE: Import PSKs, user MACs, and assets from CSV (Requires typing 'IMPORT <row_count>' to confirm, supports --dry-run)
- Handler: `lambda dry_run=False: CsvImportOperation.run(dry_run=dry_run)`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`InputUtils`](Menu-API-Endpoints#inpututils)
- Endpoints: 10

```mermaid
flowchart LR
    menu["Menu 292:<br/>DESTRUCTIVE: Import<br/>PSKs, user MACs,..."]
    menu --> c1["CsvImportCatalog"]
    c1 --> e1["POST<br/>/api/v1/orgs<br/>/{org_id}/assets<br/>/import"]
    c1 --> e2["POST<br/>/api/v1/orgs<br/>/{org_id}/psks<br/>/import"]
    c1 --> e3["POST<br/>/api/v1/orgs<br/>/{org_id}/usermacs<br/>/import"]
    c1 --> e4["POST<br/>/api/v1/sites<br/>/{site_id}/assets<br/>/import"]
    c1 --> e5["POST<br/>/api/v1/sites<br/>/{site_id}/psks<br/>/import"]
    menu --> c2["CsvImportClient"]
    c2 --> e6["POST<br/>/api/v1/orgs<br/>/{org_id}/assets<br/>/import"]
    c2 --> e7["POST<br/>/api/v1/orgs<br/>/{org_id}/psks<br/>/import"]
    c2 --> e8["POST<br/>/api/v1/orgs<br/>/{org_id}/usermacs<br/>/import"]
    c2 --> e9["POST<br/>/api/v1/sites<br/>/{site_id}/assets<br/>/import"]
    c2 --> e10["POST<br/>/api/v1/sites<br/>/{site_id}/psks<br/>/import"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| POST | `/api/v1/orgs/{org_id}/assets/import` | [`orgs.assets.importOrgAssets`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/assets/import-org-assets) | [`CsvImportCatalog.DEFINITIONS`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/inventory/csv_imports/model.py) | Name |
| POST | `/api/v1/orgs/{org_id}/assets/import` | [`orgs.assets.importOrgAssetsFile`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/assets/import-org-assets) | [`CsvImportClient._CALLS`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/inventory/csv_imports/client.py) | Reference |
| POST | `/api/v1/orgs/{org_id}/psks/import` | [`orgs.psks.importOrgPsks`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/psks/import-org-psks) | [`CsvImportCatalog.DEFINITIONS`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/inventory/csv_imports/model.py) | Name |
| POST | `/api/v1/orgs/{org_id}/psks/import` | [`orgs.psks.importOrgPsksFile`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/psks/import-org-psks) | [`CsvImportClient._CALLS`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/inventory/csv_imports/client.py) | Reference |
| POST | `/api/v1/orgs/{org_id}/usermacs/import` | [`orgs.usermacs.importOrgUserMacs`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/user-macs/import-org-user-macs) | [`CsvImportCatalog.DEFINITIONS`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/inventory/csv_imports/model.py) | Name |
| POST | `/api/v1/orgs/{org_id}/usermacs/import` | [`orgs.usermacs.importOrgUserMacsFile`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/user-macs/import-org-user-macs) | [`CsvImportClient._CALLS`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/inventory/csv_imports/client.py) | Reference |
| POST | `/api/v1/sites/{site_id}/assets/import` | [`sites.assets.importSiteAssets`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/assets/import-site-assets) | [`CsvImportCatalog.DEFINITIONS`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/inventory/csv_imports/model.py) | Name |
| POST | `/api/v1/sites/{site_id}/assets/import` | [`sites.assets.importSiteAssetsFile`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/assets/import-site-assets) | [`CsvImportClient._CALLS`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/inventory/csv_imports/client.py) | Reference |
| POST | `/api/v1/sites/{site_id}/psks/import` | [`sites.psks.importSitePsks`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/psks/import-site-psks) | [`CsvImportCatalog.DEFINITIONS`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/inventory/csv_imports/model.py) | Name |
| POST | `/api/v1/sites/{site_id}/psks/import` | [`sites.psks.importSitePsksFile`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/psks/import-site-psks) | [`CsvImportClient._CALLS`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/resources/inventory/csv_imports/client.py) | Reference |

## Menu 293

- Title: DESTRUCTIVE: Run the Mist Edge lifecycle operation (Requires typing 'CLAIM', 'ASSIGN', 'UNASSIGN', 'BOUNCE', or 'UPGRADE' to confirm, supports --dry-run)
- Handler: `lambda dry_run=False: MxEdgeLifecycleOperation.run(dry_run=dry_run)`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`InputUtils`](Menu-API-Endpoints#inpututils)
- Endpoints: 0

The map finds no Mist API request for this menu option.

## Menu 305

- Title: DESTRUCTIVE: Organization Auto-Upgrade Policy - Set model versions and restore all site inheritance (Requires typing 'CONFIGURE', verified full backups, supports --dry-run)
- Handler: `lambda: PolicyMenu(api=_build_policy_api(), inputs=PolicyMenuInputs(organization=ConfigUtils.get_cached_or_prompted_org_id, selectors=(lambda: _build_org_ap_...`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`DataExporter`](Menu-API-Endpoints#dataexporter), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`RateLimitingUtils`](Menu-API-Endpoints#ratelimitingutils), [`SourceDependencyResolver`](Menu-API-Endpoints#sourcedependencyresolver)
- Endpoints: 11

```mermaid
flowchart LR
    menu["Menu 305:<br/>DESTRUCTIVE:<br/>Organization<br/>Auto-Upgrad..."]
    menu --> c1["PolicyApi"]
    c1 --> e1["GET<br/>/api/v1/const<br/>/device_models"]
    c1 --> e2["GET<br/>/api/v1/orgs<br/>/{org_id}/devices<br/>/versions"]
    c1 --> e3["GET<br/>/api/v1/orgs<br/>/{org_id}/inventory"]
    c1 --> e4["GET<br/>/api/v1/orgs<br/>/{org_id}/setting"]
    c1 --> e5["PUT<br/>/api/v1/orgs<br/>/{org_id}/setting"]
    c1 --> e6["GET<br/>/api/v1/orgs<br/>/{org_id}/ssr<br/>/versions"]
    c1 --> e7["GET<br/>/api/v1/sites<br/>/{site_id}/setting"]
    c1 --> e8["PUT<br/>/api/v1/sites<br/>/{site_id}/setting"]
    menu --> c2["APICoreFetchUtils"]
    c2 --> e9["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
    menu --> c3["OrgLevelAPFirmware<br/>Upgrader"]
    c3 --> e10["GET<br/>/api/v1/msps<br/>/{msp_id}/orgs"]
    menu --> c4["PolicyAdmission"]
    c4 --> e11["GET<br/>/api/v1/self/usage"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/const/device_models` | [`const.device_models.listDeviceModels`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/constants/models/list-device-models) | [`PolicyApi.models`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware_policy/sdk.py) | Call |
| GET | `/api/v1/msps/{msp_id}/orgs` | [`msps.orgs.listMspOrgs`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/msps/orgs/list-msp-orgs) | [`OrgLevelAPFirmwareUpgrader._call_list_msp_orgs`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware/org_ap_upgrader.py) | Call |
| GET | `/api/v1/orgs/{org_id}/devices/versions` | [`orgs.devices.listOrgAvailableDeviceVersions`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/list-org-available-device-versions) | [`PolicyApi.versions`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware_policy/sdk.py) | Call |
| GET | `/api/v1/orgs/{org_id}/inventory` | [`orgs.inventory.getOrgInventory`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/inventory/get-org-inventory) | [`PolicyApi.inventory`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware_policy/sdk.py) | Call |
| GET | `/api/v1/orgs/{org_id}/setting` | [`orgs.setting.getOrgSettings`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/setting/get-org-settings) | [`PolicyApi.read`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware_policy/sdk.py) | Call |
| PUT | `/api/v1/orgs/{org_id}/setting` | [`orgs.setting.updateOrgSettings`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/setting/update-org-settings) | [`PolicyApi.write`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware_policy/sdk.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`APICoreFetchUtils.all_sites_with_limit`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/mist/access/api/api_core_fetch_utils.py) | Call |
| GET | `/api/v1/orgs/{org_id}/ssr/versions` | [`orgs.ssr.listOrgAvailableSsrVersions`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/utilities/upgrade/list-org-available-ssr-versions) | [`PolicyApi.versions`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware_policy/sdk.py) | Call |
| GET | `/api/v1/self/usage` | [`self.usage.getSelfApiUsage`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/self/account/get-self-api-usage) | [`PolicyAdmission.mist_get`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware_policy/sdk.py) | Call |
| GET | `/api/v1/sites/{site_id}/setting` | [`sites.setting.getSiteSetting`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/setting/get-site-setting) | [`PolicyApi.read`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware_policy/sdk.py) | Call |
| PUT | `/api/v1/sites/{site_id}/setting` | [`sites.setting.updateSiteSettings`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/setting/update-site-settings) | [`PolicyApi.write`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware_policy/sdk.py) | Call |

## Menu 306

- Title: DESTRUCTIVE: Restore organization and site firmware policies from private backups (Requires typing 'RESTORE', verified recovery backups, supports --dry-run)
- Handler: `lambda: RestoreMenu(api=_build_policy_api(), inputs=PolicyMenuInputs(organization=ConfigUtils.get_cached_or_prompted_org_id, stopped=ConfigUtils.check_stop_s...`
- Shared helpers: [`ConfigUtils`](Menu-API-Endpoints#configutils), [`InputUtils`](Menu-API-Endpoints#inpututils), [`MainEntrypoint`](Menu-API-Endpoints#mainentrypoint), [`RateLimitingUtils`](Menu-API-Endpoints#ratelimitingutils)
- Endpoints: 7

```mermaid
flowchart LR
    menu["Menu 306:<br/>DESTRUCTIVE: Restore<br/>organization and..."]
    menu --> c1["PolicyApi"]
    c1 --> e1["GET<br/>/api/v1/orgs<br/>/{org_id}"]
    c1 --> e2["GET<br/>/api/v1/orgs<br/>/{org_id}/setting"]
    c1 --> e3["PUT<br/>/api/v1/orgs<br/>/{org_id}/setting"]
    c1 --> e4["GET<br/>/api/v1/orgs<br/>/{org_id}/sites"]
    c1 --> e5["GET<br/>/api/v1/sites<br/>/{site_id}/setting"]
    c1 --> e6["PUT<br/>/api/v1/sites<br/>/{site_id}/setting"]
    menu --> c2["PolicyAdmission"]
    c2 --> e7["GET<br/>/api/v1/self/usage"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/orgs/{org_id}` | [`orgs.orgs.getOrg`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/get-org) | [`PolicyApi.organization`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware_policy/sdk.py) | Call |
| GET | `/api/v1/orgs/{org_id}/setting` | [`orgs.setting.getOrgSettings`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/setting/get-org-settings) | [`PolicyApi.read`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware_policy/sdk.py) | Call |
| PUT | `/api/v1/orgs/{org_id}/setting` | [`orgs.setting.updateOrgSettings`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/setting/update-org-settings) | [`PolicyApi.write`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware_policy/sdk.py) | Call |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`PolicyApi.sites`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware_policy/sdk.py) | Call |
| GET | `/api/v1/self/usage` | [`self.usage.getSelfApiUsage`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/self/account/get-self-api-usage) | [`PolicyAdmission.mist_get`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware_policy/sdk.py) | Call |
| GET | `/api/v1/sites/{site_id}/setting` | [`sites.setting.getSiteSetting`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/setting/get-site-setting) | [`PolicyApi.read`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware_policy/sdk.py) | Call |
| PUT | `/api/v1/sites/{site_id}/setting` | [`sites.setting.updateSiteSettings`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/setting/update-site-settings) | [`PolicyApi.write`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/operations/execution/firmware_policy/sdk.py) | Call |

## Menu 310

- Title: Plan a campus clone, preview EVPN, or create lab templates, device profiles, or a new site
- Handler: `lambda dry_run=None: _preview_campus_addresses(dry_run)`
- Shared helpers: [`InputUtils`](Menu-API-Endpoints#inpututils)
- Endpoints: 29

```mermaid
flowchart LR
    menu["Menu 310: Plan a<br/>campus clone,<br/>preview EVPN, or..."]
    menu --> c1["SwitchConsole"]
    c1 --> e1["GET<br/>/api/v1/msps<br/>/{msp_id}/orgs"]
    c1 --> e2["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/deviceprofiles"]
    c1 --> e3["POST<br/>/api/v1/orgs<br/>/{org_id}<br/>/deviceprofiles"]
    c1 --> e4["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/deviceprofiles<br/>/{deviceprofile_id}"]
    c1 --> e5["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/evpn_topologies"]
    c1 --> e6["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/evpn_topologies<br/>/{evpn_topology_id}"]
    c1 --> e7["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates"]
    c1 --> e8["POST<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates"]
    c1 --> e9["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/gatewaytemplates<br/>/{gatewaytemplate_id}"]
    c1 --> e10["GET<br/>/api/v1/orgs<br/>/{org_id}/networks"]
    c1 --> e11["GET<br/>/api/v1/orgs<br/>/{org_id}<br/>/networktemplates"]
    c1 --> e12["POST<br/>/api/v1/orgs<br/>/{org_id}<br/>/networktemplates"]
    menu --> more["17 more endpoints in<br/>the table"]
```

| Method | Path | SDK function | Called from | Found by |
| - | - | - | - | - |
| GET | `/api/v1/msps/{msp_id}/orgs` | [`msps.orgs.listMspOrgs`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/msps/orgs/list-msp-orgs) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/orgs/{org_id}/deviceprofiles` | [`orgs.deviceprofiles.listOrgDeviceProfiles`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/device-profiles/list-org-device-profiles) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| POST | `/api/v1/orgs/{org_id}/deviceprofiles` | [`orgs.deviceprofiles.createOrgDeviceProfile`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/device-profiles/create-org-device-profile) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/orgs/{org_id}/deviceprofiles/{deviceprofile_id}` | [`orgs.deviceprofiles.getOrgDeviceProfile`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/device-profiles/get-org-device-profile) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/orgs/{org_id}/evpn_topologies` | [`orgs.evpn_topologies.listOrgEvpnTopologies`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/evpn-topologies/list-org-evpn-topologies) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/orgs/{org_id}/evpn_topologies/{evpn_topology_id}` | [`orgs.evpn_topologies.getOrgEvpnTopology`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/evpn-topologies/get-org-evpn-topology) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/orgs/{org_id}/gatewaytemplates` | [`orgs.gatewaytemplates.listOrgGatewayTemplates`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/list-org-gateway-templates) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| POST | `/api/v1/orgs/{org_id}/gatewaytemplates` | [`orgs.gatewaytemplates.createOrgGatewayTemplate`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/create-org-gateway-template) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/orgs/{org_id}/gatewaytemplates/{gatewaytemplate_id}` | [`orgs.gatewaytemplates.getOrgGatewayTemplate`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/gateway-templates/get-org-gateway-template) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/orgs/{org_id}/networks` | [`orgs.networks.listOrgNetworks`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/networks/list-org-networks) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/orgs/{org_id}/networktemplates` | [`orgs.networktemplates.listOrgNetworkTemplates`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/network-templates/list-org-network-templates) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| POST | `/api/v1/orgs/{org_id}/networktemplates` | [`orgs.networktemplates.createOrgNetworkTemplate`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/network-templates/create-org-network-template) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/orgs/{org_id}/networktemplates/{networktemplate_id}` | [`orgs.networktemplates.getOrgNetworkTemplate`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/network-templates/get-org-network-template) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/orgs/{org_id}/servicepolicies` | [`orgs.servicepolicies.listOrgServicePolicies`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/service-policies/list-org-service-policies) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/orgs/{org_id}/services` | [`orgs.services.listOrgServices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/services/list-org-services) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.listOrgSites`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/list-org-sites) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| POST | `/api/v1/orgs/{org_id}/sites` | [`orgs.sites.createOrgSite`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/orgs/sites/create-org-site) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/self` | [`self.self.getSelf`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/self/account/get-self) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/sites/{site_id}` | [`sites.sites.getSiteInfo`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/get-site-info) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/sites/{site_id}/devices` | [`sites.devices.listSiteDevices`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/devices/list-site-devices) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/sites/{site_id}/evpn_topologies` | [`sites.evpn_topologies.listSiteEvpnTopologies`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/evpn-topologies/list-site-evpn-topologies) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| POST | `/api/v1/sites/{site_id}/evpn_topologies` | [`sites.evpn_topologies.createSiteEvpnTopology`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/evpn-topologies/create-site-evpn-topology) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/sites/{site_id}/evpn_topologies/{evpn_topology_id}` | [`sites.evpn_topologies.getSiteEvpnTopology`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/evpn-topologies/get-site-evpn-topology) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/sites/{site_id}/gatewaytemplates/derived` | [`sites.gatewaytemplates.listSiteGatewayTemplatesDerived`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/gateway-templates/list-site-gateway-templates-derived) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/sites/{site_id}/networktemplates/derived` | [`sites.networktemplates.listSiteNetworkTemplatesDerived`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/network-templates/list-site-network-templates-derived) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/sites/{site_id}/servicepolicies/derived` | [`sites.servicepolicies.listSiteServicePoliciesDerived`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/service-policies/list-site-service-policies-derived) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/sites/{site_id}/services/derived` | [`sites.services.listSiteServicesDerived`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/services/list-site-services-derived) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/sites/{site_id}/setting` | [`sites.setting.getSiteSetting`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/setting/get-site-setting) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
| GET | `/api/v1/sites/{site_id}/sitetemplates/derived` | [`sites.sitetemplates.listSiteSiteTemplatesDerived`](https://www.juniper.net/documentation/us/en/software/mist/api/http/api/sites/site-templates/list-site-site-templates-derived) | [`SwitchConsole.run`](https://github.com/jmorrison-juniper/MistHelper/blob/main/src/interfaces/campus_clone/cli/__main__.py) | Curated |
