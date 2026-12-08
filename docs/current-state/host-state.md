# State That Is Not In Git

Everything in this repo is reconciled by Flux. This page is the inventory of
everything that **is not** — the settings that live on a node, in a UniFi
controller, or in a cloud account, which no reconcile will restore.

It exists because that set has grown, it is scattered across four runbooks and
a script, and every item in it fails **silently**. Nothing alerts when the
kubelet resolver config is missing; you find out when pods cannot resolve
anything, months later, during unrelated work.

**Rule of thumb:** if a rebuild would not recreate it, it belongs on this page.
When you add host-level configuration, add it here in the same PR.

---

## Per node

Set by `scripts/set-node-identity.sh` (idempotent — re-running converges):

| What | Where | Why |
|---|---|---|
| Static hostname | `hostnamectl` | K3s takes its node name from it. Must be the FQDN — see [naming convention](naming-convention.md). |
| Host mapping | `/etc/hosts` | Regenerated wholesale, `127.0.1.1` → FQDN. |
| cloud-init disabled | `/etc/cloud/cloud-init.disabled` | `update_etc_hosts` is `PER_ALWAYS` and rebuilds `/etc/hosts` from the *seed's* hostname every boot, silently reverting the rename. |
| Kubelet resolver | `/etc/rancher/k3s/resolv.conf` | The host's resolvers minus the `search` line. |
| Kubelet arg | `kubelet-arg: resolv-conf=…` in `/etc/rancher/k3s/config.yaml` | Without this, `/etc/rancher/k3s/resolv.conf` is inert. Stops pods inheriting the node's search domain, which otherwise breaks all external DNS in every pod — see [Trap 3](../runbooks/node-rename.md). |

Set by hand, per [Standing Up a New Headless Box](../runbooks/new-box-standup.md):

