#!/bin/bash
# validate-k3s.sh [group...] — runs validation steps and reports a structured summary.
# Each step runs independently; failures do not prevent subsequent steps from running.
# The output is structured so that failures are easy to identify and fix.
#
# Steps are grouped by what they need, one directory each under validate/, so
# a group runs without the others' tools. CI runs each as a job of its own.
# With no arguments every group runs, which is what "validate" means locally.
#   manifests  builds the manifests and checks what would deploy (flux,
#              kustomize, kubeconform, kube-score, conftest, alloy, flate, trivy,
#              promtool)
#   repo       repo invariants no build is needed for (yamllint, shellcheck,
#              stdlib python)
#   python     ruff, the Python tests and the lockfiles (the .venv, ruff, uv)
#
# Conventions for every step:
# - Warnings are errors. A step fails on any finding at any severity. A check
#   that does not apply here gets an explicit exception with a reason
#   (.trivyignore.yaml, a kube-score --ignore-test, a conftest policy change),
#   never a severity floor, which would silently hide the next finding too.
# - Prefer a tool's own line-oriented output (kube-score -o ci, kubeconform
#   -summary, conftest -o tap) over parsing its JSON. SARIF is not the portable
#   answer: trivy buries severity in message text, and kube-score's drops the
#   object name. Trivy has no line format, so it is the one jq query, guarded
#   by SchemaVersion.
# - End with a "CHECKED <n> <noun>" line; see the coverage invariant below.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
VALIDATE_DIR="$SCRIPT_DIR/validate"

# The main checkout's .venv (requirements-dev.txt), found through the git common
# dir so every sibling worktree shares one. CI has none and uses its own python3.
VENV="$(dirname "$(git -C "$SCRIPT_DIR" rev-parse --path-format=absolute --git-common-dir)")/.venv"
[[ -x "$VENV/bin/python3" ]] && export PATH="$VENV/bin:$PATH"
# A directory of this run's own. $TMPDIR is shared by every run on the machine
# (the main checkout, each worktree, each Claude session), and runs that overlap
# would otherwise read each other's k3s-built-<site>.yaml (#495). A caller that
# sets it owns it: the weekly chart-source audit in validate.yml reads the
# built and rendered output afterwards.
K3S_BUILD_DIR="${K3S_BUILD_DIR:-$(mktemp -d)}" || exit 1
mkdir -p "$K3S_BUILD_DIR" || exit 1
export K3S_BUILD_DIR

PASS=0
FAIL=0
SKIP=0
declare -a RESULTS

run_step() {
    local name="$1"
    local script="$2"

    echo ""
    echo "================================================================"
    echo "=== VALIDATION: $name ==="
    echo "================================================================"

    local output
    output=$(bash "$script" 2>&1)
    local exit_code=$?

    echo "$output"

    # Coverage invariant. Every step ends with "CHECKED <n> <noun>" saying how
    # many things it actually looked at, and a step that looked at nothing is a
    # failure regardless of its exit code.
    #
    # This exists because the pipeline discovers its own work: sites come from a
    # sites/*/ glob, layers from the Flux Kustomization objects. Discovery
    # returning empty makes every per-site loop iterate zero times and exit 0 —
    # five steps report PASS having validated nothing. Same shape of bug as a
    # scan whose file matcher stops matching, or an over-broad --skip-dirs.
    # One check here covers all of them, and covers steps added later for free.
    local checked
    checked=$(grep -oE '^CHECKED [0-9]+' <<< "$output" | tail -1 | awk '{print $2}')
    if [[ -z "$checked" ]]; then
        echo "[FAIL] $name — step printed no CHECKED line (see the coverage invariant in validate-k3s.sh)"
        RESULTS+=("FAIL  $name (no CHECKED line)")
        ((FAIL++))
        return 1
    fi
    if [[ "$checked" -eq 0 ]]; then
        echo "[FAIL] $name — checked 0 items; nothing was validated"
        RESULTS+=("FAIL  $name (checked nothing)")
        ((FAIL++))
        return 1
    fi

    if [[ $exit_code -eq 0 ]]; then
        echo "[PASS] $name"
        RESULTS+=("PASS  $name")
        ((PASS++))
        return 0
    else
        echo "[FAIL] $name (exit code: $exit_code)"
        RESULTS+=("FAIL  $name")
        ((FAIL++))
        return 1
    fi
}

skip_step() {
    local name="$1"
    local reason="$2"
    echo ""
    echo "================================================================"
    echo "=== VALIDATION: $name ==="
    echo "================================================================"
    echo "[SKIP] $name — $reason"
    RESULTS+=("SKIP  $name ($reason)")
    ((SKIP++))
}

