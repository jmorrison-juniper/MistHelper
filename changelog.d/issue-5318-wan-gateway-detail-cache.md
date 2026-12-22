### Show cached WAN gateway port status in the dashboard Details view

- **Fixed**: The WAN dashboard **Details** control no longer returns HTTP 503 for a
  gateway in the cached snapshot. It shows the port name, the link status, the link
  speed, the interface MAC address, and the snapshot collection time from the
  existing overview snapshot. It makes no Mist request. Port configuration, traffic
  counters, VPN peer paths, and WAN Insights show as unavailable, not as 0.
  Issue #5318.
