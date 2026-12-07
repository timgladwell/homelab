# 10. When a canary release is ready to promote

- **Status:** Accepted
- **Date:** 2026-12-07
- **Deciders:** Tim Gladwell

## Changelog

| Date | By | Description |
| --- | --- | --- |
| 2026-12-06 | Tim and Claude | Proposed: four requirements, two soaks by risk, heuristics shown beside the gate, one override (#823) |
| 2026-12-07 | Tim and Claude | Accepted (#825) |

## Context

[ADR 0002](0002-rollout-across-sites.md) makes Akron the canary. A revision
reaches the other sites only after the operator confirms that Akron is healthy
with it. Until now the post-deployment health check was that every Flux
Kustomization was `Ready` at the revision. That shows Git's state was applied.
It does not show that the work the deploy set off has finished, or finished
well. #821 prompted this ADR: a k3s controller outside Flux retried a failed
install continuously while Flux stayed `Ready`.

Constraints:

- **Akron stores the estate's observability data**
  ([ADR 0003](0003-observability-storage-and-stack.md)), so the gate is
  evaluated there, for every site.
- **Promotion is manual** (ADR 0002). The operator reads the gate and decides.
- **Detection takes time.** Metrics are scraped every 30 seconds and rules are
  evaluated every 60 seconds. A condition needs a few minutes of data from after
  the deploy before it can be trusted, and an alert needs its own wait time on
  top of that.
- **Changes differ in risk.** Most changes are to workloads. A rolling update
  keeps the old version serving until the new one is healthy, and rollback is
  reverting a PR. Some changes alter state outside k3s's objects: the node, the
  CRDs, the machinery that delivers every other change. Those have no
  transactional fallback and may have no defined rollback, and a failure at a
  remote site can mean rebuilding the node.
- **Remote fixes wait on the gate**, so its delay is paid on the repair path
  too.

**Out of scope: automating promotion.** It remains a hope, as for any
administrative process, and the gate's answer is one a machine could read. No
decision here is made to drive it.

## Decision

**A canary release is ready to promote when Akron has applied it, the work the
deploy set off has completed, enough time has passed for faults to show, and
no site has a critical alert.** The gate gives that answer as Y/N, and the
operator reads it before promoting.

### Requirements

The gate reads only conditions that can be evaluated deterministically. It is
Y when all four hold:

1. **Applied.** Every Flux Kustomization at Akron is `Ready` at the revision.
   A suspended Kustomization fails this. It is suspended for a reason and is
   not a promotion target. Promoting past it is what the override is for.
2. **Settled.** All post-deployment work has completed. This is the hardest
   requirement to make deterministic, and its conditions are expected to grow.
   They start from #821:
   - no Flux, k3s or Helm object is not-ready, suspended or failed;
   - no Job is running, unless it is labelled as not blocking promotion.
     Only Jobs this repository authors carry the label, each with a comment
     saying why its outcome can wait. An unlabelled Job blocks, so a Job
     nobody has thought about fails closed.
3. **Soaked.** Enough time has passed since Akron finished applying the
   revision for faults to show: install and upgrade Jobs, applications starting
   up, integrations between layers.
   - **8 minutes** for a normal change: 5 minutes of data from after the
     deploy (10 scrapes), plus the scrape and evaluation delay, plus a margin
     for intervals not lining up. It matches a canary soak proven elsewhere.
   - **30 minutes** for a high-risk change: one that alters state outside
     k3s's objects without a transactional fallback or a defined rollback.
     Today that covers a k3s upgrade, a Flux upgrade and a CRD change.

   The operator judges which kind a change is. Nothing derives it yet.
4. **No critical alerts.** No alert at `critical` level
   ([ADR 0006](0006-how-observability-is-used.md)) is firing at Akron or at any
   site the revision is promoted to. A site with a critical problem is not one
   to deploy onto, whether or not the revision caused it. A change that fixes
   the alert is what the override is for.

   An alert that is still *pending* at the end of the soak also blocks:
   its condition holds, but has not yet held for the alert's wait time. Most
   critical alerts wait longer than the soak, deliberately, so that a restart
   or a rollout does not fire them. Reading pending alerts lets the gate see
   them without shortening that wait.

**When each condition is read.** A fault condition defines how much failure
is normal, so that retries, restarts and rollouts can do their work: a Job
recreated more than a few times, an object failed for longer than a retry
takes. It must not have tripped at any point during the soak. A failure that a
retry cleared within that tolerance is resilience working, not a fault. A state
condition, such as a deploy Job still running, is normal early in the soak and
is read at its end.

**There are two answers**: *ready to promote* and *ready to promote a
high-risk change*. They differ only in the soak.

**A condition that is a fault whenever it holds is also an alert.** An object
stuck in a failed state is one. A deploy Job still running is normal for a
while, so only the gate reads it. A condition that both read is kept identical
in both.

### Heuristics

Beside the gate, the operator sees signals that point at a fault but cannot yet
be trusted as Y/N. They do not block. One becomes a requirement only after it
is proven against past deploys: it would have caught real faults and stayed
quiet on healthy ones.

- **Jobs still being created** at the end of the soak, whoever creates them.
- **A step change in resource use**: node CPU or disk writes over the last 15
  minutes or so, well outside their range before the deploy, or still rising. This looks
  for gross changes that can be tied to an event, not slow trends. The short
  window lets a false positive clear by itself.

### Override

**One override, with a reason, lifts every check of the commit's health**: the
`Validate` run and this gate. When it is on, none is checked; when it is off,
all are. The run still starts from `main` and pushes a fast-forward. Those are
how promotion works, not checks: a change that skips `main` is not captured in
Git. The situation that needs it is, by
definition, one the logic did not anticipate, and graded overrides would grow
into divergent deployment processes. The reason is recorded on the run. This
replaces ADR 0002's override of the `Validate` check alone.

### Growth

**Signals grow; requirements rarely change.** When a fault passes the gate,
ask which requirement it broke without a signal. The answer adds a condition
or a heuristic under that requirement. A fault that breaks none of the four
needs a new requirement, which is a revision of this ADR.

## Consequences

**Positive**

- A promotion rests on evidence, and the answer is the same for anyone who
  reads it.
- Conditions that are faults also alert outside promotion.
- Heuristics give the operator context without blocking on an unproven signal.

**Negative and risks**

- Every promotion waits at least 8 minutes, and a high-risk one waits 30.
- Any critical alert blocks, including one unrelated to the change, until it
  resolves or the operator overrides it.
- The operator classifies the risk of a change, and can get it wrong.
- An alert whose condition needs longer than the soak to become true at all,
  such as a site's metrics missing for 10 minutes, is neither pending nor
  firing in time.
- **Not covered:** faults that only appear at a remote site (its hardware,
  network or devices), and faults slower than the soak (a disk filling over
  days). The canary cannot see the first. The second is left to ordinary
  alerting.

## Alternatives considered

- **Flux `Ready` alone.** The previous check. It misses anything Flux does not
  manage, which #821 showed includes k3s's own controllers.
- **One soak for every change.** 30 minutes is too slow for the common case.
  8 minutes is too short for host-level changes.
- **Deriving a change's risk from the paths it touches.** It needs integration
  across systems that does not exist yet. The operator's judgement is enough
  for now.
- **Resource use as a requirement.** It is a symptom, and a legitimate change
  moves it too. It is kept as a heuristic until proven.
- **Job failure rate** (`kube_job_status_failed`). Zero throughout #821: the
  install Jobs exited 0 after Helm failed, so Kubernetes saw no failure.
- **Parsing failures out of logs** (Helm's `UPGRADE FAILED`, through Loki
  rules). It needs parsing rules per binary that hope to match each tool's
  wording, and breaks silently when a tool rewords. Too brittle for a gate.
- **Blocking only on alerts that started after the deploy.** An alert's start
  time does not say what caused it, and a fault the deploy made worse would
  pass.
- **Graded overrides.** See *Override*.
- **Automated promotion now.** Not the problem being solved, and it needs an
  answer that has been trusted by hand first.
