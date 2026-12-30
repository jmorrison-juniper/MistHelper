### Show cached WAN gateway port status in the dashboard Details view

- **Fixed**: On the WAN dashboard, **Details** shows cached ports for a gateway
  without a Mist request. The table shows each port name on one line with the
  link status, link speed, and interface MAC address. The panel keeps the initial
  collection time and warns you when a newer snapshot exists. Port configuration,
  traffic counters, VPN peer paths, and WAN Insights remain unavailable in this
  view (issue #5318).
