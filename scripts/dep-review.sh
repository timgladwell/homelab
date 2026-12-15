#!/bin/bash
# dep-review.sh — the mechanical half of reviewing dependency bump PRs (#641).
# No model runs here: everything that can be read off GitHub is collected so
# the `dep-triage` agent and the `review-deps` skill spend tokens only on
# reading release notes and judging.
#
#   scripts/dep-review.sh             open PRs labelled `dependencies`, one per line
#   scripts/dep-review.sh <pr>        the review packet for one PR, as Markdown
#   scripts/dep-review.sh post <pr> <file>
#                                     post <file> as the PR's review comment,
#                                     editing the earlier one in place
#   scripts/dep-review.sh previous <pr>
#                                     the PR's earlier review comment, what
#                                     has changed since it (head, CI,
#                                     conflicts, main), and a RETRIAGE line.
#                                     For the judge only: kept out of the
#                                     packet so triage reads the evidence blind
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

# Sourced (by the tests), only define the function.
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

if [[ $1 == previous ]]; then
  # Triage's output (release notes for a version range) depends only on the
  # head, so a same-head re-run need not repeat it. What can change under the
  # same head is checked here, free: CI, conflicts with main, and main
  # changing a file this PR touches. Any of those, or a moved head, prints
  # RETRIAGE: yes. Upstream editing a release's notes after the fact is not
  # caught; a full run (`/review-deps full`) covers that.
  pr=$2
  comment=$(gh api --paginate "repos/{owner}/{repo}/issues/$pr/comments" \
    --jq "[.[] | select(.body | contains(\"$marker\"))] | last // empty")
  if [[ -z "$comment" ]]; then
    echo "(no previous review)"
    echo "RETRIAGE: yes (no previous review)"
    exit 0
  fi
  body=$(jq -r .body <<<"$comment")
  at=$(jq -r .updated_at <<<"$comment")
  head=$(gh pr view "$pr" --json headRefOid -q '.headRefOid[0:7]')
  # Backticks optional: the model writing the comment doesn't always keep them.
  was=$(grep -oE 'Reviewed at `?[0-9a-f]{7}' <<<"$body" | grep -oE '[0-9a-f]{7}$' || true)
  reasons=()

  if [[ "$was" == "$head" ]]; then
    echo "Previous review: at $was, the current head (same head), last posted $at"
  else
    echo "Previous review: at ${was:-unknown}; head is now $head (head moved), last posted $at"
    reasons+=("head moved")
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
    reasons+=("CI re-ran")
  else
    echo "- CI: no check finished after the review"
  fi
  # Pending is transient (the posting rules keep the earlier review), not a
  # reason to re-triage.
  [[ -z "$pending" ]] || echo "- CI: still pending: $pending"

  mergeable=$(gh pr view "$pr" --json mergeable -q .mergeable)
  if [[ "$mergeable" == CONFLICTING ]]; then
    echo "- Conflicts: CONFLICTING with main"
    reasons+=("conflicts with main")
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
    reasons+=("main changed this PR's files")
  else
    echo "- main: no commits since the review touch this PR's files"
  fi

  if [[ ${#reasons[@]} -gt 0 ]]; then
    echo "RETRIAGE: yes ($(IFS=,; echo "${reasons[*]}" | sed 's/,/, /g'))"
  else
    echo "RETRIAGE: no"
  fi
  echo
  echo "$body"
  exit 0
fi

if [[ $1 == post ]]; then
  pr=$2 file=$3
  grep -qF "$marker" "$file" || { echo "$file lacks $marker" >&2; exit 1; }
  # One review comment per PR, so a re-run replaces the verdict rather than
  # leaving a stale one above it.
  id=$(gh api --paginate "repos/{owner}/{repo}/issues/$pr/comments" \
    --jq ".[] | select(.body | contains(\"$marker\")) | .id" | tail -1)
  if [[ -n "$id" ]]; then
    gh api -X PATCH "repos/{owner}/{repo}/issues/comments/$id" -F body=@"$file" --jq .html_url
  else
    gh pr comment "$pr" --body-file "$file"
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
# SC2143 for the elif: not `! ... | grep -q`, since under pipefail grep -q
# exiting early can SIGPIPE gh and flip the answer.
# shellcheck disable=SC2143
if [[ -n "$rendered" ]]; then
  echo "$rendered"
elif [[ -z "$(gh pr diff "$pr" --name-only | grep -v '^\.github/')" ]]; then
  echo "(none expected: the PR only touches .github/, which renders nothing)"
else
  # Both bots' PRs get the comment (#645), so its absence on a manifest change
  # means render-diff has not finished, or it failed: a coverage gap.
  echo "> ⚠ NO RENDERED DIFF for a PR that touches manifests. Check the Render diff run."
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
