"""scripts/dep-review.sh: wrong_package and pr_range, driven through bash.

The links are the ones Renovate embedded in real PRs, so each test is a case
the check has met: a true catch must keep warning, and a chart released from
its own app's repository must not.
"""

import pathlib
import subprocess
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "dep-review.sh"


def call(function, *args):
    """What the script's <function> prints for these arguments."""
    result = subprocess.run(
        # $0 is "bash", not the script, so its source guard sees a source, not a run.
        ["bash", "-c", f'source "$1" && shift && {function} "$@"', "bash", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def warnings(dependency, notes):
    """The WRONG PACKAGE lines wrong_package prints for these notes."""
    return call("wrong_package", dependency, notes).splitlines()


def version_range(title, body=""):
    """The range pr_range reads off a PR's title and body."""
    return call("pr_range", title, body).rstrip("\n")


class WrongPackage(unittest.TestCase):
    """Which release links in a bot's notes count as another package's."""

    def test_chart_tagged_in_its_apps_repo_passes(self):
        """#878: grafana/alloy tags its chart helm-chart/X, in an autolink."""
        notes = (
            "<https://github.com/grafana/alloy/releases/tag/helm-chart/1.16.1>\n"
            "[alloy-1.16.1](https://redirect.github.com/grafana/helm-charts/releases/tag/alloy-1.16.1)"
        )
        self.assertEqual(warnings("alloy", notes), [])

    def test_another_charts_notes_warn(self):
        """#726: pyroscope's notes on an alloy bump, from both repos."""
        notes = (
            "<https://github.com/grafana/pyroscope/releases/tag/pyroscope-1.16.0>\n"
            "[v1.16.0](https://redirect.github.com/grafana/helm-charts/releases/tag/pyroscope-1.16.0)"
        )
        self.assertEqual(
            warnings("alloy", notes),
            [
                "> ⚠ WRONG PACKAGE? release `grafana/helm-charts` `pyroscope-1.16.0` does not name `alloy`",
                "> ⚠ WRONG PACKAGE? release `grafana/pyroscope` `pyroscope-1.16.0` does not name `alloy`",
            ],
        )

    def test_only_the_other_charts_release_warns(self):
        """#636: kube-state-metrics' own release passes, snmp-exporter's warns."""
        notes = (
            "[`v9.0.1`](https://redirect.github.com/prometheus-community/helm-charts/releases/tag/kube-state-metrics-9.0.1)\n"
            "[`v9.0.0`](https://redirect.github.com/prometheus-community/helm-charts/releases/tag/prometheus-snmp-exporter-9.0.0)"
        )
        self.assertEqual(
            warnings("kube-state-metrics", notes),
            [
                (
                    "> ⚠ WRONG PACKAGE? release `prometheus-community/helm-charts` `prometheus-snmp-exporter-9.0.0`"
                    " does not name `kube-state-metrics`"
                )
            ],
        )

    def test_plain_version_and_owner_prefix_pass(self):
        """A single project's vX.Y.Z tag passes; only the name after / is matched."""
        notes = "[v2.10.2](https://redirect.github.com/fluxcd/flux2/releases/tag/v2.10.2)"
        self.assertEqual(warnings("fluxcd/flux2", notes), [])

    def test_no_links_no_warnings(self):
        """Notes without release links, such as a Dependabot body, print nothing."""
        self.assertEqual(warnings("uv", "Bumps uv from 0.13.13 to 0.13.14."), [])


class PrRange(unittest.TestCase):
    """The version range a re-run compares to decide on re-triage (#892)."""

    def test_dependabot_title(self):
        """#890: Dependabot names the range only in its title."""
        title = "build(deps): Bump ozark-connect/network-optimizer from 2.11.7 to 2.12.2 in /sites/eastbank/apps"
        self.assertEqual(version_range(title), "ozark-connect/network-optimizer 2.11.7 → 2.12.2")

    def test_renovate_table_ignores_pending(self):
        """#882: the Pending column is not part of the range."""
        body = (
            "| Package | Type | Update | Change | Pending |\n"
            "|---|---|---|---|---|\n"
            "| [loki](https://grafana-community.github.io/helm-charts) ([source](https://redirect.github.com/"
            "grafana-community/helm-charts)) | HelmChart | major | `21.6.5` → `22.0.1` | `22.1.1` (+1) |\n"
        )
        self.assertEqual(version_range("chore(deps): update helm release loki to v22", body), "loki 21.6.5 → 22.0.1")

    def test_renovate_group_and_later_tables(self):
        """Every row of the first table, sorted; a table in the notes below is not read."""
        body = (
            "| Package | Change |\n|---|---|\n"
            "| [ruff](https://docs.astral.sh/ruff) | `0.17.6` → `0.17.7` |\n"
            "| [uv](https://pypi.org/project/uv/) | `0.13.13` → `0.13.15` |\n"
            "\n### Release Notes\n\n| [other](x) | `1.0.0` → `2.0.0` |\n"
        )
        self.assertEqual(
            version_range("chore(deps): update python tools", body), "ruff 0.17.6 → 0.17.7; uv 0.13.13 → 0.13.15"
        )

    def test_unreadable_is_empty(self):
        """A grouped Dependabot PR reads as nothing, which re-triages."""
        self.assertEqual(version_range("Bump the actions group across 1 directory with 2 updates"), "")


if __name__ == "__main__":
    unittest.main()
