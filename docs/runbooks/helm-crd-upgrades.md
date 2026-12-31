# Helm Chart Upgrades with CRD Changes

## Background

CRDs live on the cluster outside the image, outlast it, and can't be rolled back by Flux. Whether a version bump updates them depends on how the component ships them:

- **In a chart's `crds/` directory**, its own or a subchart's: Helm installs them once and never updates them. Flux does the same unless the `HelmRelease` sets `upgrade.crds`, whose default is `Skip`. New CRDs aren't added on an upgrade either.
- **As chart templates**: they are ordinary chart objects, so every upgrade applies them. `upgrade.crds` has no effect on them.
- **As plain manifests in this repo**: Flux applies whatever is committed.

`upgrade.crds: CreateReplace` would automate the first kind. It is left unset on the charts below that need a manual apply, so that a breaking CRD change gets an explicit review.

## Who applies each component's CRDs

| Component | How it ships them | Who applies a change | Upstream CRDs at a version |
|---|---|---|---|
| Traefik | chart `crds/` | **By hand, before merging** ([Traefik](traefik-upgrades.md)) | `https://raw.githubusercontent.com/traefik/traefik/v<APP>/docs/content/reference/dynamic-configuration/kubernetes-crd-definition-v1.yml` |
| kube-prometheus-stack | subchart `crds/` | **By hand, before merging** ([kube-prometheus-stack](kube-prometheus-stack-upgrades.md)) | `https://github.com/prometheus-operator/prometheus-operator/releases/download/v<OPERATOR>/stripped-down-crds.yaml` |
| Alloy (`collector`, `node-log-reader`) | subchart `crds/`: `PodLogs` only | Nobody. Installed once, never updated, and no apply is needed while nothing here creates a `PodLogs` | The chart's own copy |
| cert-manager | chart templates (`crds.enabled: true`) | Flux, with the chart | `https://github.com/cert-manager/cert-manager/releases/download/v<APP>/cert-manager.crds.yaml` |
| MetalLB | subchart templates | Flux, with the chart | `https://raw.githubusercontent.com/metallb/metallb/v<APP>/config/manifests/metallb-native.yaml` |
| Flux | `gotk-components.yaml` | Flux, from the bump PR itself ([Flux Upgrades](flux-upgrades.md#flux-crds-need-no-manual-step)) | The PR's own diff |
| system-upgrade-controller | `base/system-upgrade-controller/crd.yaml` | Flux, but only once that file is updated: Dependabot's PR moves the image alone | `https://github.com/rancher/system-upgrade-controller/releases/download/v<VERSION>/crd.yaml` |
| Gateway API | k3s's packaged `gateway-api-crd` chart | k3s, when the node upgrades | The chart version in k3s's `manifests/gateway-api-crd.yaml` at the release's tag |

Loki's chart has CRDs only in its `rollout-operator` subchart, which is off by default and not enabled here, so none are installed. The kube-state-metrics, prometheus-node-exporter and Unpoller charts ship none.

## Finding what changed

The render-diff comment on a PR leaves CRDs out, so a clean diff there says nothing about them. Compare two sources, because a chart can lag the application it deploys: a Traefik release can change its CRDs while the chart ships the same copies in both versions.

1. **The chart's own copies**, templates included. Each hunk header names the CRD it falls in:

   ```bash
   crd_diff() {  # crd_diff <chart> <repo-url> <old> <new>
     local d v; d=$(mktemp -d)
     for v in "$3" "$4"; do
       helm pull "$1" --repo "$2" --version "$v" --untar --untardir "$d/$v" || return 2
       find "$d/$v" -name '*.yaml' -exec grep -l '^kind: CustomResourceDefinition' {} + |
         sort | xargs cat > "$d/$v.yaml"
     done
     wc -l "$d/$3.yaml" "$d/$4.yaml"
     diff -u -F '^  name: ' "$d/$3.yaml" "$d/$4.yaml"
   }
   crd_diff traefik https://traefik.github.io/charts <OLD> <NEW>
   ```

   The line counts show that there was something to compare. Two empty files mean the chart ships no CRDs.

2. **The upstream CRDs**, at the application versions the two charts deploy (`appVersion`), from the table's last column:

   ```bash
   diff <(curl -sfL <url at OLD>) <(curl -sfL <url at NEW>)
   ```

   A URL that doesn't load compares as empty, so check that both do before reading no output as "unchanged".

**For a CRD file committed here** (system-upgrade-controller), compare the file itself with upstream at the new version instead. Dependabot moves the image and never the file, so the file can already be behind, and comparing upstream's old and new versions would miss that:

```bash
diff <(curl -sfL https://github.com/rancher/system-upgrade-controller/releases/download/v<NEW>/crd.yaml) \
     base/system-upgrade-controller/crd.yaml
```

If the schema differs, replace the file with upstream's in the bump PR, so Flux applies both together. If only descriptions differ, it can wait.

## General process

For the components the table marks *by hand*. The others need steps 1 and 2 only, plus the settling time below, because a CRD change loads the cluster whoever applies it.

1. **Read the chart's upgrade guide** before merging any Renovate PR for a major or minor version bump.
2. **Identify CRD changes** as in [Finding what changed](#finding-what-changed), and read the migration guide or changelog entry for each.
3. **Apply updated CRDs** using server-side apply (safer than client-side for CRDs):
   ```bash
   kubectl apply --server-side --force-conflicts -f <crd-url-or-file>
   ```
   - `--server-side`: the API server computes the merge, which is more correct for complex schemas.
   - `--force-conflicts`: overwrites fields owned by another manager (e.g. a previous `kubectl apply` or Flux), preventing the update from being blocked by field ownership conflicts.
4. **Wait for the apply to settle** (see below), then **merge the Renovate PR**. Flux reconciles the `HelmRelease` and runs the equivalent of `helm upgrade` automatically. You do not need to run `helm` commands directly.

**Observability:** an upgrade can change what the component emits. Before merging, follow the pre-checks in [Planning a Workload's Observability](workload-observability.md); after merging, its post-checks.

Chart-specific steps: [Traefik](traefik-upgrades.md), [kube-prometheus-stack](kube-prometheus-stack-upgrades.md).

## What a CRD apply does to the cluster

A CRD apply is not a quiet schema change. It causes real load, and the dashboards show it.

- **kube-state-metrics rebuilds its custom-resource stores.** KSM runs with `customResourceState` for the Flux `gotk_*` metrics (`base/collector/kube-state-metrics.yaml`), and it watches CRD discovery. **Every** CRD change makes it reload all four Flux stores, not only changes to the Flux CRDs. A 10-CRD apply is about ten rebuilds in a few seconds. On 2026-10-01 this raised KSM's RSS from 40 to 86 MiB, which put it at about 99% of its 128Mi limit with page cache included. That shows red on Estate overview's *Containers above 80% of their memory limit* panel. It also kept KSM's CPU throttled at its 100m limit.
- **The API server gets busy, and KSM can get killed for it.** KSM's `/livez` liveness endpoint checks the API server. While the API server was busy with the update, KSM logged `Failed to contact API server for /livez`, failed its liveness probe, and restarted three times (last terminated reason `Error`, not `OOMKilled`). The node's major page faults and CPU rose at the same time. Nearly all the faults were outside pod containers, and `k3s-server` had the most of any process. Both went back to near baseline within a few minutes of the rollout finishing. Not every apply does this: the operator's 10 CRDs applied on 2026-11-16 (#691) left KSM running, with no restart and one missed scrape. What decides which happens is unknown, so expect either.

This is why step 4 says wait. If you apply and merge together, the CRD's effects and the chart's rollout overlap on the same panels, and you cannot tell which caused what.

## Breaking changes to check beyond CRDs

Not all breaking changes are CRD-related. Also check the chart's changelog for:
- **Values restructuring** — fields moved, renamed, or re-nested under new keys (requires updating `values:` in the `HelmRelease`)
- **Provider or feature renames** — keys that silently have no effect if not updated
- **An option an accepted trivy finding says is missing** — read the release's entries in `scripts/trivy-accepted-findings.txt`. Several are accepted only because the chart had no value to fix them (Grafana's sidecar RBAC, for one). Validation step 16 already fails when a bump makes an accepted finding stop firing; it cannot tell that a finding which still fires has become fixable.
