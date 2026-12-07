# Contributing

Where each kind of information lives, and why. This applies to people and to
Claude Code alike; `CLAUDE.md` imports this file so it is loaded every session.

<!-- TEMPORARY(until: 2026-12-31, issue: #425): this taxonomy is trialled here
before being promoted to the global CLAUDE.md in the dotfiles repo. Where it
disagrees with the global file, this file wins. Retire by promoting it, then
replacing this section with whatever per-repo deltas remain. -->

## The rule

**Everything in source control describes current state.** History, plans,
findings and anything that *should* change live in issues. A file may point at
an issue; it never holds the work itself.

The one kind of document that describes something other than the deployed
system is an [ADR](#adrs): it specifies the **target** design. The gap between
the two is work, and lives in issues.

The one exception is something known to be temporary — a workaround, a
diagnostic metric, a runbook for a long-running investigation. It stays, but
carries a [`TEMPORARY` tag](#temporary-things) saying why and until when.

## Where things live

| Kind | Holds | Never holds |
|---|---|---|
| [Code comment](#code-comments) | Why this code is the way it is, and how to change it without breaking something | History, plans |
| [`CLAUDE.md`](#claudemd) | System-level boundaries and invariants, and an index of change-triggered runbooks | Anything a lower-level home can carry |
| [`docs/current-state/`](#current-state-docs) | The deployed system's state that code does not define | Procedures, plans, history |
| [`docs/adr/`](#adrs) | The target design that solves one product problem, and why it was chosen | How to implement it, progress toward it |
| [`docs/runbooks/`](#runbooks) | A procedure for a specific outcome | One-off history, past-run logs |
| [Issues](#issues) | Plans and their structure, tasks, findings, decisions, history | — |
| [Pull requests](#pull-requests) | Why this change is built this way; a summary of what its deploy showed | Detailed analysis results, discovered work |
| [`README.md`](#readme) | Purpose, scope, getting started, licence | Everything else |
| [Claude's memory](#claudes-memory) | How Tim prefers to work with Claude | Any decision, convention or technical fact |

Across all of them: describe what is true now, do not restate what `git log`
and `git blame` already answer, and never add a "TODO", "Next steps" or
"Action items" section — those are issues.

### Where a warning goes

A "don't change this without…" warning goes on the **narrowest thing that
exists**, because that is where it is read at the moment it matters:

1. **The line or block** it protects — a code comment.
2. **The module** — a header comment. In this repo a `kustomization.yaml` or
   HelmRelease header is module level.
3. **A runbook's pre-checks**, when the warning is about a *kind of change*
   rather than any existing line (renaming a Flux Kustomization, moving a
   resource between layers). `CLAUDE.md` indexes it in one line.
4. **A current-state doc**, for state that lives outside the code.

`CLAUDE.md` holds the warning itself only when it is genuinely system-wide.

## Code comments

A comment says why the code is the way it is and what else has to change with
it: "do not raise this without also raising the namespace quota in
`quota.yaml`; see #123 for how it was sized". The reasoning and history live
in the linked issue; the comment carries only what the next editor needs.

Comment length scales with the level of the code. A line gets one to a few
lines; a module or a component's `kustomization.yaml` may carry dozens. A long
comment on a single line usually belongs higher up.

## `CLAUDE.md`

Loaded into every session, so every line costs tokens on every task. It holds
only what applies at the system level:

- boundaries (what Claude must not touch) and repo-wide invariants;
- the architecture in outline, linking to ADRs and current-state docs for depth;
- an index of change-triggered runbooks: "before renaming a Flux Kustomization,
  follow [runbook]";
- `@CONTRIBUTING.md`.

Anything tied to specific code is a comment on that code instead. Incident
stories are issues.

## Claude's memory

Claude Code keeps a per-project memory outside the repo. It is not
version-controlled and nobody reading the repo can see it, so **a decision has
to be visible**: memory holds only how Tim prefers to work with Claude (when to
confirm, what to hand back to him rather than run). A convention people would
also follow, a design rule or a technical fact goes to its home in the table
above, even when it was learned in a Claude session. A memory that would record
one is a proposed change to the repo instead.

A project hook (`.claude/hooks/memory-guard.sh`) asks before any write to a
memory file, with this rule as the prompt, so a new memory is never silent.

## Current-state docs

`docs/current-state/` describes the parts of the deployed system that code
does not define: node configuration, UniFi and Cloudflare settings, the
bootstrap secrets, naming. Each says **what** the state is and how to change
it without breaking something. **How to reproduce it** — a fresh install, a
new site — is a provisioning runbook, and the two link to each other.

No change tables: the record of each change and its reasoning is in git
history, PRs and issues.

## ADRs

An ADR specifies the **target state** of part of the system: the design that
solves one product problem — "how does the system store observability data",
"how are secrets managed" — under the constraints it is solved in. It is a
system-design and decision-making document.

**It holds** the problem and its constraints, the decision, its consequences,
and the alternatives rejected, with the trade-offs that decided between them.
Implementation detail appears only where it is key to the decision: a technology
feature the choice depends on, or a limitation that rules an option out.

**It does not hold:**

- **How to carry out the implementation.** That is a runbook or an issue.
- **Progress toward the target.** It does not say what is built yet, link the
  issues delivering it, or describe how the deployed system is configured
  today. An issue cited as *evidence* for the decision (an incident, a
  measurement) belongs; an issue that *queues the work* to reach it does not.
  An ADR's status records the decision, not the implementation: `Accepted`
  means decided, not built.

**Targets and settings.** Concrete specifications (a pod's memory limit, a
chart value) are not ADR material: the value is in code, its derivation in an
issue. A **target** is different: a value whose change would change what the
system promises or accepts as lost, like how long an outage the collectors
survive. Choosing one is a trade-off, so the ADR states it, with its reasoning
and what it does not cover, and changing it is a revision of the ADR. The
settings that implement it are in code, each with a comment naming the ADR;
tuning a setting to meet a target stays there. The ADR names settings, not the
files they are in, because files move; the exception is an ADR whose decision
is the layout itself.

**It is revised in place, and expected to be.** It keeps its problem and is never
superseded by a new ADR; the answer changes when:

- **Implementing it teaches something.** An ADR is always at least a little
  off, and implementation is where the plan meets reality. A gap in the design
  or the target state goes back into the ADR. A lesson about the implementation
  stays in code and issues.
- **A constraint changes.** A design for ten users will not serve thousands,
  and a Raspberry Pi's limits stop applying once hosting moves to a proper
  server.

It is retired (`Deprecated`) only when its product problem no longer exists.

An ADR is the one document that keeps a change table: one short row per
evolution of the answer, so its history reads at a glance.

| Date | By | Description |
| --- | --- | --- |
| 2025-09-01 | Tim | Third-party API to send email during the bootstrap phase |
| 2026-09-01 | Tim and Claude | Self-hosted sendmail; scale now justifies running it in-house over third-party cost |

Format and numbering are in [`docs/adr/README.md`](docs/adr/README.md).

### Weighing the alternatives

How options are compared, for an ADR and for any smaller design choice in a PR:

- **Current state is not precedent.** An existing shortcut is one step of an
  iterative implementation, not a floor. "The UDR already holds a zone-wide
  token, so a zone-wide DDNS token adds no exposure" is not an argument: new
  work meets the target from the start, an existing shortcut it would rely on
  is named as a gap to close, and an option that only works with that shortcut
  is rejected.
- **Zero upkeep over enforced manual values.** When something has to be kept in
  step (a hash, a revision, a copied value), look first for a mechanism that
  computes it: a kustomize generator's hash suffix, a chart's own option. A
  hand-kept value guarded by a policy comes last, and its per-edit cost is
  stated plainly. #414 rejected a `checksum/` annotation plus a conftest rule
  (a hash typed on every edit, and a policy that could pass silently) for the
  chart's existing-secret option fed by a `secretGenerator`.
- **Automation is always a hope, never a driver.** Any administrative process
  would ideally run itself. Between options of similar time, cost and quality,
  take the one that moves toward that, such as an answer a machine can read.
  Do not take on design or complexity today for automation nobody has planned.
- **Fix maintenance noise with process, not config.** A failure that appears
  only during a deliberate maintenance action (a CRD apply plus a chart
  upgrade restarting kube-state-metrics, #362) is fixed by sequencing the steps,
  letting each settle, and recording the expected noise in the runbook. Config
  tuned so nothing ever fails hides real problems. Change config only when the
  failure also happens outside maintenance, and check that first against merge
  and apply times.
- **Ask what the next instance would need, once version 1 ships.** A design
  is made when the most is unknown. After it ships, take the next change of
  each kind it serves: the next site, syslog sender, workload or node. List
  what each would touch outside its own directory, and each item is a hidden
  assumption.
  - **Decide what to do about each item.** Most are accepted (YAGNI) and
    recorded where they live. `ASSUMES(...)` is one way (*Assumptions*). Some
    are gaps worth fixing at once: the OBi100, the second syslog sender, showed
    that the site's syslog address belonged to UniFi's receiver, and #596
    moved it into a Component of its own.
  - **It finds assumptions; it does not justify building for the future.** A
    one-off special case (Lottage on docker) is not a target to design for.
- **Consistency is a requirement, not a nicety.** Nobody holds every detail of
  a large system in their head. People reason about a change from a mental
  model: "our rules live in `monitoring-config`", "a CR goes in the layer after
  the one that installs its CRD". Every exception is one more detail to
  remember, and the one that's forgotten is where a change breaks. So an
  option that breaks a pattern carries that cost in the comparison, and a
  change made only to restore a pattern can justify a small cost of its own:
  #802 moved `loki-rules/` into `monitoring-config` with the Prometheus rules,
  though Loki's rules need no CRD, at the price of a few minutes without them
  on deploy.

## Runbooks

A procedure for a specific outcome: **pre-checks** confirming scope and
origin, **steps**, and **post-checks** confirming the outcome. Each is one
file under `docs/runbooks/`, listed in [`docs/runbooks.md`](docs/runbooks.md)
with its kind:

| Kind | For | Examples |
|---|---|---|
| Operational | Running the system day to day, and responding when something happens | Promoting a release, resolving an alert, chasing slowness |
| Maintenance | Keeping the system healthy | Chart and host upgrades, sizing a pod's memory |
| Provisioning | Creating or recreating something | A new box, a new site |

A runbook may be temporary — written because a process will repeat a few times
during a long investigation. It carries a `TEMPORARY` tag at the top.

**A runbook or current-state doc is not incident-specific.** Its body describes
the procedure and how to read its output in general, so it reads cleanly for
work unrelated to the incident that prompted it. One investigation's numbers,
dates and versions belong in its issue; an example worth keeping goes in an
`## Appendix: examples` section at the end. The exception is a document that is
entirely about one incident.

**Retiring a runbook** deletes the file and moves its row to the *Retired*
table in `docs/runbooks.md`, with a one-line summary and a link to the last
commit that contained it, so it can still be found.

## Issues

Everything that should change, and the record of how it got that way: plans,
tasks, findings, decisions, deferred work, and premises that turned out to be
wrong. Issues are cheap to close and expensive to miss.

**An issue must let someone start work from an empty context** — a person new
to it, or an agent with nothing else loaded. Capture enough that the research
does not need redoing: the evidence, the premises that turned out to be wrong,
and during an investigation the specific measurements, with when and how they
were taken.

A plan is a tree of GitHub sub-issues. The parent's body is the current plan,
edited in place as it changes; each child is a smaller area of the work, and
may have children of its own. Discussion goes in comments. A leaf is closed by
the PR that ships it, or by a decision recorded in it. **Work that changes the
design**, rather than working within it, starts as one such parent, scoped in
discussion before its plan is written. The small issues that piled up from
specific circumstances are its inputs: everything actionable in each moves into
the parent or a child, and each closes with a forward link (#420). How to shape
that tree, and what to do when it changes, is under [Projects](#projects).

**Title an issue by the gap it owns**, not by the artefact that revealed it. A
title is what gets scanned in a list months later, and one naming a document
defect reads as housekeeping. "docs/backup-plan.md describes CronJobs that do
not exist" became "Nothing backs up Prometheus, Grafana, Loki or Pi-hole: decide
which need a backup". When the resolution is a choice, the title says so; the
triggering artefact is named in the body.

**An issue records what was understood when it was written**, not settled fact.
New information, new capabilities or more skill can overturn a conclusion. An
issue that does so names the premise the old conclusion rested on, and the
earlier issue gets a comment linking forward.

**In an investigation, every claim is labelled** *measured*, *hypothesis* or
*unknown*, and an observation is recorded apart from the theory about it. "X
shipped, then Y broke" is correlation, not a measurement: several manual changes
(UniFi UI, device settings, DNS) often land in one sitting, and checks either
side can be hours apart. Name the cheap check that would isolate a cause (a log
query, a `dig` from the device), and flag an unisolated attribution where the
chain of inference starts, not in a closing caveat. #316 nearly priced a tool on
a precedence rule that may not exist.

**Progress is posted as it lands**, not batched to the end, so nothing is lost
if the session is. One investigation keeps one running comment, edited in place
and marked as running while it is live. A new comment is for a new phase, an
event that changes how later results must be read (a reboot mid-measurement), or
a conclusion. Steps handed over from a closing issue are appended to an existing
comment on the receiving issue, and the closing comment says where each loose
end went.

**An alerting gap an incident exposes is closed with the rest of that
incident's work**, following [Adding an Alert](docs/runbooks/adding-an-alert.md),
and an alert a change depends on ships with that change. A dashboard gap goes in
#621, so those keep their ranking in one place.

### Projects

A parent issue with children is a **project**. Not everything needs one: work
that is well understood is a single issue. What isn't well defined yet does,
because its scope has to be held apart from its tasks or the issue turns into an
inbox nobody can read (#648 grew to 22 comments across several topics).

- **The parent says when it is finished**: the outcome, success criteria that
  can be checked, and what is out of scope. A theme that can never finish
  ("validation improvements") is not a project.
- **A child is about one sitting**, two to three hours with its review, and ends
  in one PR or one recorded decision. Every child has a *Done when*.
- **A spike is a fine way to find out the shape.** A PR that grows past one
  sitting may be one: close it unmerged, write what it taught on the parent, and
  restart the work as children (#676, #764).

**Plans meet reality, and starting one always uncovers something.** Scope isn't
frozen, but it doesn't drift unnoticed either. The test for a discovery is: *if
we ignore this, does the current work still meet its success criteria without
being wasted?* It is judgement, not an algorithm.

| Answer | Do |
|---|---|
| Yes, and it is unrelated | Capture it elsewhere and carry on |
| Yes, but it leaves a mess | Add it to the project's clean-up child |
| No, and the fix is about a sitting | Make it a child and edit the parent's scope |
| No, and the fix needs children of its own | Make it its own project; the current one is blocked, shrunk or cancelled |

Each change of scope is one dated line in the parent's body. pihole-sync was a
subtask until it needed five children, and should have become its own project at
that point.

### Capturing

Capturing is meant to be effortless, so most captures arrive without a home.
Grooming gives them one. Search **closed** issues before opening one, because a
repeat reopens the old issue.

| What was captured | What grooming does with it |
|---|---|
| Something that happened once, with no effect | Closes it, saying what to look for. It reopens on a repeat |
| A question the data can already answer | Answers it in one sitting, then closes it |
| A question that decides other work | Makes it a child of that project |
| A trend still accumulating | Keeps it, labelled `observation`, with a date to look again |

A grooming session starts from `scripts/backlog-grooming.py --digest`, which lists issues
with no parent, no *Done when*, a burst of edits, growth or comments, and a look-again
date that has passed. The date is a line in the issue's body:
`**Look again:** 2026-12-31`. A task that fits in about 15 minutes is labelled
`quick`. A leaf's task list counts as its *Done when*.

**A finding that is fine as it is** gets a line saying so, naming the check:
`**Groomed:** 2026-12-02 no-done-when: <why>` (or `no-parent`, or `busy`). The
script skips that check until the issue next changes, so a later edit or
comment brings it back for a fresh look.

**An inbox** is the exception to every issue having an end: an issue that
collects one kind of capture on purpose, like the alerting gaps waiting for a
rule. It is labelled `inbox` and states, in its body, what it collects, the
tripwire that retires it, and when to look again:

```markdown
**Collects:** alerting gaps found by incidents, with no rule yet
**Retires when:** adding an alert is one simple PR
**Look again:** 2027-01-15
```

The script asks nothing else of an inbox: being busy and open-ended is its job.
When the tripwire is met, its remaining items become issues or a project, and
it closes.

### Exploratory issues

Context worth keeping for work that is not scheduled, and may never be: a
brainstorm, a spike, a draft PR to look at. It stays open and labelled
`exploratory`, so the question of when stays visible. A backlog view leaves it
out with `-label:exploratory`.

The body is a parent issue like any other (the gap, the findings, premises that
turned out wrong, alternatives rejected), with two differences:

- **The planned work is a list in the body, not sub-issues**, so the backlog
  holds only work someone has committed to. A note at the top says so.
- **Every finding is dated**, because it will be read long after it was true.

Picking one up starts with rechecking its premises, its own findings included,
then creating the sub-issues. The label comes off and it becomes an ordinary
plan. One item can be split out earlier: open it as its own issue and replace
it in the list with the link.

Nothing in source control links an exploratory issue. It isn't planned, so it
says nothing about the current state.

### Observation issues

A record of a warning or error we can't yet interpret. Some we can judge on
sight, because we know the situation: requests dropped under high load, network
calls failing while the internet is down. For many others we lack the
situational information, technical knowledge or judgement to say what the error
*means*, or whether it is impactful enough to schedule work for. It might be an
expected transient during a restart, a normal part of running on this hardware,
or a real problem. Investigating every one is not a good use of effort, so when
an error isn't recognised and things appear to work, it is set aside for the
problems we know matter.

An observation issue keeps that from being lost. It captures data points over
time, so that either a pattern closes the gap directly, or, when the missing
knowledge arrives some other way, the data shows whether we are affected. It is
labelled `observation`. It is not a work item, and a backlog view leaves it out
with `-label:observation`.

- **The body says what to record and how to find an occurrence**: the metric,
  the log query, the fields each entry needs. It also keeps a short current
  state: what has been learned, what has been fixed, and what is still open.
- **Each occurrence is one comment**, dated, with every claim labelled
  *measured*, *hypothesis* or *unknown*. Occurrences where the thing *didn't*
  happen are worth recording too, because a pattern needs something to be
  compared against.
- **It turns into work over time.** Nothing is fixed from a single entry, but
  when entries point at a cause, a fix issue is opened and linked from here.
  One observation issue may spawn several fix issues, and gather their PRs,
  while it keeps collecting.
- **It closes when there is no further reason to capture observations**: a
  final fix has shipped, the watching has moved to observability tooling (an
  alert or a dashboard that records occurrences itself), it has gone quiet
  (checked, not assumed; a repeat reopens it), or for some other reason given in
  the closing comment.

## Pull requests

The proposed change and nothing else: why it is built this way, the
alternatives rejected, and what a reviewer needs. When a finding drives the
change, the finding goes in an issue and the PR links it. Review replies answer
the review point.

**Push a work-in-progress branch and open a draft PR for it, by default.** Work
often runs over days, and the draft records what the branch is for and keeps it
from being forgotten. Don't wait for a definite plan: closing a draft is cheap
if the plan changes (#639 holds a paused prototype). The exception is a branch
that isn't an intended change, such as a backup taken before git surgery and
deleted once the surgery is done.

**A fix links back to the PRs behind it**, with a short comment on each: the PR
that caused the regression (what broke, and where the fix is), every earlier PR
that attacked the same root cause (a partial fix, and why it recurred), and any
PR the change reverts or invalidates, so nobody reapplies it. The Flux v2.9.4
strict-substitution outage links #172 (cause), #90 and #107 (partial fixes),
#226 (fix) and #224 (the runbook check that keeps it from recurring).

**A PR that changes the running system opens a change period.** Review,
validation and rendering keep side effects down at reasonable cost, but only a
deploy shows what a change really does. The period starts when the change
reaches Akron and ends once it is shown good at Eastbank, with Akron's result
recorded before promotion. Docs, scripts and CI changes don't open one.

How long it lasts and how closely it is watched is a judgement, scaled to the
change's blast radius: a Pi-hole version bump needs a glance, a change to the
observability plane needs its signals followed through a restart or two.
Scoping that blast radius, and planning around other changes in flight, is part
of the change itself. So is deciding whether a later failure belongs to it. If
the change fails under normal operating conditions, its design was
insufficient and the result belongs on its PR. If it fails under a condition it
never met before, that may be a new problem with its own issue.

Manual steps that ship the change (a CRD apply, a firmware upgrade, a secret
edit) are listed in the PR as part of implementing it, and their results are
recorded with the rest. What the deploy showed is recorded on the PR that
drove it:

- **As expected:** a short comment saying what was checked, so "all good" is
  evidence: for example, `up`, restarts, memory against the limit, and Flux
  Ready at both sites.
- **Impactful, or needing follow-up:** a short summary on the PR, linking to a
  comment on the PR's issue that holds the readings. A PR with no issue gets one
  opened retroactively to hold them.

## Commits

Changes are reviewed commit by commit, so each commit is whole on its own and
describes the change, not the session that produced it.

- **Move, then change.** A file move is its own rename-only commit (`git mv`
  and nothing else), with content edits in the next. Git detects renames by
  similarity, and a move with edits can log as a delete plus an add, breaking
  `git log --follow` and blame.
- **A change and the docs it makes true are one commit**, so neither can be
  cherry-picked without the other. The test: would this doc edit be needed if
  the change were reverted? If not, it belongs with the change. A doc found
  wrong for an unrelated reason is fixed at once, in its own commit, even when
  the edit has a side effect (a config comment that restarts a pod); say what it
  triggers. A doc that turns out to be a record of past work is stale history,
  not stale state, and is retired or moved to an issue.
- **Regroup an investigative branch before review.** One commit per discovery,
  reversals included, makes a reviewer read conclusions a later commit
  overturns. Rebuild it by the role each file plays (a new page and its index
  entry, then its wiring into existing docs), and confirm `git diff <old-tip>
  HEAD` is empty. How it was figured out goes in the PR body and the issue.
- **A fixup is squashed into the commit it belongs to**: `--amend` for an
  unpushed tip, otherwise `git commit --fixup=<sha>`, folded in with
  `--autosquash` at the next re-sign.

## README

Three things: the repo's purpose and scope, how to start developing (a link is
fine), and the licence.

## Temporary things

Anything introduced as temporary carries a machine-readable tag where it lives:

```yaml
# TEMPORARY(until: 2026-12-01, issue: #123): <why it exists, what retires it>
```

In Markdown, the same inside `<!-- -->`. Both fields are required. The issue
owns the retirement work. Extending the date is a commit that changes it, with
the reason in the commit message.

## Dropped signals

[ADR 0008](docs/adr/0008-what-observability-collects.md) collects
every metric and log by default and drops only for the hardware's sake, so a
drop has to be revisitable. Each one carries a tag where it is made:

```alloy
// DROP(saves: ~12k series, measured: 2026-10-01): <what is dropped, and why it is not needed>
```

Both fields are required. `saves` is the measured cost (series for metrics,
lines or bytes per day for logs) and `measured` is when it was measured.
Restoring a dropped signal for an investigation is a temporary change, tagged
as above.

## Assumptions

Some code is right only while something about the estate holds, and that
something is expected to change one day. Each place that depends on it carries
a tag:

```yaml
# ASSUMES(single-node): <what depends on it, and what to change when it stops holding>
```

In Markdown, the same inside `<!-- -->`. The tag sits with the warning it
belongs to (*Where a warning goes*), so `git grep 'ASSUMES(single-node)'` is
the inventory to start from when the assumption changes. It has no date or
issue, because it stays true for as long as the assumption does.

The names are a closed set, kept here:

| Name | Holds while |
| --- | --- |
| `single-node` | every site is one K3s node |

A name is added when the first code that quietly depends on it is found. It is
not added for a design decision whose dependants are the design itself: "Akron
is the only store" is ADR 0003's decision, and everything built on it says so.
