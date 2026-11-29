package homelab.rendered

import future.keywords.if
import future.keywords.in

# Settings whose silent loss costs something, asserted against chart-rendered
# output (validation step 15). Only that step evaluates this package: these
# objects do not exist in the kustomize build, where step 8 would find nothing.
#
# The failure these catch is a chart upgrade that stops reading a values key.
# The values file still renders cleanly, the pod starts healthy, and the
# setting falls back to a chart default — which is how Loki ran on 744h
# retention for months while its values file said otherwise (#213). So each
# rule asserts the setting is *present* in the rendered object, not what it
# is: the value itself stays reviewable in the HelmRelease, and changing it
# needs no edit here.
#
# Each rule is conditional on the object existing, because not every site runs
# every chart. That means renaming the object would skip its rule silently;
# the names below are the charts' own, and changing one is a chart-values
# change this step exists to be looked at alongside.

# Loki: limits_config is only rendered from `loki.limits_config` (snake_case,
# chart v7+). The v6 spelling `limitsConfig` rendered nothing at all.
deny contains msg if {
	input.kind == "ConfigMap"
	input.metadata.name == "loki"
	config := yaml.unmarshal(input.data["config.yaml"])
	not config.limits_config.retention_period
	msg := "Loki's rendered config has no limits_config.retention_period — the chart is not reading the retention set in sites/akron/monitoring/loki.yaml, so Loki falls back to its default"
}

# Prometheus: without the out-of-order window, samples replayed from a remote
# site's collector WAL after an outage are rejected as out of bounds. Must stay
# in sync with the collectors' wal.max_keepalive_time (base/collector/collector.alloy).
deny contains msg if {
	input.kind == "Prometheus"
	not input.spec.tsdb.outOfOrderTimeWindow
	msg := sprintf(
		"Prometheus %q has no spec.tsdb.outOfOrderTimeWindow — replayed remote-write data from other sites will be rejected after an outage",
		[input.metadata.name],
	)
}

# Every container: each --flag appears once in its rendered args. A chart renders
# flags of its own and appends the values' extraArgs, so a flag in both is passed
# twice, and what happens then depends on the program. Alloy takes the last, so
# the values read as one setting while the process runs another. node-exporter
# exits at start with "flag '...' cannot be repeated" (#745). Set the chart's own
# value, or drop the copy. This is a shape rule rather than a presence rule, but
# it needs the rendered args too. pod_spec is in privileged_image_digest.rego.
deny contains msg if {
	spec := pod_spec(input)
	some c in array.concat(object.get(spec, "containers", []), object.get(spec, "initContainers", []))
	flags := [split(a, "=")[0] | some a in object.get(c, "args", []); startswith(a, "--")]
	some f in {g | some g in flags}
	not f in object.get(repeatable_flags, c.name, set())
	count([x | some x in flags; x == f]) > 1
	msg := sprintf(
		"%s %q container %q passes %s more than once — set it through the chart's own value, not extraArgs",
		[input.kind, input.metadata.name, c.name, f],
	)
}

# Flags their program reads as a list, by container name.
repeatable_flags := {
	# One per DNS name on the webhook's self-signed serving certificate.
	"cert-manager-webhook": {"--dynamic-serving-dns-names"},
}
