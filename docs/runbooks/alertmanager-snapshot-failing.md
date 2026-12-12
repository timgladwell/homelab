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
df -h /var/lib/rancher/k3s/storage
```

Free space as for any full disk. Prometheus and Loki share it.

### `read-only file system`

The kernel remounts a filesystem read-only after I/O errors. That is the SSD,
so follow [Drive Health (SMART) on a USB-Attached SSD](disk-health.md) before
anything else, and check `dmesg` for the errors that caused it.

### `permission denied`

The volume's directory on the node has lost its mode. `local-path` creates it
world-writable, and Alertmanager runs as a non-root user:

```sh
kubectl -n monitoring get pvc | grep alertmanager   # the PV name, pvc-<uid>
ls -ld /var/lib/rancher/k3s/storage/pvc-<uid>_monitoring_*
sudo chmod 0777 /var/lib/rancher/k3s/storage/pvc-<uid>_monitoring_*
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
