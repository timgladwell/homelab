# Traefik

## Upgrade checklist

For any Traefik Helm chart version bump:

1. **Read the chart release notes** ([traefik-helm-chart releases](https://github.com/traefik/traefik-helm-chart/releases)) for the versions between the old and new chart version. Note any breaking changes — values renames/restructuring, provider renames, default changes.

2. **Cross-reference each breaking change against `base/traefik/helmrelease.yaml`** — most chart-level breaking changes don't apply since this repo only sets a small subset of values (resources, service, deployment, ingressRoute, ports, providers, additionalArguments, logs). Grep the changed value paths against the file directly rather than guessing.

3. **Check whether the Traefik app version changed** (`appVersion` in the chart, shown in the release notes). If it's a new minor/major (not just a patch), read the [Traefik migration guide](https://doc.traefik.io/traefik/migration/v3/) for that version.

4. **Check for CRD changes**, regardless of whether the chart or app version moved. Diff the CRD definitions between the old and new Traefik app version:
   ```bash
   diff <(curl -s https://raw.githubusercontent.com/traefik/traefik/v<OLD>/docs/content/reference/dynamic-configuration/kubernetes-crd-definition-v1.yml) \
        <(curl -s https://raw.githubusercontent.com/traefik/traefik/v<NEW>/docs/content/reference/dynamic-configuration/kubernetes-crd-definition-v1.yml)
   ```
   If there's a diff, apply the new CRDs per the [general process](helm-crd-upgrades.md#general-process) before merging.

5. **Gateway API CRDs** — only relevant if using the Gateway API provider, which this cluster does not use.

6. **Observability.** Follow [Planning a Workload's Observability](workload-observability.md): its pre-checks before merging, its post-checks after.

7. **Read the new pod's startup log.** A release adds warnings for options that are unset. In Loki, after the rollout:

   ```logql
   {namespace="traefik"} |~ "ERR|FTL|WRN" !~ "HTTP/[12]"
   ```

   Traefik's levels are ANSI-coloured: the letter before `WRN` is the `m` that ends the colour code. A word boundary (`\bWRN\b`) therefore never matches, and finds nothing on a pod full of errors. The second filter drops access-log lines, whose paths can contain any of these letters.

   Expect no lines except `A new release of Traefik has been found`, which appears once a newer version is out, and the "not post-quantum" warnings, which are #861. Any other warning names an option to set. Decide it, or record in `base/traefik/helmrelease.yaml` why the default stands.
