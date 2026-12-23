# Validation Guide: Campus Fabric Clone

The CLI and portal offer a manual address, EVPN, network, LAN gateway, and template preview, not a clone.
Use `fabric`, `bgp`, or `templates` in menu 310 or the optional JSON field in Operations.
Check the template example in the CLI guide. Verify the switch gateway, router ID, and custom service subnet.
Remove a service definition. Verify that the portal reports the missing service and shows no partial result.
Check that an omitted network stops the whole preview, even for a link outside a virtual switch.
Verify both peer offsets, BFD settings, and routing policy prefixes against the same pool.
If a policy reference is missing, verify that neither interface returns a partial pair.
Use `python MistHelper.py --menu 310` or open `/operations/campus-clone` with an MSP account.
For local tests, use the synthetic operator in `tests/e2e/web_portal/test_campus_clone.py`.
The read-only selection components verify both
site organizations and allow a device or device-type selection. They also collect requested
component categories. A request does not establish support or identify dependencies.
Use `devices` in menu 310 or select the device comparison in Operations.
After selection, the CLI shows the source, destination, devices, and requested components together.
This summary is not a clone plan and does not authorize writes.
Neither preview sends changes to Mist. Test the separate destination operation with synthetic HTTP responses.
Simulate a duplicate after the final check. Verify an unknown result and exactly one submission.
Do not expose SDK-backed selection until the worker verifies each organization through the selected MSP.

The default analyzer excludes tests that import `mistapi`.
Use this additional check for the selection test. Keep the required changed-file check.

```powershell
test-quality-analyzer --gate --config .github\test-quality-config.toml --baseline .github\test-quality-baseline.json --roots tests\integration\test_campus_clone_selection.py --include-mist-api --log-level WARNING
```

The address mapping planner records the supplied pool and relevant exclusions with each candidate.
The supplied evidence reference does not prove that the pool is approved or the inventory is complete.
The planner does not verify destination state and does not authorize writes.

The EVPN options preview translates explicit subnet fields and preserves supported BGP options.
The combined preview checks virtual-switch network references against the supplied network list.
The local schema specifies these instances for EX9200 switches only.
The preview does not verify device models or live network dependencies.
It rejects unsupported fields and does not add schema defaults.
The preview is always incomplete. It does not prove inventory completeness, destination isolation,
or safe writes. Live template inheritance and device attachments remain outside the preview.

The separate network preview translates explicit subnets and gateways in a limited field subset.
It rejects unknown fields and does not establish a safe destination or authorize writes.

1. Prepare the repository environment with the documented worktree bootstrap.
2. Run the feature's focused unit, contract, integration, and browser tests when they exist.
3. Use simulated organizations and sites. Confirm that planning sends zero writes.
4. Test invalid confirmation, stale evidence, a conflicting resource, an unknown response, and an exhausted pool.
5. Confirm that each affected write is blocked and that independent safe work is reported.
6. Confirm that the source receives no writes in every test.
7. For a live change, verify the specific lab target and require exact `CONFIRM` after review.

### Check a source change after review

1. Use the synthetic worker to review both templates from the device comparison.
2. Change a source EVPN role, pod, or downlink after review. Verify that confirmation results in no submission.
3. Repeat with a change to one source network or one selected routing policy.
4. Change the role only after the first simulated creation. Verify that the worker keeps the switch and blocks the gateway.
5. Repeat without changes. Verify that both templates remain unattached after creation.

### Check two source gateways

1. Select a switch with an EVPN role and two gateways with explicit router IDs.
2. Use `1,5,6,8` in the CLI. In the portal, select the corresponding topology, network, and routing components.
3. Use the same policy name on each gateway. Set one to accept and the other to reject.
4. Verify both actions, translated peers, policy prefixes, and original BFD multipliers.
5. Add `extra_routes` with `10.0.0.64/26` through `10.0.0.17` to the second simulated gateway.
6. Compare both gateways again. For a mapping to `172.20.1.0/24`, verify `172.20.1.64/26` through `172.20.1.17`.
7. Give each gateway the `users` network with subnet `10.0.0.0/24` and a different static interface address.
8. Verify that the two interfaces keep different host offsets. Change one device subnet to `10.0.0.0/25`.
9. Verify that the comparison stops before review.
5. Remove one policy definition. Verify that the preview stops instead of using the other definition.

### Check application services

