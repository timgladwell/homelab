# Adding an Alert

From a signal that should page the operator to an alert that has reached Slack,
been resolved, and been seen to do both. What earns an alert and how it reads
is [ADR 0006](../adr/0006-how-observability-is-used.md); how it reaches the
operator is [ADR 0007](../adr/0007-how-alerts-reach-the-operator.md). This
runbook is the procedure between them.

An alert ships in one PR: the rule, its tests, its runbook, and its Slack route.

## Pre-checks

1. **It earns an alert.** It is one of ADR 0006's three kinds (a service level,
   exhaustion, a behaviour change) and the operator has something to do when it
   fires. Otherwise it is a dashboard panel. Gaps waiting for a rule are queued
   in #620 (alerting gaps found by incidents).
2. **The signal is present, or absent, the way the rule needs.**
   - A failure that **arrives as data** (a probe result, an error count) carries
     its own `site`, so the rule needs no site list and a new site is covered
     without an edit (`dns.yaml`).
   - A failure that is **the data stopping** needs `absent_over_time`, one term
     per site, because over a regex it returns nothing while any site still
     matches, and drops `site` (`sites.yaml` carries the reasoning). A new site
     then edits the rule.
3. **The query is quiet on the healthy system.** Plot the expression over at
   least a week, at every site, in Grafana. Plot the raw series beneath it too: a
   signal that dips while healthy (a probe that fails one sample in three, a
   counter reset on restart) fires on its own unless the rule reads it over a
   window (`max_over_time`, `min_over_time`, `rate`).
4. **It is tested against the thing it watches, not a stand-in.** A probe trial
   against a public resolver can't show what a Pi-hole does, and a rule tested
   only on synthetic series can't either. Where the signal comes from a
   component's behaviour, observe that behaviour directly before relying on it
   (#790's stale-cache answers passed every synthetic check and fired on the
   healthy system).

## Steps

1. **Write the rule** in `sites/akron/monitoring-config/prometheus-rules/`,
   in the file for its domain. A new domain is a new `<domain>.yaml`
   PrometheusRule, listed in that layer's `kustomization.yaml`. Rules live only
   at Akron, the one site that stores data
   ([ADR 0003](../adr/0003-observability-storage-and-stack.md)). The layer has
   no Flux substitution, so `$` is safe in PromQL. Each rule carries, per ADR
   0006 (*Every alert is specific and actionable*):
   - **labels**: `severity`, and the series' own `site` plus whatever
     identifies the object. Don't aggregate them away;
   - **`summary`**: object, condition and value, in one line. It is the whole
     body of the Slack message;
   - **`description`**: the impact, and what happens if it's ignored;
   - **`runbook_url`**: the absolute `https://github.com/timgladwell/homelab/blob/main/docs/runbooks/<name>.md`.
     It is the Slack title's link;
   - **`for:`**, sized so a blip doesn't fire. Add `keep_firing_for:` if the
     condition can clear and return within minutes.

   Comment the rule with why it reads the signal the way it does, the way
   `dns.yaml` and `sites.yaml` do.
2. **Work out the time to Slack.** It has two parts, and only the first is
   chosen per alert:
   - **Deciding**, from the first sign of trouble to the alert firing: the
     delay before the signal shows the failure (scrape interval, any cache or
     TTL in the way), plus the rule's window, plus `for:`. This is the rule's
     design: whether one failure is worth telling the operator about, or only
     a pattern. A failed Flux reconcile is worth knowing at once; a DNS blip
     that clears by itself is not, so `DnsQueriesFailing` waits out several
     rounds of failed probes. Write the time, and why it suits this failure,
     in the comment beside `for:` (ADR 0006, *Lifecycle*).
   - **Delivering**, from firing to the phone: up to the rule evaluation
     interval, plus the Slack route's `group_wait`, plus Slack's own
     delivery. It is the same for every alert, set estate-wide by
     [ADR 0007](../adr/0007-how-alerts-reach-the-operator.md) (*Delivery adds
     as little delay as the technology allows*), and nothing in a rule
     changes it.

   To shorten the deciding part, shorten the window or `for:`, and check the
   quiet-when-healthy pre-check again.
