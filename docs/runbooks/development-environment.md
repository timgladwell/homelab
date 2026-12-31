# Setting Up a Development Environment

Everything needed to change this repo and validate the change locally. Nothing
here touches a cluster.

## Pre-checks

- A clone of the repo, and `gh` authenticated.
- The age private key for each site whose secrets you will edit. Secrets are
  encrypted per site (`.sops.yaml`), so you only need the keys for the sites you
  touch.

## Steps

1. **Install the validation tools** at the versions pinned in
   `.github/workflows/validate.yml`, which is what CI runs: `flux`, `kustomize`,
   `kubeconform`, `kube-score`, `trivy`, `conftest`, `yamllint`, `alloy`,
   `promtool`, `flate`, `helm`, `uv`, `ruff`, `shellcheck` and `python3`, plus `sops` and `age`. `helm` is not pinned:
   step 15 only reads chart metadata with it, and CI uses the runner's.
   - `promtool` from the Prometheus release the kube-prometheus-stack chart
     deploys; step 20 names the version if yours differs. Homebrew's
     `prometheus` carries only the latest, so install the release instead. Check
     the download against the release's `sha256sums.txt`:

     ```bash
     v=3.16.0   # the version step 20 asks for
     a=darwin-$(uname -m | sed 's/x86_64/amd64/')
     curl -fsSLO "https://github.com/prometheus/prometheus/releases/download/v$v/prometheus-$v.$a.tar.gz"
     curl -fsSLO "https://github.com/prometheus/prometheus/releases/download/v$v/sha256sums.txt"
     grep "prometheus-$v.$a.tar.gz" sha256sums.txt | shasum -a 256 -c
     tar -xzf "prometheus-$v.$a.tar.gz" --strip-components=1 "prometheus-$v.$a/promtool"
     mv promtool ~/.local/bin/
     ```

     After a chart upgrade that moves Prometheus, step 20 fails until this is
     rerun with the new version.
   - The `flux` pin tracks what the clusters run, not the newest release; see
     [Flux Upgrades](flux-upgrades.md).
   - `brew install grafana/grafana/alloy` — plain `brew install alloy` is an
     unrelated package.
   - `brew install --cask flate`. Its pin is the `home-operations/flate/action@v…`
     ref in `validate.yml` and `render-diff.yml`, not a variable. The cask carries
     only the latest release, so when Dependabot moves the ref, `brew upgrade
     --cask flate` and check that `flate --version` matches it. Nothing checks
     this locally: a stale copy still renders, and its warnings can differ
     from CI's.
   - `yamllint`, `uv`, `ruff` and `shellcheck` through pipx (`brew install pipx`, then
     `pipx ensurepath` once), as CI installs them. Homebrew only carries the
     latest release of each, not the pin, so uninstall a Homebrew copy
     (`brew uninstall yamllint uv ruff shellcheck`). From the checkout:

     ```bash
     pipx install "yamllint==$(sed -n 's/^ *YAMLLINT_VERSION: *//p' .github/workflows/validate.yml)"
     pipx install "uv==$(sed -n 's/^ *UV_VERSION: *//p' .github/workflows/validate.yml)"
     pipx install "ruff==$(sed -n 's/^ *RUFF_VERSION: *//p' .github/workflows/validate.yml)"
     pipx install "shellcheck-py==$(sed -n 's/^ *SHELLCHECK_VERSION: *//p' .github/workflows/validate.yml)"
     ```

     pipx gives each its own venv and links the command into `~/.local/bin`,
     so one install serves the main checkout and every worktree, and the
     validation steps call it by name as before; neither goes into `.venv`.
     When Renovate moves a pin, rerun its line with `--force`. Steps 1
     (`yamllint`), 17 (`uv`), 18 (`ruff`) and 19 (`shellcheck`) fail on a copy that doesn't match its pin, and
     print the command that fixes it.
     `uv`'s, `ruff`'s and `shellcheck-py`'s wheels are standalone binaries, so a Homebrew Python
     upgrade does not stop them running; `yamllint` runs on pipx's Python, and
     `pipx reinstall yamllint` repairs it if an upgrade breaks it.
   - The Python libraries the scripts import (`requirements-dev.txt`), into a
     venv in the main checkout. `validate-k3s.sh` uses it from every worktree,
     with nothing to activate:

     ```bash
     python3 -m venv .venv
     PYYAML_FORCE_LIBYAML=0 .venv/bin/pip install --require-hashes -r requirements-dev.txt
     ```

     `PYYAML_FORCE_LIBYAML=0` builds pure-Python PyYAML where there is no
     wheel, as for a newly released Python, and is ignored where there is one.
     A venv is tied to the interpreter that made it, so after an upgrade moves
     `python3` to a new minor (3.14 → 3.15), delete `.venv` and repeat both
     lines. When `requirements-dev.txt` changes,
     repeat the second.

     Installing into the system or Homebrew interpreter instead
     (`pip install --break-system-packages`, or `--user`) is a last resort.
     It mixes pip's files with the package manager's, so the next
     `brew upgrade` can overwrite or orphan them. What the scripts import then
     depends on that machine's history, not on `requirements-dev.txt`. A venv
     can always be deleted and rebuilt to a known state.