1. Use the synthetic gateway with the `tools`, `office`, and `voice` services.
2. Select the switch and gateway with components `1,4,5,7`.
3. Use the pool `172.20.0.0/22` and protect `172.20.0.0/24`.
4. Verify the `tools` match `172.20.1.64/26` and the deny rule before the allow rule.
5. Check that the report omits unrelated services and offers no creation.
6. Add the translated `tools` service to the simulated lab. Verify `Lab service tools: matching.`
7. Add another lab service named `TOOLS`. Verify `Lab service tools: ambiguous.`
8. Remove `tools` from the simulated source organization. Verify that neither interface shows a partial plan.

### Check an organization policy link

Replace the first simulated gateway rule with a source policy link. Supply matching organization and site rules with different IDs across organizations.
Check the linked name and the order of both rules in each interface. Verify that the request contains only the lab ID for that rule.
Change the lab ID before confirmation. Verify that no request starts. Repeat the change after submission and check the saved unknown result.

### Check service controls

1. In both simulated organizations and site views, set `client_limit_down` to `0` on `tools`.
2. Set `sle_enabled` to `false` and `failover_policy` to `non_revertible` on `voice` in all four views.
3. Check these values in the CLI and portal reviews for both templates.
4. Before confirmation, remove the zero limit from both lab views. Verify that the worker submits neither template.
5. Restore the limit. Start a new review. Change only the lab failover value to `revertible` before confirmation.
6. Verify that the worker blocks creation again. Check that no request changes a service.

### Check inline rule options

Use a simulated category service with two subcategories in both organizations and both site views.
Select `1,4,5,7`, then repeat with `1,3,4,5,7`. Check the order in the service section.
Check explicit `local_routing: false` and `appqoe.enabled: true` in the gateway settings.
Reverse the lab subcategories after review. Confirm that the worker blocks the first submission.

### Check the independent switch

First use matching services in both simulated organizations and sites with `1,3,4,5,7`.
Check both unattached bodies and the common address map. No site decision is available.
Change a service ID after the switch submission. Verify the switch success and the blocked gateway.
For the independent switch exercise, remove the simulated lab services.

1. Restore the complete simulated service list.
2. Select both device types and components `1,3,4,5,7` with the same pool.
3. Verify the gateway restriction and the separate switch offer.
4. Change one policy action before review. Verify that the earlier comparison no longer permits review.
5. Repeat the comparison. Review the switch with `lab-floor` and enter `CONFIRM`.
6. Verify one switch creation and no gateway or service submission.

### Check a site with profiles

1. Select `1,2,3,4,5,6,8` with one switch and two gateways. Choose the separate site and profile review.
2. Check the common map and all six targets. Cancel the first review.
3. Change a source template after the next review. Verify that no submission occurs.
4. Use unchanged evidence and exact `CONFIRM`. Verify each profile and both new site assignments.
5. Simulate an uncertain first submission. Check all six results after a restart.

### Check combined profiles

1. Select a switch and two gateways with a shared dual-stack network. Use `1,2,5,6,8`.
2. Compare all three translated networks. Check each host offset and the secondary router subnet.
3. Change one source address after review. Verify that the worker submits nothing.
4. Repeat the review with unchanged evidence. Confirm the three names and inspect the saved results after a restart.
5. Simulate a definite switch refusal and then a timeout in separate runs. Only the definite refusal permits both gateway requests.

### Check independent gateway profiles

1. Select a source fabric switch, two gateways, and components `1,5,6,8`.
2. Review the translated router IDs, peers, networks, and different actions for the same policy name.
3. Use `lab-edge` in the synthetic lab. Verify both suffixes before confirmation.
4. Check each saved result with `profile-result`. Verify that no assignment request occurred.
5. Repeat with a conflicting AP profile and a changed second router. Verify zero submissions.

### Check a new site

Repeat the test after a device comparison with components `1,3,4,5`. Check the underlay range in the final review.
Change the source underlay after the gateway submission. Verify two saved templates and no site request.
Remove the gateway selection. Verify that neither interface offers site creation.

1. Use synthetic MSP access. Select `new-site` or **Review new site and both templates**.
2. Verify the protected existing site, new site name, and both translated templates.
3. Confirm once. Check the two new template IDs in the new site request and independent detail.
4. Repeat with a changed lab directory. Verify no submission after the conflict.
5. Change the simulated site response. Verify that a new login reports the unknown result without another submission.

### Check switch routing terms

1. Supply a named `evpn` term and a final reject term on a test switch template.
2. Verify the order, translated prefix, and repeated AS numbers in the CLI and portal.
3. Reverse the source terms after review. Verify that the worker blocks submission.
4. Change a community only in the simulated destination response. Verify an unknown result.

### Check lab site assignments

