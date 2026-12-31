---
name: review-deps
description: Review the open dependency bump PRs (Renovate and Dependabot) — gather with scripts and Haiku, judge only what needs it, and post each verdict with a merge plan on its PR. Use when asked to review dependency bumps, Renovate PRs or the weekend's updates.
---

<!--
#641. Three tiers, cheapest first: scripts/dep-review.sh collects what GitHub
already has (no tokens), the dep-triage agent (Haiku) gathers release notes
and quotes leads, and this session judges only the PRs the gate sends it.
The logic is in the script and the agent's prompt so CI (#642) can run the
same pieces.
-->

## 1. List

`scripts/dep-review.sh` prints the open PRs labelled `dependencies`. If it
refuses because the checkout is behind `origin/main`, stop and pass its
message to Tim; don't pull for him, and don't review from the stale checkout.

## 2. Triage, in parallel

First run `scripts/dep-review.sh previous <pr>` for every PR. It reads the
earlier review's state line and checks, at no token cost, what has changed
since. It ends with two status lines:

- `RETRIAGE: yes (<reasons>)` when there is no earlier review, the version
  range changed, or the review came from another `triage-version` of the
  agent's prompt. Triage's output depends on nothing else.
- `REJUDGE: yes (<reasons>)` also for a moved head with the same range (a
  rebase), CI re-running, a conflict with main, or main changing a file the
  PR touches. These change what the judge looks at, not the release notes.

Spawn one `dep-triage` agent per PR that prints `RETRIAGE: yes`, all in one
message. Give each only its PR number. Note each agent's token count from its
completion notice, for the cost line.

A PR with `RETRIAGE: no` is not re-triaged: the earlier review's *Leads
checked* stands in for the triage report. It is **still gated, judged and
planned** from a fresh packet. The packet is free, and the merge plan spans
every open PR. `REJUDGE`'s reasons say where to look first. A packet flag the
earlier review doesn't address (a `⚠ LOCAL TOOL` or `⚠ WRONG PACKAGE?` added
since) is new evidence under step 6's rules. Re-triage it anyway if the
judge finds a reason the script can't see, e.g. a held PR whose unblock
condition may have been met upstream.

`/review-deps full` re-triages every PR. Use it when upstream may have
edited release notes after the fact, or the agent's prompt changed without a
version bump.

## 3. Gate

**First, compare the CRDs** for every PR that bumps a Helm chart or a
controller, mechanical-looking ones included. Which components have CRDs, who
applies them and the commands are in [Helm Chart Upgrades with CRD
Changes](../../../docs/runbooks/helm-crd-upgrades.md): compare the chart's
copies **and** the upstream ones. Dependabot and Renovate image bumps never
update a CRD file committed here, so compare that file with upstream at the
new version. Release notes and the rendered diff don't
answer this: notes can omit a CRD change, and the diff leaves CRDs out. The
answer is the review's required `**CRDs:**` line (template in step 6). When
either comparison couldn't be made, the line says so, never "unchanged". An
earlier review's line stands while the version range is the same, unless it
records a comparison that couldn't be made.

A PR goes to judging if **any** of these hold; otherwise it is mechanical:

- major update, or an update to k3s or Flux;
- any CI check failed, or flate failed to render;
- rendered changes beyond version strings and image tags;
- a lead that says breaking, removed, renamed, migration or required action;
- its CRDs changed, or a comparison couldn't be made;
- a coverage gap the triage could not fill, or the packet's ⚠ RENDER FAILED
  or ⚠ NO RENDERED DIFF;
- a runbook named after the dependency.

**GitHub Actions bumps** (the PR only touches `.github/`) render nothing, so
"rendered changes" never applies to them. They gate on a major version (a new
Node runtime, or changed or removed inputs) or on a gating lead. When judged,
check every `with:` input and `steps.*.outputs` reference the workflows use
against the new version, and whether its required `permissions:` changed.