2. **Install the git hooks**, which refuse a commit or push containing an
   unencrypted secret:

   ```bash
   ./scripts/setup-git-hooks.sh
   ```

   CI repeats the check (validation step 10), since hooks can be skipped.

3. **Point `sops` at your keys.** `SOPS_AGE_KEY_FILE` defaults to
   `~/.config/sops/age/keys.txt`; put each site key you hold there. Edit secrets
   only through the helper, which decrypts, opens an editor and re-encrypts:

   ```bash
   ./scripts/secrets-helper.sh edit sites/<site>/<layer>/<name>-secret.sops.yaml
   ./scripts/secrets-helper.sh view <file>
   ./scripts/secrets-helper.sh encrypt <file>     # a new plaintext file, in place
   ```

## Working on a change

**Work in a sibling worktree** for anything beyond the main checkout:

```bash
git worktree add ../homelab.worktrees/<branch-with-slashes-as-dashes> -b <branch> origin/main
```

Never nest one inside the repo. Validation lints and scans the whole tree and
`find`s its way around, so a nested copy of `base/`, `sites/` and `clusters/`
is scanned twice, and the doubled `CHECKED` counts break the coverage
invariant. A worktree in a temp directory is hard to find when it needs
signing or review, and a temp purge leaves a registration for
`git worktree prune`. The main checkout stays an ordinary clone, since
worktrees share its hooks, config and `.venv`.

**Changing a Python dependency.** Each `requirements*.in` lists a program's
direct dependencies without versions, and the `requirements*.txt` beside it is
compiled from it with `uv`: every version the install needs, transitive ones
included, each with hashes. Never edit a `.txt` by hand. Edit the `.in`, then:

```bash
./scripts/compile-requirements.sh
```

That re-locks and keeps every version already pinned. Pins otherwise move
through Renovate, whose `pip-compile` manager re-runs the command in each
lockfile's header, so don't remove that header; there is no manual
upgrade command. To hold a dependency back, constrain it in the `.in`
(`requests<2.34  # why, #issue`) and re-lock. Validation step 17 fails when a
lockfile doesn't match its `.in`, or when the installed `uv` isn't the version
`validate.yml` pins. It also fails on a release younger than `exclude-newer` in
`pyproject.toml`, which says how to override that for an urgent fix. After a
lockfile changes, repeat the `pip install` above.

The tests run what the sync Job runs: `requirements-dev.in` includes
`base/pihole-sync/requirements.in` and is constrained to that program's
lockfile, so the two can't pin different versions of a shared package. That
lockfile is also what the Job installs, so a change to it re-runs the Job.

**Validate everything** — the same steps CI runs, per site:

```bash
./scripts/validate-k3s.sh
```

Or one group of them, as each CI job does: `manifests` (build, schema,
policy, chart render, the trivy scans, Prometheus rules), `repo` (yamllint, shellcheck and the
repo invariants) or `python` (tests and lockfiles). A Python-only change needs only
`./scripts/validate-k3s.sh python`, which needs none of the cluster tools.