During the synthetic detail GET, add the new template to the derived list only.
Check that the result stays unknown after a restart. For a switch, check that the gateway action stops.
Repeat with a new lab time server instead of a template assignment.

1. Add another synthetic lab site with an existing switch template.
2. Reverse the site order. Verify that the review remains valid.
3. Replace one site before confirmation. Verify that the worker sends no POST.
4. Assign the new switch template to another site in the simulated POST response.
5. Verify an unknown switch result, a skipped gateway, and a persistent reservation.

### Check shared source templates

1. Use synthetic source sites with a shared switch template and a separate gateway template.
2. Check both counts before confirmation. Check that the other site names and identifiers remain private.
3. Replace one direct site with another site before confirmation. Expect no submission.
4. Repeat the change for the gateway after switch creation. Expect only the switch to exist.

### Check DNS and NTP translation

Set the synthetic lab site time server to `172.20.1.123`. Check that the proposed users network moves to `172.20.2.0/24`.
Change the lab server after review. Verify that the worker blocks creation.

Use the synthetic users network and set `dns_servers` to `["10.0.0.53"]`.
Verify that the review shows `172.20.1.53` when the users network maps to `172.20.1.0/24`.
Check the order of the DNS suffixes and each explicit gateway override.
Replace the NTP address with an unresolved name. Verify that the worker refuses approval.

### Check a switch loopback pool

Set `evpn_auto_loopback_subnet` to `10.2.0.0/26` in the synthetic users instance.
With the users network and underlay, check for a separate loopback allocation at `172.20.3.0/26`.
Repeat with the users subnet as the loopback pool. Verify that the worker refuses review.

### Check a switch aggregate route

Add `10.0.0.128/25` under `aggregate_routes` in the synthetic users VRF. Set `discard` to false and `metric` to null.
Check for `172.20.1.128/25` with the same attributes. Change the preference after review. Verify that no submission occurs.

### Check organization EVPN pools

Move a synthetic switch interface and its network from the device into the member configuration.
Verify the same translated profile in both interfaces. Repeat with a topology override.
Change the origin after review. Verify that the worker sends no request to create a profile.
Add a lab override outside the automatic pools. Verify that the allocation avoids its subnet.
Remove `vs_instances` from the synthetic topology. Keep the selected interfaces and their organization network.
Check the switch and both router profiles in the CLI and portal. Remove the network and verify refusal before creation.
Give the first router a BGP network. Give the second router a different network in a policy term.
Verify both translated networks in the review. Verify that the first router retains its original policy.
Map two lab switches in reverse order. Review the infrastructure separately. Check that a dry run and lowercase confirmation make no submission.
Use identical direct uplinks on one pair. Reverse the direct role on the other pair. Verify `matching` and `different` against the correct lab IDs.
Change a port after review. Confirm that no submission occurs. Restore the original setting and request another review.
Give one source switch a member uplink and a topology downlink on the same port. Verify the two separate comparisons.
Change only an override description after review. Verify that the old approval cannot start generation.
Confirm with the synthetic transport. Check the lab MAC order, translated pools, peer direction, and Boolean false `overwrite`.
Simulate unexpected persistence. Verify an uncertain result after a new login and refusal of another build for the same site.

In the source topology, use pods `3,1` and a downlink of `10.1.0.5/31` in `10.1.0.0/24`.
Verify that the translated downlink retains offset 5 and mask 31. Check the pod order and an unmapped router ID.

Set a lab switch router ID to `172.20.1.9` outside the automatic ranges. Verify that neither interface allocates `172.20.1.0/24`.
Repeat with a lab site downlink. Change its host after review. Verify that the worker refuses the submission.

Use a synthetic lab organization topology with `172.20.1.0/24` as its underlay. Leave the lab site topology list empty.
With the example pool, verify that the users gateway moves to `172.20.2.9`.
Change the organization topology after review. Verify that the worker does not submit a request.

### Check template routing instances

Use the synthetic `users` network in the switch instance `users` and the gateway instance `blue`.
For the switch default route, use `10.0.0.9` as the next hop.
Check that the review preserves `0.0.0.0/0` and shows `172.20.1.9` with the example map.
Change the source membership after review. Verify that the worker blocks submission.
Repeat with an altered destination detail after submission. Verify an unknown result and no second submission.

### Check a selected switch interface

1. Use the synthetic `users` network on VLAN 40 and the static switch address `10.0.0.17`.
2. Select components `1,2,3,5` with pool `172.20.0.0/22` and protected range `172.20.0.0/24`.
3. Verify that the report shows `172.20.1.17` and retains the explicit anycast setting.
4. Verify that the switch template body omits the device address.
5. Change the synthetic anycast setting after review. Verify that the worker sends no creation request.