3. **Write its tests** in `<domain>.test.yaml` beside the rule (format and
   example in [the development runbook](development-environment.md)), with
   samples at the real scrape interval. Cover:
   - each condition firing, with the exact labels and annotations;
   - recovery;
   - the case the rule must stay quiet for: a different site failing, an
     upstream outage it's gated on, and **the healthy signal at its worst**
     (the dips from pre-check 3). Check that this one fails against a naive
     version of the rule, or it proves nothing.
4. **Write its runbook**, an operational runbook in `docs/runbooks/`, indexed in
   [`docs/runbooks.md`](../runbooks.md). It explains what each label value
   means, how to tell the cases apart, and how to restore service.
5. **Route it to Slack.** Add its name to the Slack route's `alertname`
   matcher in `sites/akron/monitoring/kube-prometheus-stack.yaml`. Until #618
   triages the chart's default rules, only named alerts reach Slack.
6. **Validate** (the `manifest-validator` subagent): step 20 lints the rule and
   runs its tests.

## Post-checks

The PR opens a change period (CONTRIBUTING.md, *Pull requests*), closed only
when the alert has been seen to fire and resolve. A later change to the rule
repeats these checks; a change only to its route needs just a hand-sent copy
([Sending an alert by hand](#sending-an-alert-by-hand)).

A hand-sent copy first is a cheap check of the route and the message, worth
doing before a trigger that takes long or does harm. It never replaces the
trigger: it skips the rule (pre-check 4).

1. **The rule loaded, and nothing fires.** In Grafana, `ALERTS{alertname="<Name>"}`
   is empty at every site. Let the healthy system run past the rule's window
   plus `for:`, and read the windowed expression rather than the raw signal.
2. **Trigger it on purpose**, at the site where it does least harm (usually
   Akron, where you are). If Flux owns what you're breaking, suspend it first,
   or the next reconcile undoes the test:

   ```sh
   flux suspend kustomization <layer>
   # break it (see below), and note the time:
   date -u
   ```

   | To make… | Do | Don't |
   |---|---|---|
   | a workload fail | `kubectl -n <ns> scale deploy/<name> --replicas=0` | |
   | Alertmanager's snapshots fail | On the node, `sudo chmod a-w` the volume's `alertmanager-db` subdirectory (the path is in [the alert's runbook](alertmanager-snapshot-failing.md#permission-denied)). Saves run every 15 minutes, so allow 30. Undo it with `sudo chmod a+w`, the exact inverse, so no remembered mode is needed | Reset the volume to undo it: the running pod holds the only record that `[FIRING]` was sent, so a reset means its `[RESOLVED]` never comes. `chmod` the volume's top directory: the operator mounts only the subdirectory, so saves still succeed |
   | a site go quiet | Remove the site from the UniFi Site Magic mesh, and add it back after. Site Magic has no other disconnect, and the collector buffers and backfills with no loss | An `iptables` DROP on the node: kube-router re-syncs its own rules above it within about 5 minutes |

3. **Confirm in Slack**, with times, against the time worked out in step 2:
   - `[FIRING] <Name> at <site>` arrives, its body is the `summary`, and its
     title opens the runbook;
   - after restoring, and `flux resume kustomization <layer>`, `[RESOLVED]`
     arrives with the title only.
4. **Record the timings** on the PR (CONTRIBUTING.md, *Pull requests*).

## Reading Slack after the alerting path was down

What reaches Slack after an outage in the path itself isn't the full story.
Alertmanager records each notification only once it is sent, and snapshots
that record and its silences to a persistent volume every 15 minutes and on a
clean shutdown. The source lines are on #781 and #837.

- **Prometheus down:** a `[RESOLVED]` that arrives **with the dead-man's switch**
  (healthchecks.io, ADR 0007) means *unknown*, not *fixed*. Prometheus sends
  each firing alert with an expiry about 4 minutes ahead. If Prometheus is down
  longer, Alertmanager resolves every firing alert, and the switch alerts in
  the same window. When Prometheus returns, alerts whose condition still holds
  fire again at once (`keep_firing_for` isn't kept across a restart).
- **Alertmanager crashed** (killed without a clean shutdown, such as an OOM
  kill or a power cut; a deploy or reschedule shuts down cleanly and loses
  nothing): up to 15 minutes of its record of what was sent is lost, and so
  are silences set in that time. An alert still firing may be sent again as
  `[FIRING]`. An alert that resolved while Alertmanager was gone may get **no
  `[RESOLVED]`**, so a `[FIRING]` with no resolution, after a crash, may
  already be fixed. Check `ALERTS` in Grafana.
- **Akron's WAN down:** sends fail and are retried, and when the WAN returns
  Alertmanager sends what is true then. An alert still firing arrives late as
  `[FIRING]`; one notified before and resolved since arrives as `[RESOLVED]`;
  one that **fired and resolved within the outage never appears**. If Slack
  sends were attempted during it, `zerpzorp-akron-slack-delivery` goes down
  just after the WAN returns, while Slack works, and recovers within about 20
  minutes. That is expected.

## Sending an alert by hand

`amtool` posts an alert straight to Alertmanager, as Prometheus would, so it
tests everything after the rule: the route, the Slack message, and delivery.
Give it the alert's name, the labels the rule would set (`severity`, `site`,
and whatever identifies the object), and its annotations with the values
filled in, since Prometheus renders those and nothing does here. The commands
run on the node, whose `date` is GNU:

```sh
kubectl -n monitoring exec alertmanager-kube-prometheus-stack-alertmanager-0 -c alertmanager -- \
  amtool alert add alertname=<Name> severity=<severity> site=akron <labels...> \
  --annotation=summary="TEST: <the summary, filled in>" \
  --annotation=runbook_url=<the rule's runbook_url> \
  --end="$(date -u -d '+3 min' +%Y-%m-%dT%H:%M:%SZ)" \
  --alertmanager.url=http://localhost:9093
```

Start the summary with `TEST:` so nobody acts on it. `SlackDeliveryTest` has no
rule, and tests delivery with nothing else involved, such as after rotating
the Slack webhook.

`[FIRING]` arrives after the Slack route's `group_wait`, and `[RESOLVED]` after
`--end`. Alertmanager keeps alerts only in memory, so **a test that recreates
the pod loses the alert**, and its `[RESOLVED]` never comes. Prometheus re-sends
its own alerts to a new pod, resolved ones included; to stand in for it, send
the same labels again once the pod is back, with `--start` in the past and
`--end` now.

## Silencing

An alert that is firing for a known reason, while the fix ships:

```sh
kubectl -n monitoring exec alertmanager-kube-prometheus-stack-alertmanager-0 -c alertmanager -- \
  amtool silence add alertname=<Name> site=<site> \
  --duration=2h --comment="<why, and the PR fixing it>" \
  --alertmanager.url=http://localhost:9093
```

Narrow it with labels so the rest of the alert still reaches Slack. If the pod
name differs, `kubectl -n monitoring get pods` lists it.

## Appendix: examples

| Alert | Trigger | Expected | Measured to `[FIRING]` | To `[RESOLVED]` |
|---|---|---|---|---|
| `SiteQuiet` (#794) | Akron removed from the Site Magic mesh | 10m window + `for: 5m` | about 16 minutes | about 11 minutes (`keep_firing_for: 10m`) |
| `DnsQueriesFailing`, public names (#790) | Unbound scaled to 0 at Akron | 60s TTL + 2m window + `for: 5m` | about 8 minutes | under 2 minutes |
