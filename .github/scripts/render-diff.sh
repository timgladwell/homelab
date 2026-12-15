#!/bin/bash
# render-diff.sh — print, as Markdown, what a change does to every manifest as
# Flux will apply it, per site, for .github/workflows/render-diff.yml to post
# as a PR comment. CI-only, so it lives beside the workflow rather than in
# scripts/. Locally, read the same diff with flate's own human-readable output:
#
#   flate diff all -p clusters/akron --base origin/main \
#       --supply clusters/akron/flux-system/gotk-sync.yaml
#
# A review aid, not a check. A diff cannot pass or fail — it needs reading — so
# it stays out of validate-k3s.sh, where every finding is an error. Validation
# step 15 is the pass/fail half of the same rendering.
#
# A render that fails is different: this exits non-zero when flate does at any
# site, and puts flate's errors in the comment. Step 15 cannot stand in for it:
# it renders with `flate build`, which does not prune to what a change reaches,
# so a failure only the diff hits (the --supply below) passes there.
#
# `flate diff all` covers both Kustomizations (after postBuild substitution)
# and chart-rendered objects. The chart half is the part nothing else shows:
# a Renovate chart bump is a one-line version change in the PR diff, and this
# is where its effect on the rendered StatefulSets and ConfigMaps appears.
#
# Both sides render at flate's bundled Kubernetes version, not the pinned k3s
# version step 15 uses. flate takes one --kube-version for both sides, so a k3s
# bump's effect on charts cannot be shown as a diff anyway, and step 15 already
# renders every chart at the new version.
#
# Both sides render with kustomize's name-suffix hash turned off, which the
# local command above does not do. A generated ConfigMap is named for a hash
# of its content, so any edit to it renames it, and flate pairs objects by
# name: the change shows as the whole old document removed, the whole new one
# added, and every reference to it changed, which buries the edited lines
# under hundreds of unchanged ones. With the hash off the ConfigMap keeps its
# name, and flate shows only the lines that changed. The rename carries no
# information of its own: it is the restart a content change triggers, and the
# content change is now shown directly. The edit goes only to throwaway copies
# of each revision, so what ships is still hashed.
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO_ROOT" || exit 1
source scripts/validate/manifests/lib-sites.sh

base="${1:?usage: render-diff.sh <base-rev>}"
# The setup action exports FLATE_BASE, which flate refuses alongside -P.
unset FLATE_BASE
errors="$(mktemp)"
work="$(mktemp -d)"
trap 'git worktree remove --force "$work/head" 2> /dev/null
      git worktree remove --force "$work/base" 2> /dev/null
      rm -rf "$errors" "$work"' EXIT

# Throwaway checkouts of HEAD and the base, with hashing off in every
# kustomization that generates anything. Appending is safe: a file that already
# has a top-level generatorOptions is skipped, and per-generator `options:`
# only ever turn hashing off here too.
git worktree add -q --detach "$work/head" HEAD
git worktree add -q --detach "$work/base" "$base"
grep -rl --include=kustomization.yaml 'Generator:' "$work/head" "$work/base" |
    while read -r f; do
        grep -q '^generatorOptions:' "$f" ||
            printf '\ngeneratorOptions:\n  disableNameSuffixHash: true\n' >> "$f"
    done

echo "<!-- flate-render-diff -->"
echo "## Rendered manifest diff"
echo
echo "\`flate diff all\` against \`${base}\`: every manifest as Flux will apply it, including chart-rendered objects."
echo "A review aid; Validate's step 15 is the pass/fail check."
# flate's --strip-attr default; without this line a chart bump that renders the
# same objects reads as a render that failed (asked in the #641 review run).
echo "Chart labels (\`helm.sh/chart\`, \`app.kubernetes.io/version\`, \`chart\`, \`checksum/\`) are stripped before diffing, so a chart bump showing only its version renders the same objects with these values. It does not prove every value is still read (#654)."

# A Markdown code fence longer than any backtick run in $1, so the text cannot
# end its own code block early.
fence_for() {
    local longest
    longest=$(grep -o '`*' <<< "$1" | awk '{ if (length > n) n = length } END { print n + 0 }')
    printf '`%.0s' $(seq 1 $(( longest > 2 ? longest + 1 : 3 )))
}

failed=0
for site in $(sites); do
    # Strict, as Flux substitutes on the cluster; see step 15.
    #
    # --supply: flate's diff renders only the Kustomizations a change reaches,
    # plus their dependsOn, but never loads the root `flux-system` Kustomization
    # (gotk-sync.yaml) unless the change touches it, and reports it "not found".
    # Every Kustomization depends on it through `infrastructure` (#839), so
    # without this every PR outside flux-system/ fails on both sides. Supplied
    # objects are reference-only, so it satisfies the dependency without being
    # rendered. One flag serves both sides; gotk-sync.yaml is bootstrap output
    # and only changes by hand.
    diff_out="$(cd "$work/head" && flate diff all -p "clusters/${site}" -P "$work/base/clusters/${site}" \
        --supply "clusters/${site}/flux-system/gotk-sync.yaml" \
        --strict-substitutions -o github --no-progress 2> "$errors")"
    rc=$?
    changes=$(grep -c '^@@ ' <<< "$diff_out")

    echo
    echo "### ${site}"
    if [[ $rc -ne 0 ]]; then
        failed=1
        cat "$errors" >&2
        # flate withholds a producer that failed to render on one side rather
        # than reporting its objects as wholesale adds or deletes, so a partial
        # diff here is still accurate for everything it shows. The marker makes
        # the workflow post a comment even when there is no diff to show.
        echo
        echo "<!-- flate-render-failed -->"
        echo "> [!CAUTION]"
        echo "> **flate exited ${rc} at ${site}.** Anything that failed to render is left out of the diff below, and this check fails until it renders."
        echo
        echo "<details><summary>flate's errors</summary>"
        echo
        # flate's own messages, naming only paths and objects from this PR's
        # content; fenced for the reason given at the diff below.
        err=$(< "$errors")
        fence=$(fence_for "$err")
        echo "$fence"
        echo "$err"
        echo "$fence"
        echo
        echo "</details>"
    fi
    echo
    if [[ -z "$diff_out" ]]; then
        if [[ $rc -eq 0 ]]; then echo "No rendered changes."; else echo "No diff to show."; fi
        continue
    fi
    # The diff is this PR's own content, rendered back into this PR, so it is
    # not reaching anyone the author could not already write to. The fence is
    # still longer than any backtick run the diff contains, so a manifest that
    # happens to hold a fence cannot end the code block early.
    fence=$(fence_for "$diff_out")
    echo "<details><summary>${changes} changed path$([[ $changes -eq 1 ]] || echo s)</summary>"
    echo
    echo "${fence}diff"
    echo "$diff_out"
    echo "${fence}"
    echo
    echo "</details>"
done
exit "$failed"