### Check a refused review

Use a synthetic source switch with a dynamic port profile. Compare the switch template in both interfaces.
Verify that each message identifies `port_usages` without the profile name. The portal must return HTTP 422 without an approval form.
Start a valid review. Add a destination gateway template named `LAB-Floor` to the test inventory.
Request a pair named `lab-floor`. Verify that the message identifies the gateway name conflict.
Submit the original reference to the synthetic worker. Expect a stale review and no creation request.
Repeat with two unrelated destination names that differ only in case. Do not expect a claim that `lab-floor` exists.

### Check a derived source

1. Set `networktemplate_id` to null in the synthetic source list and site detail.
2. Supply one derived record with all organization template settings.
3. Verify the derived-only label and zero direct sites in the review.
4. Change the assignment to direct without changing the template ID. Verify that confirmation cannot submit the old plan.
5. Remove one derived setting. Verify that the worker refuses a new derived-only review.

### Check a gateway DHCP relay

1. Use the dual-stack example with a local gateway network named `users`.
2. Set both relay modes to `relay`. Set `servers` to `["10.0.0.7"]` and `serversv6` to `["2001:db8:1::7"]`.
3. Set `enabled` to `true` and `server_id_override` to `false`.
4. Verify both translated addresses and the explicit false value before confirmation.
5. Omit `type` or specify an unmapped server. Verify refusal without a submission.

### Check a dual-stack review

1. Use source prefixes `10.0.0.0/24,2001:db8:1::/64`.
2. Use pools `172.20.0.0/22,fd00::/62` and protect `172.20.0.0/24,fd00::/64`.
3. Without other exclusions, verify `172.20.1.0/24` and `fd00:0:0:1::/64` in one review.
4. Remove the manual IPv6 protection. Verify refusal even when the lab reports IPv6 routes.
5. Restore both protections. Change a lab IPv6 server after review and verify zero submissions.

### Check switch DHCP snooping

1. In a test template with two local VLANs, set `dhcp_snooping` to `{"enabled":true,"all_networks":false,"networks":["voice","users"],"enable_ip_source_guard":false}`.
2. Verify the list order and the false flag in the CLI and portal reviews.
3. Replace `voice` with an unknown network. Verify that the worker refuses the review.
4. With valid settings, change an inherited lab flag after review. Verify that the worker submits nothing.
5. In a separate simulation, reverse the list only in the new template detail response.
6. Verify one submission and an unknown result after restart.

### Check switch port profiles

1. Use the synthetic switch template with `users` on VLAN 40 and `voice` on VLAN 60.
2. Add `{"desk":{"mode":"access","port_network":"users","voip_network":"voice"},"floor-link":{"mode":"trunk","networks":["voice","users"]}}` as `port_usages`.
3. Check the native and voice networks in the CLI and portal reviews.
4. Verify that the simulated destination retains the trunk order and translated subnet.
5. Change a source or inherited lab profile after review. Verify that the worker sends no POST.
6. Reverse the trunk list only in the simulated destination detail. Verify that the result remains unknown.

### Check gateway tenant addresses

1. Give the synthetic gateway network `10.0.0.0/24` a tenant named `printers` with `10.0.0.9` and `10.0.0.64/26`.
2. Map that network to `172.20.1.0/24` in both interfaces.
3. Verify `172.20.1.9` and `172.20.1.64/26` in that order.
4. Change the source address order after review. Verify that the worker sends no request.
5. Repeat with a policy that names `printers`. Verify the comparison without a gateway creation offer.
6. Give the custom service a TCP rule for `8080,8443` and a UDP rule for `5000-5010`.
7. Change only the lab UDP ports. Verify the `different` result without exposing the lab ports.
8. Select two gateways with the same tenant name but different static interface network matches.
9. Check each profile separately. Reverse the second gateway match list after review. Verify that neither profile reaches Mist.
10. Supply the tenant on the organization network only. Check both translated profiles.
11. Add a conflicting explicit device map. Verify that the profile review stops.
12. Select `1,4,5,7` with matching translated lab services. Review the inline rules and the translated matches.
13. Replace a derived service ID before `CONFIRM`. Verify that the worker blocks creation.
14. Repeat with stable IDs. Verify one gateway template and no service or site change.
15. Change a service after submission. Verify an unknown result and a reserved name after a new login.

### Check static gateway interfaces