| What | Where | Why |
|---|---|---|
| Resolver list | `nmcli … ipv4.dns "<site-pihole-vip> 1.1.1.1 1.0.0.1"` | PiHole first, public fallback so Flux and `kubectl` can pull images when PiHole is down. **Not** `127.0.0.1` — PiHole is a MetalLB VIP, not `hostNetwork`. |
| DHCP override | `nmcli … ipv4.ignore-auto-dns yes` | Stops DHCP appending its own list on top. |
| Revoked sudo | `/etc/sudoers.d/90-cloud-init-users` | Cloud-init grants `NOPASSWD` for first login; it is meant to be removed. |
| Dotfiles | `~` | [dotfiles README](https://github.com/timgladwell/dotfiles#servers). |
| TRIM on a USB SSD | `/etc/udev/rules.d/10-usb-ssd-trim.rules` + `fstrim.timer` | Only for a box that boots from a USB-attached SSD — today Akron alone; every other node is on an SD card. The kernel leaves `provisioning_mode` at `full` for a USB bridge, so discard is a no-op and `fstrim` silently reclaims nothing without the rule. The rule is what makes `provisioning_mode=unmap` survive a reboot or a replug; `fstrim.timer` does the trimming. Akron's rule matches its Realtek RTL9210 bridge, USB ID `0bda:9210` — replacing the enclosure means updating it, and the SMART type in the next row. [Runbook](../runbooks/usb-trim.md). |
| Power-off guard | `systemctl mask poweroff.target halt.target` (symlinks to `/dev/null` in `/etc/systemd/system/`), `/usr/local/sbin/zerpzorp-power` | `shutdown`, `poweroff`, `halt` and `systemctl poweroff` fail, for root too, so a mistyped reboot can't leave a box off until someone at the site turns it on. Reboot is untouched. On every box, Lottage's Pi-hole included, though it isn't a K3s node: there it's installed the same way, by hand, and its reason never leaves the box, because Lottage has no collector. A deliberate reboot or power-off is `sudo zerpzorp-power reboot|poweroff "<reason>"`, copied from `host/power/`, which asks for the box's name, and for `SHUTDOWN` before a power-off. The reason reaches `zerpzorp_host_timestamp_seconds{event="shutdown_requested"}`. A power-off through the script masks `poweroff.target` again on disk before the box goes down, so it boots guarded. `systemctl unmask` removes the guard silently, and nothing reports it: `systemctl is-enabled poweroff.target` says `masked` while it is on. |
| Drive health (SMART) | `smartmontools` package (Akron has its `smartd` daemon off; optional), `/usr/local/lib/zerpzorp/disk-health/disk_health.py`, `/etc/systemd/system/zerpzorp-disk-health.{service,timer}` | Writes the boot drive's SMART health every 30 s for node-exporter (`zerpzorp_disk_*`, #702), from a sandboxed systemd unit rather than a privileged pod. Today Akron alone: `/dev/sda` behind its RTL9210 bridge, smartctl type `sntrealtek`. Copied from `host/disk-health/` by hand, so **a change there reaches the box only by reinstalling**. If it stops, `node_textfile_mtime_seconds` for `disk_health.prom` goes stale; if the file was never written, the series is absent (#620). [Runbook](../runbooks/disk-health.md). |

Set during k3s install, per [Bootstrapping a New Remote Site](../runbooks/bootstrap-new-remote-site.md):

| What | Where | Why |
|---|---|---|
| k3s install flags | `--disable traefik --disable servicelb`, `K3S_KUBECONFIG_MODE=644` | This repo deploys Traefik and MetalLB; the built-ins conflict. Without the kubeconfig mode, `kubectl` and `flux` fail as non-root. |
| cgroup flags | `cgroup_memory=1 cgroup_enable=memory` in `/boot/firmware/cmdline.txt` | Raspberry Pi OS does not enable the memory cgroup by default and k3s will not start without it. The firmware adds `cgroup_disable=memory` ahead of `cmdline.txt`, so `/proc/cmdline` carries both and the later enable flags win. That pair is expected: there is nothing in `cmdline.txt` to remove. `grep -w memory /sys/fs/cgroup/cgroup.controllers` confirms the controller is on (#353). |
| PSI | `psi=1` in `/boot/firmware/cmdline.txt`, after the cgroup flags | The Raspberry Pi kernel builds in pressure stall information but leaves it off (`CONFIG_PSI_DEFAULT_DISABLED=y`). Without the flag `/proc/pressure` and the per-cgroup `*.pressure` files don't exist, so node-exporter's `pressure` collector fails (`node_scrape_collector_success{collector="pressure"}` is 0) and the kubelet exports no `container_pressure_*`. Nothing else notices. `ls /proc/pressure` lists `cpu io memory` when it is on. At Akron it and a kernel update, applied in the same reboot, together cost no measurable CPU (#381). |
| inotify instances | `fs.inotify.max_user_instances = 1024` in `/etc/sysctl.d/90-inotify.conf` | Kernel default is 128, and the limit is per **UID** — k3s-server (~54 on its own), systemd and every containerd-shim share root's pool. Exhaustion makes whichever process starts next fail to create a watcher, so the symptom surfaces far from the cause: at Akron it left MetalLB's webhook unable to serve, which failed every Flux reconcile touching a MetalLB CR. See #160. |

### Akron only

`/etc/rancher/k3s/config.yaml` also carries `kube-controller-manager-arg` and
`kube-scheduler-arg` set to `bind-address=0.0.0.0`, added so kube-prometheus-stack
could scrape those components over the node IP.

**These are vestigial.** PR #51 disabled both scrapers — on K3s these components
are embedded in the server binary and expose ~51K samples per scrape, of which
~724 series survive relabeling. The args are harmless but no longer serve
anything, and Eastbank does not have them. Do not copy them to a new node.

**Persistent journal.** `/etc/systemd/journald.conf.d/90-zerpzorp-persistent.conf`,
copied from `host/journald/`, sets `Storage=persistent` and caps it at
`SystemMaxUse=500M`. Without it, Akron is volatile like every other node: the
journal lives in RAM at `/run/log/journal`, and whatever wasn't shipped to Loki
when the box goes down is lost (#848). `journalctl --list-boots` lists more
than one boot when it is on. Install, once the collector reads
`/var/log/journal` (`base/collector/node-log-reader.alloy`):

```bash
sudo install -D -m 0644 90-zerpzorp-persistent.conf /etc/systemd/journald.conf.d/90-zerpzorp-persistent.conf
systemd-analyze cat-config systemd/journald.conf   # this file listed last
sudo systemctl restart systemd-journald
sudo journalctl --flush                            # moves /run's entries to /var
```

Eastbank stays volatile so its SD card takes no continuous write stream.

### Eastbank only

`/etc/rancher/k3s/config.yaml` adds `image-gc-high-threshold=75` and
`image-gc-low-threshold=70` to `kubelet-arg`, alongside `resolv-conf`.

The kubelet's defaults are 85 and 80, and nothing else removes old images, so
every past version of every image stays on disk until the filesystem reaches
85%. On a 29G SD card that left under 5G free. At 75/70, GC starts at about
7.7G free and stops at about 9.2G, which still keeps recent versions for a
rollback. Without these lines the node runs on the defaults again, and nothing
reports it. Akron's 251G disk doesn't need them.

Prefer this to pruning by hand: `crictl rmi --prune` also removes the pod
sandbox image (`rancher/mirrored-pause`), because no listed container uses it,
and every new pod then has to pull it from Docker Hub first.

---

## In-cluster, but not in git

Created once at bootstrap and never reconciled. A cluster rebuild needs both
before Flux can do anything useful.

| What | How | Notes |
|---|---|---|
| `sops-age` Secret in `flux-system` | `scripts/configure-flux-sops.sh`, or `kubectl create secret generic` | The site's age private key. Without it every Kustomization with `decryption:` fails. |
| `flux-system` Secret | `flux bootstrap --token-auth` | Holds the GitHub PAT. Rotation: [runbook](../runbooks/github-pat-rotation.md). |

---

## Off-cluster

| What | Where | Notes |
|---|---|---|
| Node address | UniFi, the node's client entry (fixed IP), per console | Each node takes its `10.x.1.3` address (`NODE_IP`) from its UDR by DHCP, as a reservation there. The node holds no static address, so it **loses its address whenever its UDR reboots**, and every API-leasing controller at the site restarts ([Rebooting or Upgrading a UniFi Console](../runbooks/unifi-console-reboots.md), #570). Changing the reservation means changing `NODE_IP` in that site's `cluster-vars.yaml` too. |
| Automatic updates | UniFi, per device | **Off for every UniFi device** (UDRs, switches, access points, cameras) at every site (Tim, 2026-11-05). Every firmware and UniFi OS update is started by hand, so a console reboot is never a surprise from the vendor ([Rebooting or Upgrading a UniFi Console](../runbooks/unifi-console-reboots.md)). |
| DHCP DNS servers | UniFi, per network | All VLANs hand out the site PiHole only. The public fallback is per-node static config, deliberately — see [Why the resolver fallback is not in DHCP](#why-the-resolver-fallback-is-not-in-dhcp). |
| DHCP search domain | UniFi, per network | Set to `<site>.internal.zerpzorp.com`, which resolves for real since #233. Single-label lookups on those VLANs land on the site's Traefik via the `${SITE_DOMAIN}` wildcard — but **only usefully for `ssh` / `ping` / `dig`**, never a browser: TLS validates the single label as typed, and no certificate can cover it. See [naming convention](naming-convention.md). This covers DHCP clients on those VLANs only; VPN clients are the *VPN client search domain* row. |
| VPN client search domain | Each VPN client's own WireGuard config | **Per device, not estate state.** A `DNS =` line carrying `akron.internal.zerpzorp.com` alongside the resolver. The tunnel hands out `10.6.1.53` on its own; the search domain is not pushed, so every client that has not been edited by hand lacks it. Set on one laptop today — do not read a single-label name working there as evidence it works anywhere else. Configuring it server-side on the console would push it to every client and make this row unnecessary; nobody has. |
| Syslog targets | UniFi → Settings → Cybersecure → Traffic Logging, and Settings → System Logging, per console | Every console sends to **`syslog.internal.zerpzorp.com`**, which its own A records ([UDR DNS records](#off-cluster)) resolve to a site's syslog address (`METALLB_SYSLOG_IP`, `10.x.1.81`): Akron's to `10.6.1.81` and Eastbank's to `10.4.1.81`, on ports `1514` and `1515`. Lottage has no collector, so its console's records resolve to Eastbank's `10.4.1.81`, and it sends to the relayed ports `1516` and `1517` there, the nearer site: about 2 hours' drive and 25 ms ping, against 8 hours and 50 ms to Akron (Tim, 2026-10-29). Akron's `10.6.1.81` serves the same ports, so moving Lottage there, if Eastbank is down, is a change to Lottage's A records alone ([below](#unifi-syslog-which-setting-sends-which-format)). **UDP only:** the dialog has no protocol choice and rejects a scheme such as `https://` in the address (checked 2026-10-29), so the hop to the collector can't use TCP or TLS. **A name that doesn't resolve fails silently on the logs:** syslog-ng logs `Error resolving hostname with getaddrinfo()` on the console and retries every 60 s, and nothing reaches Loki. *Send Test Event* shows an error toast. After fixing a record, restart syslog-ng or wait for the console's next restart; it may not re-resolve on its own (*hypothesis*, #316). |
| OBi100 syslog target | The OBi100's web UI, its *Syslog* settings (Server, Port, Level) | Eastbank's OBi100 (seen at `10.4.30.135` on VLAN 30; whether that's a reservation isn't recorded) sends to **`syslog.internal.zerpzorp.com`, port `1518`**, level `7` (debug), as plain UDP. The receiver is `base/obihai-syslog`, stream `obihai-syslog`. The hostname resolves through the site's Pi-hole to its own syslog address (checked 2026-11-05), so a change of `METALLB_SYSLOG_IP` needs no change here. **A changed setting takes effect only after the OBi reboots**: before the first reboot, nothing arrived. |
| IDS/IPS mode and engine | UniFi → Settings → CyberSecure → Intrusion Prevention, per console | **Notify and Block** on all three UDRs, running Suricata 8.0.6. **Turning IDS/IPS off and back on brings it back in Notify (detection only)**, not the previous mode, with no warning. Check the mode after any off/on. Engine upgrades are offered by an "Update now" card in the same page. The UI enables it only below 80% memory utilization, measured as `1 − MemAvailable/MemTotal`. The automatic hourly attempt is stricter and was refused on every box for weeks, logged as `EVT_GW_UpgradeSuricata status:INSUFFICIENT_MEMORY`, so in practice the card is the only route. Suricata 8 holds noticeably more RAM than 6 did on these 2 GB boxes. Measurements and the upgrade procedure are in #412. |
| UDR DNS records | UniFi → Policy Table → DNS Records | Per-console A records and Forward Domain rules. **Syslog records (2026-10-29):** Akron has `syslog.internal.zerpzorp.com` and `syslog.akron.internal.zerpzorp.com` → `10.6.1.81`. Eastbank and Lottage each have `syslog.internal.zerpzorp.com` and `syslog.eastbank.internal.zerpzorp.com` → `10.4.1.81`. They duplicate what PiHole answers (`base/dns/dnsmasq-base.conf`), so **changing a `METALLB_SYSLOG_IP` means editing these records too**, or that console's syslog stops. **The console doesn't resolve through PiHole** (measured 2026-10-29, #316): its resolver is `127.0.0.1`, which answered NODATA for an internal name until an A record existed here. `syslog.homelab.home.arpa` stopped resolving somewhere around #303, and was attributed to it — but that window held several manual changes and the checks either side were hours apart, so even "PiHole was in the answer path" is inference, not measurement. A record here is answered authoritatively by the console's resolver (`aa`, measured 2026-10-29). Any other internal name doesn't resolve on the device. Nothing in the repo reconciles this table; syncing it from git is #316. |
| UniFi read-only user | Each controller | Consumed by Unpoller (via SOPS) and NetworkOptimizer (via its own UI). |
| Cloudflare zone, CAA, API tokens | Cloudflare + 1Password | `acme-akron` / `acme-eastbank`. CAA restricting to Let's Encrypt sits on `internal`, not the apex — Cloudflare's own five-CA set at the apex must stay for Universal SSL. |
| DNS probe record | Cloudflare, `zerpzorp.com` zone | `dns-query.zerpzorp.com`, A `192.0.2.1` (a documentation address, never routed), **TTL 60 s**, DNS only, not proxied (Tim, 2026-12-03). Each site's collector asks its Pi-hole for it to test the upstream path, and 1.1.1.1 as a gate (`base/collector/collector.alloy`). The probe runs every 30 s, well inside the TTL, so Pi-hole's background refresh keeps the entry fresh enough that about one probe in three gets an answer with TTL > 0 (measured, #790), and the alert needs one in 2 minutes. **A TTL at or below the probe interval** makes every answer stale, and `DnsQueriesFailing` fires at every site. A longer TTL delays the alert by up to that long, since the entry has to expire before the failed refresh shows. **A deleted or changed record makes every site's probe fail together**, which reads as `DnsQueriesFailing` at every site at once. |
| UDR web UI certificate | UniFi → Settings → Control Plane → Console | Let's Encrypt for `udr.<site>.internal.zerpzorp.com`, issued and renewed by UniFi itself over DNS-01. One `unifi-<site>-udr` Cloudflare token per console, pasted into the UI, and the certificate has to be **activated** after issuing. Renewal fails silently if the token is revoked, and nothing scrapes the console's certificate. Reissue: [runbook](../runbooks/unifi-tls.md). |
| GitHub repository settings and rulesets | GitHub → the repository's Settings | The `main` and `stable` rulesets, with no bypass actor; what each is for, and why there is no bypass, is [ADR 0002](../adr/0002-rollout-across-sites.md). *Automatically delete head branches* is on, so a push to a merged PR's branch starts a new branch instead of adding commits to a PR that will never merge them. Nothing reconciles any of this; a ruleset disabled to repair `stable` (#294) stays disabled until someone re-enables it. |
| Grafana `claude-code` service account | Grafana UI → its PVC | Viewer-scoped, read-only query access for Claude Code. Its token is in 1Password (`op://homelab/Grafana MCP/credential`), read at server start by the dotfiles launcher. Lost with the Grafana PVC; symptom is queries failing 401. Reissue: [runbook](../runbooks/grafana-query-access.md). |
| Grafana `zerpzorp-landing-page` service account | Grafana UI → its PVC | Viewer-scoped. Its tokens let each site's landing page read the internet history from Akron's Prometheus (`base/landing/app.py`, `GRAFANA_URL`). One token per site, named `sa-1-zerpzorp-landing-page-<site>` (`-akron`, `-eastbank`), so one site's can be revoked alone. Each is in `sites/<site>/apps/landing-grafana-secret.sops.yaml`, key `token`. Created like `claude-code` above (that runbook's step 1). Lost with the Grafana PVC; the symptom is the page's *Internet over time* panel saying Grafana refused the request (401), and nothing alerts. A missing Secret is not an error: the panel says history is not set up. |
| Dead-man's switch check | healthchecks.io, a free-tier account (login in 1Password), check `zerpzorp-akron-alerting-path` | Named for what it watches: it goes quiet if Prometheus, Alertmanager, Akron or Akron's WAN is down. Alertmanager's `healthchecks` receiver pings the check about every 2 minutes while `Watchdog` fires (`sites/akron/monitoring/kube-prometheus-stack.yaml` says why not every minute). The check's **period is 2 minutes and its grace 10 minutes**, so healthchecks.io notifies about 12 minutes after the last ping. Its only integration is **Slack**, the one push channel (ADR 0007), posting to `#all-zerpzorp` in the `zerpzorp` workspace. The ping URL is the UUID form (`https://hc-ping.com/<uuid>`), not the slug form, and is the check's only credential, in `sites/akron/monitoring/alertmanager-healthchecks-secret.sops.yaml`; a new check means a new URL there. The account also **emails Tim hourly while any check is down** (account setting, Tim, 2026-11-06), as a reminder beside the one-off Slack post. Nothing reconciles the account or the check (#628). **What's seen when a hop fails:** a failed ping from Alertmanager is logged (`Notify for alerts failed`), counted in `alertmanager_notifications_failed_total{integration="webhook"}` and alerted by the chart's `AlertmanagerFailedToSendAlerts`; the check also goes down, so healthchecks.io notifies too. healthchecks.io failing to post to Slack is invisible to the estate; while a check is down, the hourly email is the second channel. A paused or deleted check is silent everywhere: the estate looks healthy and the switch is gone. |
| Slack delivery check | healthchecks.io, the same account, check `zerpzorp-akron-slack-delivery` | Goes down when Alertmanager fails to send to Slack: the chart's `AlertmanagerFailedToSendAlerts{integration="slack"}` is routed to Alertmanager's `healthchecks-slack-delivery` receiver, which posts the alert to this check (ADR 0007). **Notifies by Slack and email.** Its Slack post goes through healthchecks.io's own integration, not Alertmanager's webhook, so a revoked webhook doesn't stop it; if Slack itself is down, the email still arrives. **Filtering Rules:** *Only POST*; *Request body of HTTP requests* on; **Success Keywords** `"status":"resolved"`, **Failure Keywords** `"status":"firing"`, no start keywords; *If no keywords match*: **classify as failure**, since every Alertmanager post has a top-level status and an unmatched one means its body format changed or something else is posting. Keywords are case-sensitive and the quotes are part of them. It isn't a heartbeat, so its **period and grace are 365 days each** (the form's longest). So it goes late, a false alert, about **2 years after the last post** if Slack never fails in that time; re-running the deploy test in PR #818 resets it. A new check doesn't count down until its first ping. The ping URL is the UUID form with no `/fail` suffix, in `sites/akron/monitoring/alertmanager-healthchecks-secret.sops.yaml` under `slack-delivery-url`. Nothing reconciles it (#628). A paused or deleted check, or a misspelt keyword, is silent everywhere. |
| Slack workspace | Slack, workspace `zerpzorp` (login in 1Password), channel `#all-zerpzorp` | The one push channel (ADR 0007). Alerts go to the workspace's default channel, which Slack doesn't allow to be deleted (Tim, 2026-11-06). healthchecks.io's integration posts here, and so does Alertmanager's `slack` receiver, through an **incoming webhook** created in Slack for that channel. The webhook's URL is its only credential, in `sites/akron/monitoring/alertmanager-slack-secret.sops.yaml`; a new webhook means a new URL there. Nothing reconciles the workspace or its integrations. A removed webhook makes Alertmanager's sends fail, which is logged and counted in `alertmanager_notifications_failed_total{integration="slack"}`, but nothing notifies (#630). A removed healthchecks.io integration fails silently. |
| abuse.ch account and auth key | auth.abuse.ch (login and key in 1Password) | One key per registered user, with **no expiry**, used by both sites to download the URLhaus and ThreatFox blocklists. The key is in `base/pihole-sync/abusech-secret.sops.yaml`, and the URLs are in `pihole-config.yaml` beside it. **A revoked key fails silently:** Pi-hole keeps the last copy it downloaded, so the lists go stale with a non-zero count, shown only as unavailable in Pi-hole's list page, and nothing alerts (#620). Changing it means editing the Secret, promoting it, and deleting the `pihole-sync` Job at each site (or waiting for its 7-day TTL), since a changed Secret does not re-run the Job. |
| NetworkOptimizer UniFi credentials | Its web UI → SQLite on its PVC | **The only application state that no rebuild can restore.** Anything replacing that volume means re-entering them. |
| Lottage's Pi-hole | Bare metal at `10.2.1.2` (UDR `10.2.1.1`), hand-managed; `/etc/pihole/pihole.toml` and `/etc/dnsmasq.d/site.conf` copied by hand from `host/lottage-pihole/` | Lottage has no K3s cluster here, so nothing syncs it (#392), and **a change in `host/lottage-pihole/` reaches the box only by running its `deploy.sh`**, which copies both files, tests `site.conf` (restoring the live copy if it fails) and restarts FTL. `pihole.toml` mirrors the `FTLCONF_*` settings in `base/dns/pihole-deployment.yaml`, has `misc.readOnly` set so the UI can't drift it, and has no admin password. `site.conf` holds literal IPs from `clusters/common/network-vars.yaml`, so update it by hand when those change. Drop-ins go in `/etc/dnsmasq.d/`, **not** `/etc/pihole/dnsmasq.d/` (a file there fails silently: queries forward upstream). Restart with `sudo systemctl restart pihole-FTL`; `pihole restartdns` does not exist on this install, and `pihole reloaddns` only flushes the cache, rereading no config. Verify with `dig <name> @10.2.1.2`, never through the UDR, which is not a Pi-hole client. |

### UniFi syslog: which setting sends which format

Two UniFi settings send syslog, each to its own port because they send
different formats. The receiver is `base/unifi-syslog`, on each site's syslog
address:

| UniFi setting | Sends | Port | Relayed port | Loki stream |
|---|---|---|---|---|
| Settings → Cybersecure → Traffic Logging | Plain RFC 3164 syslog with a `<PRI>` header: device system logs (`systemd`, `dbus-daemon`, `ubios-udapi-server`, `earlyoom`) | UDP `1514` | UDP `1516` | `{job="unifi-os-log"}`, `{job="unifi-siem"}` before #515 |
| Settings → System Logging (`/network/default/integrations`) | CEF (`CEF:0\|Ubiquiti\|UniFi OS\|…`) with **no** `<PRI>` header: admin activity, config changes, detections | UDP `1515` | UDP `1517` | `{job="unifi-events"}`, `{job="unifi-cef"}` before #515 |

The relayed ports stamp `site` with `RELAYED_SITE_NAME` (Lottage) instead of
the receiving site, for the console that has no collector of its own. APs and
switches follow the console's setting and send from their own address. APs
send a hostname, so `host` is their device name. A USW-Flex-Mini sends no
syslog header at all (`USW-Flex-Mini <MAC>,<model>-<version>: …`), so its lines
are `unparsed="true"` and its `host` is its address.

**The names are the reverse of what they sound like** — *Cybersecure* sends
plain system syslog and *System Logging* sends CEF (measured 2026-08-27).
The receiver takes every line raw, so a missing `<PRI>` header costs nothing.
A strict RFC 3164 receiver drops CEF silently: UDP has no handshake to fail and
no retry. Both settings offer overlapping categories (Devices, Critical, Admin
Activity, Updates, VPN, Firewall Default Policy), so the same event can arrive
twice in two formats; enable categories deliberately rather than everything in
both.

### Why the resolver fallback is not in DHCP

#173 originally proposed a two-entry DHCP list (`<pihole>, 1.1.1.1`) on the
server VLAN. That is not what was built, and the difference is deliberate:
**a DHCP-distributed resolver list cannot express priority.**

- **Only Linux treats the list as ordered.** macOS, iOS and Windows clients
  round-robin or race the servers they are given, so any client handed a public
  resolver alongside PiHole will sometimes use the public one — silently
  bypassing filtering.
- **Even for Linux boxes, DHCP does not guarantee which server registers as
  primary.** Ordering is not something the protocol lets you rely on, so a
  Linux-only segment would not make the DHCP approach safe either.

So the fallback lives in each node's NetworkManager config with
`ipv4.ignore-auto-dns yes`, where the order is explicit and the scope is exactly
the machines that need it — the ones that must keep resolving when PiHole is
down in order to fix PiHole. Every client, on every VLAN, gets PiHole alone.

The order holds for the node's own lookups only. Pods resolve through CoreDNS,
which reads the same list from `/etc/rancher/k3s/resolv.conf` and picks among
the servers at random. So the internal tree (`internal.zerpzorp.com`) is
pinned to the site's Pi-hole in `base/coredns-config/` (#842), and every
other name still uses all three.

---

## What survives what

| Event | Lost |
|---|---|
| Pod restart | Nothing here. |
| `kubectl delete pvc` | Application state on that volume (PiHole gravity, Prometheus/Loki history, NetworkOptimizer's UniFi credentials). |
| Node rename | Nothing here — NetworkManager profiles bind to the interface, not the hostname. See [Renaming the K3s Node](../runbooks/node-rename.md). |
| k3s reinstall | The secrets in [In-cluster, but not in git](#in-cluster-but-not-in-git). Host files survive. |
| **Reflash** | **Everything in "Per node".** This is what [new-box-standup](../runbooks/new-box-standup.md) exists to rebuild. |

## Container logs are not state, and not durable either

Worth knowing because it changes how you debug. Every site runs the
`node-log-reader` DaemonSet, which ships pod logs and the node's journal
through the site's collector to Akron's Loki, so Loki is the durable copy.

On the node itself, a pod's logs die with the pod. `kubectl logs --previous`
reaches exactly one generation back, and a crashlooping pod destroys its own
evidence. What Loki has is best effort (ADR 0003): lines written while the
reader or the collector is restarting can be missed. Query Loki first, and
capture with `kubectl logs -f` while it happens when a line must not be lost.
The first generated NetworkOptimizer admin password became unrecoverable
during #230, when nothing at Eastbank shipped pod logs.
