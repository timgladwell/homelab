"""scripts/dep-review.sh: wrong_package, driven through bash.

The links are the ones Renovate embedded in real PRs, so each test is a case
the check has met: a true catch must keep warning, and a chart released from
its own app's repository must not.
"""

import pathlib
import subprocess
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "dep-review.sh"


def warnings(dependency, notes):
    """The WRONG PACKAGE lines wrong_package prints for these notes."""
    result = subprocess.run(
        # $0 is "bash", not the script, so its source guard sees a source, not a run.
        ["bash", "-c", 'source "$1" && wrong_package "$2" "$3"', "bash", str(SCRIPT), dependency, notes],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.splitlines()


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


if __name__ == "__main__":
    unittest.main()