**A flate bump** (`home-operations/flate/action`) always gates: flate is
the renderer, so its PR's render-diff compares the new flate with itself
and says nothing about the bump. Judge it by rendering the PR's base commit
with both versions, `flate build all -p clusters/<site>` per site, and
diffing the output: identical, or every difference explained. Validate's
step 15 passing is also required, since it parses flate's output and
warnings, and a format change fails it rather than the render (#681).

Changed defaults, new options and security fixes do not gate on their own:
Haiku quotes some lead for every PR, so "any lead" sent all seven of the
first run to judging. A changed default that matters shows up in the
rendered diff; one that doesn't render is for a component this repo
disables.

**⚠ NOT RENDERED** (a head from before #888's render-diff fix) is held, not
judged: the remedy is a rebase, so its review says to tick Renovate's rebase
box or comment `@dependabot rebase`, and the next run reviews the new head.

A mechanical PR is reported as ready to merge, with the evidence that made it
mechanical. Nothing else is done for it.

## 4. Judge

Treat every triage lead as unverified. For each gated PR:

- **Verify leads at source.** Open each quoted URL (or `gh release view`)
  and confirm the quote says what the triage claimed and is for this
  dependency. Mark it verified, contradicted, or unverified (could not read).
- **Check it against this repo.** Read the touched file and the values it
  sets: is a renamed or removed value set here? Grep for renamed metrics or
  labels in dashboards, alert rules and the collector. Does a new image
  support ARM64? Does this repo set any field a CRD change touches? Does the
  change hit anything [Planning a Workload's
  Observability](../../../docs/runbooks/workload-observability.md) covers?
- **Read rendered changes** that are not version strings: a new default
  (probe port, `defaultMode`, `revisionHistoryLimit`) is a change the release
  notes may not mention.
- **Follow a named runbook's pre-checks**, and list its manual steps.
- **A failed render or Validate** is the first thing to explain; the rest of
  the review waits on it.

## 5. Plan the merges

Tim merges from the PR comments over days, often distracted, so the plan is
written for someone who has none of this conversation. Plan across every PR
in the run, mechanical ones included.

**Why order matters.** Promotion fast-forwards `stable` to a commit on `main`
([Promoting to `stable`](../../../docs/runbooks/promote-to-stable.md)), so
everything merged so far reaches Eastbank together. A bad merge blocks
promotion of everything after it until it is reverted. So a batch is merged
only once the previous batch is healthy at Akron.

**Batches.** A PR goes in a batch of its own when it:

- restarts the node or every pod: k3s, Flux, system-upgrade-controller;
- has a manual step before merging (a CRD apply), so the apply and the
  rollout show up separately on the dashboards;
- is a major version.

Otherwise PRs share a batch, with **at most one** from these two groups per
batch:

- the observability plane (the collector, Loki, kube-prometheus-stack,
  kube-state-metrics). Every other change is checked through it, so a
  broken signal must be attributable to one change;
- the access path (Traefik, MetalLB, Pi-hole). If it breaks, Grafana is out
  of reach for checking anything else
  ([Reaching PiHole When Traefik Is Not Routing](../../../docs/runbooks/pihole-access.md)).

PRs touching the same file never share a batch: the second needs Renovate's
rebase and a fresh review.

**Order.** Security fixes first, then the observability plane (so later
checks run on a plane already shown good), then the access path, then the
rest, and node-level changes last. Held PRs are left out. Say which batches
can be promoted together, and that a held PR must not be merged before a
promotion.

**Watch time** scales with blast radius (CONTRIBUTING, change period): a
glance at Flux Ready and restarts for a patch that renders only a version, a
restart or two of the observability plane's own signals for a change to it.

## 6. Post on each PR, then report here

Every PR in the run gets a review, mechanical and held ones included. Write
it to a file and post with `scripts/dep-review.sh post <pr> <file>`, which
replaces an earlier review comment instead of stacking a second one. Add
`triaged` as a fourth argument when this run triaged the PR, so its state
records today's range and prompt version; without it they are carried from
the earlier review. `post` writes that state line itself, and refuses a
review whose `Reviewed at` is not the PR's current head. The head SHA is the
packet's `<!-- head: … -->` line.

**Before posting, read the earlier review** with `scripts/dep-review.sh
previous <pr>`. A re-run must not replace good analysis with worse because
something failed this time:

- **No previous review, or the head moved:** post the new review. A review
  of another head is stale whatever its quality.
- **Same head, and this run has gaps the earlier one didn't** because a
  fetch failed, a page would not load, an API rate-limited, or CI is still
  running: that is transient. Keep the earlier review word for word, and
  change only its heading's batch and its merge-plan table if the plan has
  changed. If nothing changed, do not post.
- **Same head, with new evidence:** a CI result changed, upstream fixed or
  broke something, this run found a lead the earlier one missed, or it
  contradicts an earlier claim. Post the new review, with a `Revised` line
  under the heading (template below) saying what changed. A transient gap in
  this run doesn't count as new evidence; where this run could not check
  something the earlier one did, carry the earlier finding over and say so.
- **Same head, same conclusions:** do not post, unless the merge plan
  changed; then update only the heading's batch and the table. An earlier
  review of a chart or controller bump with no `**CRDs:**` line gets one
  added. A PR this run re-triaged because its review came from another prompt
  version is re-posted with `triaged`, changing nothing else, so its state
  records the new version.

GitHub keeps every comment's edit history, so nothing is lost outright; the
rule is about what Tim reads when he merges.

```markdown
🤖 *Posted by Claude via @timgladwell's account.*
<!-- review-deps -->
## Dependency review: <verdict> · batch <n> of <N> · <alone | with #x>

Reviewed at <sha7> on <date>. **If this PR's head has moved since (a
Renovate rebase or a newer version), this review is stale: re-run
`/review-deps`.**

<Only on a revision of the same head:> **Revised from the review of
<date>:** <what changed, and the evidence>.

<Only when the PR's own description misleads, e.g. the packet's ⚠ WRONG
PACKAGE or triage found the embedded notes are another chart's:>
> ⚠ **The release notes in this PR's description are for another chart**
> (`<tag>`). The real notes: <link>.

<The PR description is the first thing read, so a correction to it goes
here, above the plan, never only under Why (#661).>

### Merge plan
<one line why this batch: the rule above that applies>. <Merge after batch
n-1 is healthy at Akron | Merge first>. <Promote with … | Akron-only:
Eastbank renders no change, so promotion is a formality for this PR>.

| Batch | PR | Dependency | Verdict |
|---|---|---|---|
| 1 | #<a> | <name old → new> | <verdict> |
| **<n>** | **this PR** | **<name old → new>** | **<verdict>** |
| — | #<h> | <name old → new> | hold: <three words why> |

<The whole run, one row per PR, in merge order with held PRs last; this
PR's row in bold. Identical in every comment except the bold row, so any
comment shows what comes next.>

<Every chart or controller bump, mechanical ones included; left out only for
other PRs. One of:>
**CRDs:** <unchanged | changed, Flux applies them | changed, apply by hand
before merging | changed, no apply needed because … | not compared: <which
comparison, and why it couldn't be made>>. <When changed: the CRDs by name,
and whether this repo uses the affected fields. k3s applying its own packaged
CRDs, or a `crd.yaml` this PR must also update, is said in place of Flux.>

### Before merging
<manual steps, with commands | Nothing.>

### After merging
<At Akron: checks for Tim to run, scaled to blast radius; what "healthy"
looks like. | Nothing at a site, for a PR that deploys nothing.>
<When the packet shows ⚠ LOCAL TOOL and the change moves a tool's pinned
version: "On your machine:" the command to bring that tool to the new pin
(the install method in docs/runbooks/development-environment.md, step 1),
and the version check that confirms it. A GitHub Action bump counts when
the action *is* the tool (`home-operations/flate/action@vX` pins flate).>

### Why
<2–5 bullets: the deciding evidence, with links>

<details><summary>Leads checked</summary>

<each lead: verified / contradicted / unverified, with its source>

</details>
```

A held PR's heading reads `hold · not batched`. Its comment says what would unblock it and that it must not be
merged before the next promotion. A **needs Tim** comment states the
decision as a question.

Then report here: one table of PR, verdict, batch and what happened to its
comment (new, replaced because the head moved, revised, kept with only the
plan updated, or unchanged), with a link to each comment. End with a cost
line (PRs total, PRs re-triaged and why, PRs judged, triage tokens per agent
and in total).

## Boundaries

The review comment above is posted by default. Do not merge, approve or
close any PR, and post nothing else to it unless Tim asks; anything posted
starts with `🤖 *Posted by Claude via @timgladwell's account.*`.
No `kubectl`, `flux`, SSH or HTTP to a site — post-deploy checks are written
out for Tim to run.
