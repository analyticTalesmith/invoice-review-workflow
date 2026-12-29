# Run the review workflow on a local k3d cluster

The Helm chart in `deploy/helm/invoice-review` runs the review API and the review screen on k3d. The vision model stays in Ollama on this machine's GPU. Nothing listens beyond `127.0.0.1`, and nothing is pulled from a registry for the app: both images are built here and imported.

## What runs

| Piece | What it is |
|---|---|
| `review-api` | One replica of `invoice-processing:runtime` (`invoice-review serve`). It is replaced, never doubled, because the workbench is SQLite. |
| `workbench` | A persistent volume (k3s local-path) holding the ledger, checkpoints, audit log, inbox, digest key and incoming pages. Waiting reviews survive a pod being replaced. |
| `review-ui` | nginx with the built screen (`invoice-processing:ui`); it forwards `/api` to the API with a loopback Host, as the API requires. |
| Ingress | k3s's Traefik, which k3d maps to `127.0.0.1:8080`. The API accepts changes only from `http://localhost:8080` (`screenOrigin`). |

The pods run as a non-root user, with no privilege escalation, all capabilities dropped, and the runtime default seccomp profile. They reach Ollama at `host.k3d.internal`, k3d's name for this machine. It is the only address besides loopback that the vision reader accepts.

## Start

```powershell
docker build --target runtime -t invoice-processing:runtime .
```

```powershell
docker build --target ui -t invoice-processing:ui .
```

```powershell
k3d cluster create invoice --agents 0 -p "127.0.0.1:8080:80@loadbalancer" --wait
```

```powershell
k3d image import invoice-processing:runtime invoice-processing:ui -c invoice
```

```powershell
helm install review deploy/helm/invoice-review --kube-context k3d-invoice --wait --timeout 5m
```

Open http://localhost:8080.

## Change the money limits

The clean-list limit and the large-payment threshold are Helm values, in whole dollars (ADR 0017). The API restarts with them; invoices already waiting keep their list.

```powershell
helm upgrade review deploy/helm/invoice-review --kube-context k3d-invoice --reuse-values --set limits.cleanListMaxDollars=500 --wait --timeout 5m
```

The screen's clean list shows the limits in force. A clean-list limit at or above the large-payment one stops the API at start, and `kubectl --context k3d-invoice logs deploy/review-api` gives the reason. To go back to the chart's defaults, upgrade with `--reset-values`: with no values given, Helm reuses the last ones.

## Take in pages

```powershell
$pod = kubectl --context k3d-invoice get pod -l app.kubernetes.io/name=review-api -o name
```

```powershell
kubectl --context k3d-invoice cp inv-000013.png "$($pod.Split('/')[1]):/data/incoming/inv-000013.png"
```

```powershell
kubectl --context k3d-invoice exec deploy/review-api -- invoice-review intake /data/incoming
```

The backlog, planting and the runbooks work the same way: `kubectl exec deploy/review-api -- invoice-review backlog`.

## After a code change

Rebuild the image, import it again, then restart the API. The tag does not change, so Helm alone does not replace the pod.

```powershell
kubectl --context k3d-invoice rollout restart deploy/review-api
```

## Stop

`k3d cluster delete invoice` removes the cluster **and the workbench volume with it**: every waiting review and label. Copy `/data/state` out first if it matters.