group_manifests() {
    local VALIDATE_DIR="$VALIDATE_DIR/manifests"

    # Step 2: Flux build — gates kustomize build and all downstream steps
    if run_step "Flux Build" "$VALIDATE_DIR/02-flux-build.sh"; then
        flux_build_ok=true
    else
        flux_build_ok=false
    fi

    if [[ "$flux_build_ok" == true ]]; then
        # Step 3: Kustomize build — gates schema, best practices, variable refs, conftest
        if run_step "Kustomize Build" "$VALIDATE_DIR/03-kustomize-build.sh"; then
            build_ok=true
        else
            build_ok=false
        fi

        if [[ "$build_ok" == true ]]; then
            run_step "Schema Validation" "$VALIDATE_DIR/04-schema-validate.sh"
            run_step "Best Practices" "$VALIDATE_DIR/05-best-practices.sh"
            run_step "Variable References" "$VALIDATE_DIR/07-variable-check.sh"
            run_step "Policy (conftest)" "$VALIDATE_DIR/08-conftest.sh"
            run_step "CRD Availability" "$VALIDATE_DIR/11-crd-availability.sh"
            run_step "Alloy Configs" "$VALIDATE_DIR/12-alloy-config.sh"
        else
            skip_step "Schema Validation" "kustomize build failed"
            skip_step "Best Practices" "kustomize build failed"
            skip_step "Variable References" "kustomize build failed"
            skip_step "Policy (conftest)" "kustomize build failed"
            skip_step "CRD Availability" "kustomize build failed"
            skip_step "Alloy Configs" "kustomize build failed"
        fi
    else
        skip_step "Kustomize Build" "flux build failed"
        skip_step "Schema Validation" "flux build failed"
        skip_step "Best Practices" "flux build failed"
        skip_step "Variable References" "flux build failed"
        skip_step "Policy (conftest)" "flux build failed"
        skip_step "CRD Availability" "flux build failed"
        skip_step "Alloy Configs" "flux build failed"
    fi

    # Step 6: Security scan — independent; here because it scans the manifests
    # with the trivy step 16 needs anyway
    run_step "Security Scan" "$VALIDATE_DIR/06-security-scan.sh"

    # Step 15: Chart render — independent (flate reads the repo itself, with its
    # own postBuild substitution; it does not use step 3's build output). Gates
    # steps 16 and 20, which read what it rendered.
    if run_step "Chart Render" "$VALIDATE_DIR/15-chart-render.sh"; then
        run_step "Rendered Security Scan" "$VALIDATE_DIR/16-rendered-security-scan.sh"
        run_step "Prometheus Rules" "$VALIDATE_DIR/20-prometheus-rules.sh"
    else
        skip_step "Rendered Security Scan" "chart render failed"
        skip_step "Prometheus Rules" "chart render failed"
    fi
}

group_repo() {
    local VALIDATE_DIR="$VALIDATE_DIR/repo"
    run_step "YAML Lint" "$VALIDATE_DIR/01-yaml-lint.sh"
    # Reads the repo, not the build output
    run_step "Dependency Coverage" "$VALIDATE_DIR/09-dependabot-coverage.sh"
    run_step "Secrets Encrypted" "$VALIDATE_DIR/10-secrets-encrypted.sh"
    run_step "Pi-hole Secret Pairs" "$VALIDATE_DIR/14-pihole-secret-pairs.sh"
    run_step "Shellcheck" "$VALIDATE_DIR/19-shellcheck.sh"
}

group_python() {
    local VALIDATE_DIR="$VALIDATE_DIR/python"
    run_step "Python Tests" "$VALIDATE_DIR/13-python-tests.sh"
    run_step "Python Lint" "$VALIDATE_DIR/18-python-lint.sh"
    # Reads requirements*.in
    run_step "Requirements Lockfiles" "$VALIDATE_DIR/17-requirements-lock.sh"
}

groups=("$@")
[[ ${#groups[@]} -eq 0 ]] && groups=(manifests repo python)
for g in "${groups[@]}"; do
    case "$g" in
        manifests|repo|python) ;;
        *) echo "unknown group: $g (expected manifests, repo or python)" >&2; exit 2 ;;
    esac
done
for g in "${groups[@]}"; do "group_$g"; done

# Summary
echo ""
echo "================================================================"
echo "=== VALIDATION SUMMARY ==="
echo "================================================================"
for r in "${RESULTS[@]}"; do
    echo "  $r"
done
echo ""
echo "  Passed: $PASS  Failed: $FAIL  Skipped: $SKIP"
echo "================================================================"

if [[ $FAIL -gt 0 ]]; then
    exit 1
fi
