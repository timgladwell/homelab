#!/bin/bash
# dep-review.sh — the mechanical half of reviewing dependency bump PRs (#641).
# No model runs here: everything that can be read off GitHub is collected so
# the `dep-triage` agent and the `review-deps` skill spend tokens only on
# reading release notes and judging.
#
#   scripts/dep-review.sh             open PRs labelled `dependencies`, one per line
#   scripts/dep-review.sh <pr>        the review packet for one PR, as Markdown
#   scripts/dep-review.sh post <pr> <file> [triaged]
#                                     post <file> as the PR's review comment,
#                                     editing the earlier one in place, with
#                                     the state line `previous` reads
#   scripts/dep-review.sh previous <pr>
#                                     the PR's earlier review comment, what
#                                     has changed since it, and RETRIAGE and
#                                     REJUDGE lines. For the judge only: kept
#                                     out of the packet so triage reads the
#                                     evidence blind
#
# State. Each review comment carries one line the script writes and reads,
# never the model:
#   <!-- review-deps-state: {"v":1,"head":…,"range":…,"triage":…} -->
# `range` is the versions triage read notes for, and `triage` the hash of the
# dep-triage prompt that read them, so a re-run re-triages only when either
# differs (#892). The state lives only as long as the PR, so a version bump of
# the line is not migrated: an unknown `v` re-triages once.
#
# The packet holds the bump (Renovate's update table), the release notes the
# bot embedded, the PR's own diff, the rendered-manifest diff that
# render-diff.yml commented, the CI check results, and any runbook named after
# the dependency. The embedded notes are untrusted as to *which* release they
# describe: in a monorepo Renovate can attach another chart's notes (#636 got
# prometheus-snmp-exporter's for kube-state-metrics).
#
# Read-only against GitHub; it never touches a site.
set -euo pipefail

