#!/bin/bash
# Check our Prometheus rules, and run their unit tests.
#
# Rules are PromQL inside YAML, so every other step sees them as opaque strings:
# a typo in an expression passes and fails only when Prometheus loads it, after
# merge. And an alert's logic (when it fires, what it says, when it resolves)
# is never exercised until the condition really happens. This step closes both
# gaps (#800):
#
#   - `promtool check rules --lint=all --lint-fatal` on every PrometheusRule in
#     a site's prometheus-rules/ directories: parse errors, invalid templates
#     and duplicate rules fail. The chart's own default rules are upstream's to
#     test and are not checked.
#   - `promtool test rules` on every `<name>.test.yaml` beside them. A test
#     names the rule files it needs as they are named in the directory,
#     `rule_files: [<name>.yaml]`. How to write one is in
#     docs/runbooks/development-environment.md.
#
# promtool can't read a PrometheusRule object, only its spec.groups, so each
# file is unwrapped into a work directory under the same name, and the tests
# run from there.
#
# promtool must be the version of the Prometheus that runs the rules, which the
# chart decides. It is read from the Prometheus object step 15 rendered rather
# than pinned a second time, and a different promtool on PATH fails the step.
REPO_ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
BUILD_DIR="${K3S_BUILD_DIR:-${TMPDIR:-/tmp}}"
cd "$REPO_ROOT" || exit 1
source "$(dirname "$0")/lib-sites.sh"

if ! command -v promtool >/dev/null 2>&1; then
    echo "ERROR: promtool not found on PATH." >&2
    echo "  Install it from the Prometheus release the chart deploys;" >&2
    echo "  see docs/runbooks/development-environment.md." >&2
    exit 1
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

fail=0
checked=0
for site in $(sites); do
    sources=()
    while IFS= read -r f; do sources+=("$f"); done \
        < <(find "sites/$site" -path '*/prometheus-rules/*.yaml' ! -name '*.test.yaml' | sort)
    if [[ ${#sources[@]} -eq 0 ]]; then
        echo "--- $site: no Prometheus rules ---"
        continue
    fi
    echo "--- $site ---"
    rendered="${BUILD_DIR}/k3s-rendered-${site}.yaml"
    if [[ ! -f "$rendered" ]]; then
        echo "ERROR: $rendered not found — run 15-chart-render.sh first" >&2
        exit 1
    fi
    mkdir -p "$WORK/$site"

    # Unwraps each rule file into the work directory, and prints the
    # Prometheus version the site runs (empty if it runs none).
    if ! version=$(python3 - "$rendered" "$WORK/$site" "${sources[@]}" <<'PY'
import pathlib, re, sys, yaml

rendered, outdir, sources = sys.argv[1], pathlib.Path(sys.argv[2]), sys.argv[3:]
for src in sources:
    doc = yaml.safe_load(pathlib.Path(src).read_text())
    if doc.get("kind") != "PrometheusRule":
        sys.exit(f"{src}: not a PrometheusRule")
    (outdir / pathlib.Path(src).name).write_text(yaml.safe_dump({"groups": doc["spec"]["groups"]}))
docs = [d for d in yaml.safe_load_all(pathlib.Path(rendered).read_text()) if d]
images = {d["spec"].get("image", "") for d in docs if d.get("kind") == "Prometheus"}
versions = {m.group(1) for i in images if (m := re.search(r":v(\d+\.\d+\.\d+)", i))}
if len(versions) > 1:
    sys.exit(f"Prometheus objects disagree on version: {sorted(versions)}")
print(next(iter(versions), ""))
PY
    ); then
        fail=1
        continue
    fi

    if [[ -z "$version" ]]; then
        echo "  FAIL: $site has Prometheus rules but runs no Prometheus"
        fail=1
        continue
    fi
    have=$(promtool --version 2>&1 | sed -n 's/^promtool, version \([0-9.]*\).*/\1/p')
    if [[ "$have" != "$version" ]]; then
        echo "  FAIL: promtool is ${have:-unknown}, but $site runs Prometheus $version."
        echo "        Install promtool $version (docs/runbooks/development-environment.md)."
        fail=1
        continue
    fi

    for src in "${sources[@]}"; do
        if out=$(promtool check rules --lint=all --lint-fatal "$WORK/$site/$(basename "$src")" 2>&1); then
            echo "✓ $src"
        else
            echo "✗ $src"
            # promtool reports progress lines too; keep only the failures.
            grep -vE '^Checking |SUCCESS|^[[:space:]]*$' <<< "$out" | sed 's/^/  /'
            fail=1
        fi
        checked=$((checked + 1))
    done

    while IFS= read -r test; do
        # Beside the unwrapped rules, so its rule_files resolve to them.
        cp "$test" "$WORK/$site/"
        if out=$(promtool test rules "$WORK/$site/$(basename "$test")" 2>&1); then
            echo "✓ $test"
        else
            echo "✗ $test"
            echo "$out" | sed 's/^/  /'
            fail=1
        fi
        checked=$((checked + 1))
    done < <(find "sites/$site" -path '*/prometheus-rules/*.test.yaml' | sort)
done

echo "CHECKED $checked rule files and tests"
exit "$fail"