**Build one layer or component** while iterating. Plain `kustomize build` does
not substitute `${VAR}` placeholders; the full pipeline does.

```bash
kustomize build sites/akron/infrastructure/
kustomize build base/dns/
```

**Read rendered charts.** Every other step stops at the `HelmRelease`, so this
is the only place Prometheus, Grafana, Loki and the Alloys are visible as
workloads:

```bash
flate build hr -p clusters/akron                      # every chart-rendered object
flate diff all -p clusters/akron --base origin/main \
    --supply clusters/akron/flux-system/gotk-sync.yaml   # what this branch changes
```

Without `--supply`, `flate diff` fails with `Kustomization
flux-system/flux-system not found` for any change outside `flux-system/`:
`.github/scripts/render-diff.sh` explains why.

`flate diff` leaves out Secrets and CRDs by default. Add `--skip-kinds Secret` to
see what a change does to CRDs.

Every PR also gets the `flate diff` as a comment, and its *Render diff* check
fails when flate cannot render. Use `flate`, not `flux-local`,
which is deprecated and segfaults on current Flux.

**Test an alert rule.** A test is a `<name>.test.yaml` beside the rules it
tests, in `sites/akron/monitoring-config/prometheus-rules/`, and step 20 runs
every one with `promtool test rules`. It names the rule files it needs as
they're named there, feeds input series, and states what fires when, with
which labels and annotations
([format](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/)):

```yaml
rule_files: [sites.yaml]
evaluation_interval: 1m
tests:
  - interval: 1m
    input_series:
      - series: 'some_metric{site="eastbank"}'
        values: '1x29 _x50'          # 30 samples, then 50 minutes of silence
    alert_rule_test:
      - eval_time: 45m
        alertname: SomeAlert
        exp_alerts:
          - exp_labels: {site: eastbank, severity: critical}
```

Test the edges that matter: when it starts firing (`for:`), when it stops
(`keep_firing_for:`), and an input that must not fire. Run step 20 alone after
step 15 has rendered (it reads the Prometheus version from the render):

```bash
./scripts/validate/manifests/15-chart-render.sh && ./scripts/validate/manifests/20-prometheus-rules.sh
```

**Review a chart bump by the app it deploys, not the chart.** A chart's release
notes and Renovate's compare link describe the chart repository, which may
not be where the app lives: a chart can be published from a repository
that holds none of its app's code. Find the image tag the bump renders in the
`flate diff`, then read that project's changelog for the range. A diff that
changes only the chart's version string means the app did not move; find out
why before merging. Step 15 fails a chart that renders none of its own
`appVersion`, and a weekly audit flags sources that redirect or have stopped
releasing (`scripts/chart_sources.py`).

If `flate diff` fails with
`core.repositoryformatversion does not support extension: worktreeconfig`,
something has set git's `extensions.worktreeConfig`, which go-git cannot open;
`git config --unset extensions.worktreeConfig` clears it. `flate build` is
unaffected.

**Check an Alloy config** while editing it. `alloy fmt` checks one file's
syntax. A local `alloy validate` fails on `${VAR}` placeholders, and on a
collector file that uses components from the files beside it; validation
step 12 checks each site's hydrated, assembled config properly.

```bash
alloy fmt base/collector/kubernetes.alloy
```

**Run the Python tests and lint** while iterating. The tests cover the
programs that ship (Python beside a `kustomization.yaml`) and the repo's own
tooling. They are `unittest`-style classes, run by pytest (config in
`pyproject.toml`):

```bash
.venv/bin/python3 -m pytest              # from the main checkout's .venv; in a worktree, ../../homelab/.venv
.venv/bin/python3 -m pytest --lf -x      # only what failed last time, stopping at the first failure
.venv/bin/python3 -m pytest -k landing   # tests whose name matches
ruff check --fix . && ruff format .      # what step 18 checks, fixed in place
```

## Post-checks

`./scripts/validate-k3s.sh` ends with every step `PASS`, and `git status` shows
no `*secret*.yaml` without `sops:` metadata.
