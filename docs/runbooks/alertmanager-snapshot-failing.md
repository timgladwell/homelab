# Resolving AlertmanagerSnapshotFailing

`AlertmanagerSnapshotFailing` means Alertmanager at Akron can't save its state
to its volume. Every 15 minutes it writes two snapshots to
`/alertmanager` on a `local-path` volume, and this alert fires after two failed
attempts within an hour. The rule is in
`sites/akron/monitoring-config/prometheus-rules/alerting.yaml`. Its `snapshot`
label says which file is failing:

| `snapshot` | Holds | Lost on the next pod recreation |
|---|---|---|
| `nflog` | What has been sent to each receiver | `[RESOLVED]`s for alerts that resolve while the pod is replaced; firing alerts may be sent again |
| `silences` | Silences | Silences set since the last good snapshot |

Both failing at once points at the volume, not either file.

**Nothing is lost while the pod keeps running:** Alertmanager still holds both
in memory, and alerts reach Slack. The risk is to the next deploy that
recreates the pod, so hold off on merging changes to kube-prometheus-stack until
this is resolved.

## Pre-checks

1. **Read the error.** Alertmanager logs the cause with each failure:

   ```sh
   kubectl -n monitoring logs alertmanager-kube-prometheus-stack-alertmanager-0 -c alertmanager \
     | grep -i "maintenance failed\|snapshot failed"
   ```

   `no space left on device`, `read-only file system` and `permission denied`
   each lead to a step below.
2. **Was anything just changed?** A change to Alertmanager's `storage` in
   `kube-prometheus-stack.yaml`, a chart upgrade, or work on the node's disk is
   the first suspect.

## Steps

### `no space left on device`

`local-path` doesn't enforce the claim's size, so this is the node's disk, not
the volume:

```sh
df -h /var/lib/rancher/k3s/storage    # local-path's default, which Akron uses
```

Free space as for any full disk. Prometheus and Loki share it.

### `read-only file system`

The kernel remounts a filesystem read-only after I/O errors. That is the SSD,
so follow [Drive Health (SMART) on a USB-Attached SSD](disk-health.md) before
anything else, and check `dmesg` for the errors that caused it.

### `permission denied`

Alertmanager's group can no longer write to its data directory. That is the
volume's `alertmanager-db` subdirectory, which the operator mounts at
`/alertmanager`, not the volume's top directory. Read the group from the pod,
and the path from the PV: the storage directory needs `sudo` even to list, so
a glob finds nothing.

```sh
kubectl -n monitoring exec alertmanager-kube-prometheus-stack-alertmanager-0 -c alertmanager -- id -g
PV=$(kubectl -n monitoring get pvc alertmanager-kube-prometheus-stack-alertmanager-db-alertmanager-kube-prometheus-stack-alertmanager-0 -o jsonpath='{.spec.volumeName}')
D=$(kubectl get pv "$PV" -o jsonpath='{.spec.hostPath.path}{.spec.local.path}')
sudo stat -c '%a %A %g %n' "$D" "$D/alertmanager-db"
```

If the group matches `id -g` and lacks write, `sudo chmod g+w` on that
directory, and on the top directory if that lost it too. Don't set a whole mode:
it comes from `local-path` and the kubelet's `fsGroup` handling, neither of
which this repo pins. If the group doesn't match, the volume was mounted for a
different pod spec; that is a reset, below.

### When a change of mode doesn't fix it

Recreating the volume gives a fresh directory, but loses everything since the
last good snapshot: Alertmanager's only copy of it is in the running pod. That
includes the record that this alert's `[FIRING]` was sent, so its `[RESOLVED]`
never comes: check `ALERTS` in Grafana instead of waiting for it.

```sh
kubectl -n monitoring delete pvc alertmanager-kube-prometheus-stack-alertmanager-db-alertmanager-kube-prometheus-stack-alertmanager-0 --wait=false
kubectl -n monitoring delete pod alertmanager-kube-prometheus-stack-alertmanager-0
kubectl -n monitoring get pvc,pod | grep alertmanager    # new claim Bound, pod Running
```

## Post-checks

1. **The next snapshot succeeds.** Within 15 minutes, this stays flat in
   Grafana:

   ```promql
   alertmanager_nflog_maintenance_errors_total{site="akron"}
   + alertmanager_silences_maintenance_errors_total{site="akron"}
   ```

   and `alertmanager_nflog_maintenance_total` goes up.
2. **The alert resolves**, up to an hour after the last failure, as the
   failures leave its window. It doesn't resolve sooner, so a flat counter is
   the real check.