# wrong_package <dependency> <notes>: a warning line for each release the notes
# link to that names neither <dependency> nor looks like a single project's
# version. A monorepo release that doesn't name the dependency means the notes
# are another chart's (#633 and #726 got pyroscope's for alloy, #636
# prometheus-snmp-exporter's for kube-state-metrics). The name may be in the
# repo rather than the tag: grafana/alloy tags its chart `helm-chart/1.16.1`.
# Plain `vX.Y.Z` tags are single-project repos. A tag ends at `)` in a
# Markdown link, or at `>` in an autolink. tests/test_dep_review.py.
wrong_package() {
  local dep=${1##*/} repo tag
  while read -r repo tag; do
    [[ "$tag" == v[0-9]* || "$tag" == [0-9]* || "$tag" == *"$dep"* || "$repo" == *"$dep"* ]] ||
      echo "> ⚠ WRONG PACKAGE? release \`$repo\` \`$tag\` does not name \`$dep\`"
  done < <(grep -oE '[^/ (]+/[^/ (]+/releases/tag/[^)> ]+' <<<"$2" |
    sed -E 's#/releases/tag/# #' | sort -u)
}

# pr_range <title> <body>: the PR's version range, one `<package> <old> → <new>`
# per package, `; `-joined, or nothing when it can't be read (which re-triages).
# Dependabot's title first ("Bump X from A to B"); Renovate never titles a PR
# that way. Then Renovate's update table, only the body's first table: the
# embedded release notes can hold tables of their own. A grouped Dependabot PR
# ("Bump the x group…") reads as nothing. tests/test_dep_review.py.
pr_range() {
  local r
  r=$(sed -nE 's/.*[Bb]ump ([^ ]+) from ([^ ]+) to ([^ ]+).*/\1 \2 → \3/p' <<<"$1")
  # SC2016: the backticks are literal, Renovate's quoting of each version.
  # shellcheck disable=SC2016
  [[ -n "$r" ]] || r=$(awk '/^\|/{t=1; print; next} t{exit}' <<<"$2" |
    sed -nE 's/^\| *\[([^]]+)\].*`([^`]+)` → `([^`]+)`.*/\1 \2 → \3/p' | sort |
    awk 'NR>1{printf "; "} {printf "%s", $0} END{if (NR) print ""}')
  echo "$r"
}

# Sourced (by the tests), only define the functions.
[[ ${BASH_SOURCE[0]} == "$0" ]] || return 0

if [[ $# -eq 0 ]]; then
  # The judge reads this checkout's values, runbooks and host-state, and the
  # skill and agent prompts are loaded from it, so a checkout behind main
  # reviews against a repo that no longer exists. Refused rather than warned:
  # a warning scrolls past in a long run. A branch ahead of main passes.
  git fetch -q origin main
  if ! git merge-base --is-ancestor origin/main HEAD; then
    echo "✗ This checkout is $(git rev-list --count HEAD..origin/main) commit(s) behind origin/main." >&2
    echo "  git pull (or rebase this branch), then start a new session: the skill and agent load at session start." >&2
    exit 1
  fi
  gh pr list --label dependencies --state open --json number,title \
    --jq '.[] | "\(.number)\t\(.title)"'
  exit 0
fi

marker='<!-- review-deps -->'
state_prefix='<!-- review-deps-state: '
# The triage prompt's version, as this checkout loads it. Bumped by hand when
# a prompt change should make earlier triage stale; a hash would re-triage
# every open PR for a reworded line. Forgetting it leaves `/review-deps full`.
triage_version=$(sed -nE 's/^<!-- triage-version: ([0-9]+) -->$/\1/p' \
  "$(git rev-parse --show-toplevel)/.claude/agents/dep-triage.md")
[[ -n "$triage_version" ]] || { echo "dep-triage.md lacks its <!-- triage-version: N --> line" >&2; exit 1; }

# review_comment <pr>: the PR's review comment as JSON, or nothing.
review_comment() {
  gh api --paginate "repos/{owner}/{repo}/issues/$1/comments" \
    --jq "[.[] | select(.body | contains(\"$marker\"))] | last // empty"
}

# state_of <comment body>: the state line's JSON, or nothing.
state_of() {
  sed -nE "s/^${state_prefix}(.*) -->\$/\\1/p" <<<"$1" | tail -1
}

# reviewed_at <review text>: the 7-character head its `Reviewed at` line names.
# Backticks optional: the model writing the comment doesn't always keep them.
reviewed_at() {
  grep -oE 'Reviewed at `?[0-9a-f]{7}' <<<"$1" | grep -oE '[0-9a-f]{7}$' | head -1 || true
}

# verdict <name> <reason>...: `<name>: yes (<reasons>)`, or `<name>: no`.
verdict() {
  local name=$1 list
  shift
  [[ $# -gt 0 ]] || { echo "$name: no"; return; }
  list=$(printf ', %s' "$@")
  echo "$name: yes (${list:2})"
}

if [[ $1 == previous ]]; then
  # Triage's output (release notes for a version range) depends only on the
  # range and the triage prompt, so RETRIAGE is yes only when either changed
  # (#892). A moved head with the same range (a rebase), CI re-running, a
  # conflict with main and main changing this PR's files change what the
  # judge must look at, not what triage would find: REJUDGE. Upstream editing
  # a release's notes after the fact is not caught; a full run
  # (`/review-deps full`) covers that.
  pr=$2
  comment=$(review_comment "$pr")
  if [[ -z "$comment" ]]; then
    echo "(no previous review)"
    echo "RETRIAGE: yes (no previous review)"
    echo "REJUDGE: yes (no previous review)"
    exit 0
  fi
  body=$(jq -r .body <<<"$comment")
  at=$(jq -r .updated_at <<<"$comment")
  pr_json=$(gh pr view "$pr" --json headRefOid,title,body,mergeable)
  head=$(jq -r .headRefOid <<<"$pr_json")
  range=$(pr_range "$(jq -r .title <<<"$pr_json")" "$(jq -r .body <<<"$pr_json")")
  state=$(state_of "$body")
  retriage=() rejudge=()

  if [[ -z "$state" ]]; then
    # TEMPORARY(until: 2027-01-31, issue: #892): reviews posted before the
    # state line. Their range wasn't recorded, so a moved head re-triages
    # and the same head doesn't. Retire once no open PR's review lacks one.
    was=$(reviewed_at "$body")
    echo "Range: not recorded (a review from before #892)"
    [[ -n "$was" && "$head" == "$was"* ]] || retriage+=("range not recorded, and the head moved")
  elif [[ "$(jq -r .v <<<"$state")" != 1 ]]; then
    was=$(jq -r '.head // empty' <<<"$state")
    retriage+=("state line v$(jq -r .v <<<"$state"), not v1")
  else
    was=$(jq -r .head <<<"$state")
    was_range=$(jq -r .range <<<"$state")
    was_triage=$(jq -r .triage <<<"$state")
    echo "Range: reviewed ${was_range:-unknown}; now ${range:-unknown}"
    if [[ -z "$range" || -z "$was_range" ]]; then
      retriage+=("range unknown")
    elif [[ "$range" != "$was_range" ]]; then
      retriage+=("range changed")
    fi
    [[ "$was_triage" == "$triage_version" ]] ||
      retriage+=("triage prompt v${was_triage:-?} → v$triage_version")
  fi

  if [[ -n "$was" && "$head" == "$was"* ]]; then
    echo "Previous review: at ${was:0:7}, the current head (same head), last posted $at"
  else
    echo "Previous review: at ${was:0:7}; head is now ${head:0:7} (head moved), last posted $at"
    rejudge+=("head moved")
  fi

  echo "Since then:"
  # A head's checks change only when something re-runs, so a check that
  # finished after the review was posted is a CI change. Commit statuses
  # (renovate/stability-days) report no completion time and are skipped.
  checks=$(gh pr checks "$pr" --json name,bucket,completedAt 2>/dev/null || echo '[]')
  newer=$(jq -r --arg t "$at" '[.[] | select(.completedAt > $t and (.completedAt | startswith("0001") | not))
                               | "\(.name)=\(.bucket)"] | join(", ")' <<<"$checks")
  pending=$(jq -r '[.[] | select(.bucket == "pending") | .name] | join(", ")' <<<"$checks")
  if [[ -n "$newer" ]]; then
    echo "- CI: re-ran after the review: $newer"
    rejudge+=("CI re-ran")
  else
    echo "- CI: no check finished after the review"
  fi
  # Pending is transient (the posting rules keep the earlier review), not a
  # reason to re-judge.
  [[ -z "$pending" ]] || echo "- CI: still pending: $pending"

  mergeable=$(jq -r .mergeable <<<"$pr_json")
  if [[ "$mergeable" == CONFLICTING ]]; then
    echo "- Conflicts: CONFLICTING with main"
    rejudge+=("conflicts with main")
  else
    echo "- Conflicts: none ($mergeable)"
  fi

  git fetch -q origin main
  files=()  # no mapfile: macOS ships bash 3.2
  while IFS= read -r f; do files+=("$f"); done < <(gh pr diff "$pr" --name-only)
  touched=$(git log origin/main --since="$at" --format='%h %s' -- "${files[@]}")
  if [[ -n "$touched" ]]; then
    echo "- main: commits since the review touch this PR's files:"
    sed 's/^/    /' <<<"$touched"
    rejudge+=("main changed this PR's files")
  else
    echo "- main: no commits since the review touch this PR's files"
  fi

  # A re-triage is also a re-judge. `${a[@]+…}`: bash 3.2 calls an empty
  # array unbound under set -u.
  verdict RETRIAGE ${retriage[@]+"${retriage[@]}"}
  verdict REJUDGE ${retriage[@]+"${retriage[@]}"} ${rejudge[@]+"${rejudge[@]}"}
  echo
  echo "$body"
  exit 0
fi

if [[ $1 == post ]]; then
  pr=$2 file=$3 mode=${4:-}
  [[ -z "$mode" || "$mode" == triaged ]] || { echo "post: 4th argument is \`triaged\` or nothing" >&2; exit 1; }
  grep -qF "$marker" "$file" || { echo "$file lacks $marker" >&2; exit 1; }
  pr_json=$(gh pr view "$pr" --json headRefOid,title,body)
  head=$(jq -r .headRefOid <<<"$pr_json")
  # A head that moved since the packet (Renovate pushing mid-run) would stamp
  # this review with a range nobody triaged.
  reviewed=$(reviewed_at "$(<"$file")")
  if [[ "$reviewed" != "${head:0:7}" ]]; then
    echo "$file is a review of ${reviewed:-no head}, but #$pr's head is now ${head:0:7}: review it again" >&2
    exit 1
  fi
  comment=$(review_comment "$pr")
  [[ -n "$comment" ]] || comment='{}'
  # The state says which range and prompt the review's leads came from.
  # `triaged`: this run's triage, so today's. Otherwise they are the earlier
  # review's, carried over; anything that can't be carried is left empty,
  # which re-triages next run rather than skipping a range nobody read.
  if [[ "$mode" == triaged ]]; then
    range=$(pr_range "$(jq -r .title <<<"$pr_json")" "$(jq -r .body <<<"$pr_json")")
    triage=$triage_version
  else
    old_body=$(jq -r '.body // ""' <<<"$comment")
    old_state=$(state_of "$old_body")
    if [[ -n "$old_state" && "$(jq -r .v <<<"$old_state")" == 1 ]]; then
      range=$(jq -r .range <<<"$old_state")
      triage=$(jq -r .triage <<<"$old_state")
    elif [[ -z "$old_state" && -n "$old_body" && "$(reviewed_at "$old_body")" == "${head:0:7}" ]]; then
      # TEMPORARY(until: 2027-01-31, issue: #892): a review from before the
      # state line, at this same head, read this head's range with the v1
      # prompt.
      range=$(pr_range "$(jq -r .title <<<"$pr_json")" "$(jq -r .body <<<"$pr_json")")
      triage=1
    else
      range='' triage=''
    fi
  fi
  state=$(jq -nc --arg h "$head" --arg r "$range" --arg t "$triage" '{v: 1, head: $h, range: $r, triage: $t}')
  out=$(mktemp)
  trap 'rm -f "$out"' EXIT
  # Replaces any state line in the file, placed under the marker.
  grep -vF "$state_prefix" "$file" |
    awk -v m="$marker" -v s="$state_prefix$state -->" '{print} !d && index($0, m) {print s; d=1}' >"$out"
  # One review comment per PR, so a re-run replaces the verdict rather than
  # leaving a stale one above it.
  id=$(jq -r '.id // empty' <<<"$comment")
  if [[ -n "$id" ]]; then
    gh api -X PATCH "repos/{owner}/{repo}/issues/comments/$id" -F body=@"$out" --jq .html_url
  else
    gh pr comment "$pr" --body-file "$out"
  fi
  exit 0
fi

pr=$1
cd "$(git rev-parse --show-toplevel)"
printf '<!-- head: %s -->\n' "$(gh pr view "$pr" --json headRefOid -q .headRefOid)"
json=$(gh pr view "$pr" --json number,title,url,author,body,comments)
title=$(jq -r .title <<<"$json")
body=$(jq -r .body <<<"$json")

# Renovate: "update helm release <name> to …" / "update dependency <name> to …".
# Dependabot: "bump <name> from … to …".
name=$(sed -nE 's/.*(update (helm release|dependency|docker tag)|[Bb]ump) ([^ ]+) .*/\3/p' <<<"$title")

printf '# PR #%s: %s\n\n%s (by %s)\n\n' "$pr" "$title" "$(jq -r .url <<<"$json")" \
  "$(jq -r .author.login <<<"$json")"

echo '## Update'
# Renovate's table; Dependabot puts the versions in the title.
grep '^|' <<<"$body" || echo "(no update table; see the title)"

echo
echo '## Release notes embedded by the bot'
# Renovate: between "### Release Notes" and "### Configuration".
# Dependabot: everything before its commands block.
notes=$(awk '/^### Release Notes/{on=1;next} /^### Configuration/{on=0} on' <<<"$body")
[[ -n "$notes" ]] || notes=$(sed '/Dependabot commands and options/,$d' <<<"$body")
echo "$notes"
wrong_package "$name" "$notes"

echo
echo '## PR diff'
echo '```diff'
gh pr diff "$pr"
echo '```'

echo
echo '## Rendered manifest diff (render-diff.yml)'
rendered=$(jq -r '[.comments[] | select(.body | startswith("<!-- flate-render-diff -->"))]
                  | last | .body // empty' <<<"$json")
render_check=$(gh pr checks "$pr" --json name,bucket \
  --jq '[.[] | select(.name == "render-diff") | .bucket] | first // "missing"' 2>/dev/null || echo missing)
head=$(gh pr view "$pr" --json headRefOid -q .headRefOid)
# SC2143 for the elif: not `! ... | grep -q`, since under pipefail grep -q
# exiting early can SIGPIPE gh and flip the answer.
# shellcheck disable=SC2143
if grep -qF '<!-- flate-render-failed -->' <<<"$rendered"; then
  echo "> ⚠ RENDER FAILED: flate's errors are in the comment below, under each site that failed."
  echo
  echo "$rendered"
elif [[ -n "$rendered" ]]; then
  echo "$rendered"
elif [[ -z "$(gh pr diff "$pr" --name-only | grep -v '^\.github/')" ]]; then
  echo "(none expected: the PR only touches .github/, which renders nothing)"
elif [[ "$render_check" == fail ]]; then
  echo "> ⚠ RENDER FAILED: the render-diff check failed and posted no comment. Read its run."
# TEMPORARY(until: 2027-01-31, issue: #892): render-diff rendered nothing and
# passed on every head before #888's merge (fe7579e), so a head without it has
# never been rendered. Retire once no open PR predates it.
elif [[ ! "$(gh api "repos/{owner}/{repo}/compare/fe7579e...$head" --jq .status)" =~ ^(ahead|identical)$ ]]; then
  echo "> ⚠ NOT RENDERED: this head predates #888, before which render-diff rendered nothing. Rebase the PR, not a judgement."
elif [[ "$render_check" == pending ]]; then
  echo "> ⚠ NO RENDERED DIFF yet: render-diff is still running."
else
  # Since #888 a failed render fails the check and comments, and a diff
  # comments, so a passed check with no comment rendered no change at all:
  # unexpected for a PR that touches manifests.
  echo "> ⚠ NO RENDERED DIFF for a PR that touches manifests (render-diff: $render_check). Read its run."
fi

echo
echo '## CI checks'
# Non-zero exit when a check failed or is pending; the table is what matters.
gh pr checks "$pr" || true

echo
echo '## Runbooks named after the dependency'
shopt -s nullglob
runbooks=(docs/runbooks/*"${name##*/}"*.md)
if [[ -n "$name" && ${#runbooks[@]} -gt 0 ]]; then
  printf -- '- %s\n' "${runbooks[@]}"
else
  echo "(none by name; docs/runbooks.md indexes the rest, e.g. helm-crd-upgrades.md)"
fi

echo
echo '## Local tools'
# The workflows pin the validation tools a developer also runs locally, at the
# same versions (development-environment runbook, step 1). A bump there leaves
# the local copy behind unless the review says so (#657 didn't).
workflows=$(gh pr diff "$pr" --name-only | grep '^\.github/workflows/' || true)
if [[ -n "$workflows" ]]; then
  echo "> ⚠ LOCAL TOOL: this PR changes $(tr '\n' ' ' <<<"$workflows")— a pinned tool may need updating locally to match CI."
else
  echo "(no CI workflow changed)"
fi