Use both static families on `users` for each source router. Give the routers distinct hosts and one secondary IPv4 address each.
Supply a protected prefix and a lab pool for each family. Compare both translated hosts in each profile before confirmation.
Change only the second IPv6 host before confirmation. Verify that the worker submits neither profile.

1. Use a synthetic standalone gateway template with network `users` and subnet `10.0.0.0/24`.
2. Set `ip_configs.users` to `{"type":"static","ip":"10.0.0.7","netmask":"/24","secondary_ips":["10.2.0.17/26","10.0.0.8/24"]}`.
3. Use `auto` with pool `172.20.0.0/22` and protection `172.20.0.0/24`. Verify `172.20.1.7` and the ordered list `["172.20.2.17/26","172.20.1.8/24"]`.
4. Change the source host after review. Verify that the worker sends no POST.
5. In a new simulated run, change the host in the destination response after submission.
6. Verify that the saved result remains unknown after a restart.

### Check lab management exclusions

1. In the synthetic lab, configure `172.20.1.77/24` on the out-of-band switch interface.
2. Select the pool `172.20.0.0/22` and protect `172.20.0.0/24`.
3. Check that the report counts one management prefix and omits the device address.
4. Check the translated gateway `172.20.2.9` and underlay `172.20.3.0/24`.
5. Continue to the template review. Check that the router ID is `172.20.2.2`.
6. Change a management subnet outside the pool before simulated confirmation. Verify that the worker sends no POST.
7. Repeat with the change after the simulated POST. Verify one submission and an unknown result.

### Check recovery after an interrupted switch request

Run `python -m pytest tests/integration/campus_clone/resources/test_switch_staging.py` with the project environment.
The tests use temporary SQLite files and simulated Mist responses. On Windows, the tests supply a private access report.
Check actual Windows access separately with the repair in #5274. Without verified access, the worker must refuse submission.
Confirm that only one worker reserves the same name. Restart the worker after an interrupted POST.
Check that the original operator sees `unknown` and that a second operator cannot read that result.
Check that a different template name remains available. Do not remove an unresolved record to permit another attempt.

### Check a private portal review

Run `python -m pytest tests/e2e/web_portal/test_campus_clone.py`.
Use the simulated SDK transport. Verify the scope, settings, exclusions, and warning in Chromium.
Cancel the first review with `CONFIRM` in the input. Confirm a second review and verify one destination request.
Check that a new login, a different reference, a duplicate field, and a second submission cannot create another template.

### Check a paired review

Use `pair` in menu 310 or select **Review both templates** in Operations.
In the simulated organization, use `lab-floor`, `auto`, pool `172.20.0.0/22`, and protection `172.20.0.0/24`.
Verify that both templates use `172.20.1.0/24` and that the router ID is `172.20.1.2`.
Cancel once. Start a new review and type `CONFIRM` only in the simulated environment.
Check both results with `result` and `gateway-result`. Repeat the checks after a new login.
Simulate a lost switch response. Verify that no gateway request follows and that the switch reservation remains.
Start a new login for each result. Verify that the gateway result says `skipped`.
Check the switch result with and without a matching destination template. Both results must remain `unknown`.
Revoke administrator access during the detail read. Verify that the worker returns no settings or observation.

### Check independent switch profiles

Use both static families on one VLAN. Supply a protected prefix and a lab pool for each family.
Verify both host offsets. Change only the IPv6 address after review. Verify that the worker sends no profile.

Select only switches with additional static interfaces. Select components `1,2,5` and enter the lab pool and protected ranges.
Check each VLAN, host offset, and source switch before confirmation. Confirm only in the synthetic test.
Change the first stored profile before the next submission. Verify that the next action stops.
Use `profile-result` with each full name. Verify that no assignment request occurred.

### Check the device map

1. Use two source switches in one topology and two lab switches with the same model.
2. Enter `map` in the CLI or read both device lists in Operations.
3. Enter `2:1,1:2`. Check that a source link from 1 to 2 points from lab 2 to lab 1.
4. Repeat with a missing lab MAC or an existing organization membership. Verify that no report appears.
5. Check that neither interface requests confirmation or sends a Mist POST.

### Continue from a device comparison

Use the simulated sites with `devices`. Select the switch and gateway. Select components `1,3,4,5`.
Use the pool and protection from the paired review. Verify one shared user range and underlay `172.20.2.0/24`.
Enter `lab-floor`. Verify that both templates keep the original allocation. Cancel the review.
In Operations, change one template after the preview. Verify that the portal refuses the review without a submission.
Repeat without a pool. Verify that the comparison shows identifiers without a creation button.
