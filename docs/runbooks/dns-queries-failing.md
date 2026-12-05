# Resolving DnsQueriesFailing

`DnsQueriesFailing` means a site's DNS isn't answering for its clients. It comes
from the probes each site's collector runs against its own Pi-hole
(`base/collector/`), and the alert is in
`sites/akron/monitoring-config/prometheus-rules/dns.yaml`. Its `probe` label
says which symptom:

| `probe` | Symptom | Clients see |
|---|---|---|
| `local_name` | Pi-hole doesn't answer, or answers wrongly, for a name its own config holds (`dns-query.<site>.internal.zerpzorp.com`, from the site wildcard) | Nothing resolves if Pi-hole is down; if only the config is broken, `*.internal` names fail |
| `public_name` | Pi-hole can't resolve `dns-query.zerpzorp.com` from upstream (no answer, or only its expired cache, TTL 0), while 1.1.1.1 answers it directly | Internal names work. Public names seen in the last hour keep resolving from Pi-hole's stale cache; new ones fail |

A Pi-hole outage fires both, in one Slack message.

Pi-hole serves expired cache entries for up to an hour while its upstream is
down (`dns.cache.optimizer`), marking them TTL 0. A `dig` through Pi-hole that
returns an answer with TTL 0 and `EDE: 3 (Stale Answer)` is that cache, not a
working upstream.

The chain is client → Pi-hole (`pihole-dns` Service, MetalLB `METALLB_PIHOLE_IP`
port 53) → Unbound (`unbound` Service, fixed ClusterIP `10.43.0.53` port 5335)
→ the internet. Everything is in the `dns` namespace.

**This machine may not resolve while it fires**, if it uses the failing site's
Pi-hole. `kubectl` reaches the API server by address, so it still works; Grafana
by name may not. Each node has a static public fallback resolver
([host-state](../current-state/host-state.md#why-the-resolver-fallback-is-not-in-dhcp)).

## Pre-checks

1. **The site's results are arriving.** If `SiteQuiet` is firing for the same
   site too, start with [Recovering a Quiet Site](forwarding-path-recovery.md):
   a `DnsQueriesFailing` that resolves when the site goes quiet is the probes'
   results stopping, not DNS recovering.
2. **Read the probes**, in Grafana, for the site in the alert:

   ```promql
   max_over_time(probe_success{job="dns-probe", site="<site>"}[2m])
   ```

   `local_name` 0 is the Pi-hole path; `public_name` 0 with `internet` 1 is the
   upstream path. `internet` 0 alone is the WAN, and alerts nothing. Read it
   over 2 minutes, as the alert does: a healthy Pi-hole's `public_name` is 0
   for about two probes in three, because answers around each expiry carry
   TTL 0.
3. **Was anything just changed?** A Flux reconcile of `base/dns/`, a Pi-hole or
   Unbound image bump, or a site.conf edit is the first suspect. Compare the
   alert's start with recent merges and promotions.

## Steps

### `local_name`: Pi-hole

1. Is it running and ready?

   ```bash
   kubectl -n dns get pods -o wide
   kubectl -n dns describe pod -l app=pihole | tail -20
   kubectl -n dns logs deploy/pihole --tail=50
   ```

2. Does it have its LoadBalancer address, and is MetalLB announcing it?

   ```bash
   kubectl -n dns get svc pihole-dns
   kubectl -n metallb-system logs -l app.kubernetes.io/component=speaker --tail=30
   ```

   `EXTERNAL-IP` must be the site's `METALLB_PIHOLE_IP`. `<pending>` is
   MetalLB, not Pi-hole.

3. Ask it the probe's name from inside the pod, which skips MetalLB:

   ```bash
   kubectl -n dns exec deploy/pihole -- dig +short @127.0.0.1 dns-query.<site>.internal.zerpzorp.com
   ```

   The site's Traefik address back means Pi-hole and its config are fine, and
   the fault is between the collector and the Service (MetalLB, or the node's
   network). No answer, or an answer from upstream, means the dnsmasq config
   didn't load: check the `pihole-dnsmasq` ConfigMap and Pi-hole's log for
   dnsmasq errors.

4. Fix what it shows. A pod that is stuck rather than misconfigured is
   restarted with `kubectl -n dns rollout restart deploy/pihole`; that is a
   short outage of its own.

### `public_name`: Unbound and the path to it

1. Is Unbound running and ready?

   ```bash
   kubectl -n dns get pods -l app=unbound
   kubectl -n dns logs deploy/unbound -c unbound --tail=50
   ```

2. Ask Unbound directly, from the Pi-hole pod, which is the hop Pi-hole uses:

   ```bash
   kubectl -n dns exec deploy/pihole -- dig +short @10.43.0.53 -p 5335 dns-query.zerpzorp.com
   ```

   - `192.0.2.1` back: Unbound works, so Pi-hole isn't using it. Check
     `FTLCONF_dns_upstreams` in `base/dns/pihole-deployment.yaml` and Pi-hole's
     log.
   - A timeout: Unbound isn't reachable or isn't answering. Check the `unbound`
     Service still has `10.43.0.53` and an endpoint
     (`kubectl -n dns get endpoints unbound`).
   - `SERVFAIL`: Unbound can't resolve upstream. Its log says why; DNSSEC
     failures and a wrong clock are the usual causes.

3. Fix what it shows. A stuck Unbound is restarted with
   `kubectl -n dns rollout restart deploy/unbound`. Pi-hole keeps answering
   from its cache meanwhile.

**Every site firing `public_name` at once** points at the probe's own record,
`dns-query.zerpzorp.com` in Cloudflare
([host-state](../current-state/host-state.md)), not at any one site's DNS.
Check it with `dig @1.1.1.1 dns-query.zerpzorp.com`; it must be `192.0.2.1`.
`internet` failing too at every site would mean the same.

## Post-checks

1. All three probes are 1 again for the site (pre-check 2's query).
2. Slack shows `[RESOLVED]` for the alert within about 5 minutes.
3. A client at the site resolves both an internal and a public name.
