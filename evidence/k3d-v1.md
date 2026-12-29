# Docker and Helm on local k3d (milestone 8)

**Date:** 2026-12-14. **Chart:** [deploy/helm/invoice-review](../deploy/helm/invoice-review). **Guide:** [docs/runbooks/k3d.md](../docs/runbooks/k3d.md). **Tools:** k3d and Helm from winget; kubectl from Docker Desktop.

## What was checked

| Check | Result |
|---|---|
| `helm lint` | 0 failures |
| Both pods ready on a one-node k3d cluster | `review-api` and `review-ui` running |
| The screen loads through Traefik → nginx → API at http://localhost:8080 | Yes |
| Intake inside the cluster, with the vision model in the host's Ollama | 2 pages read and routed. 10 min 23 s for 2 pages, while another program held the GPU at 100% |
| A decision from the screen goes through the origin check | inv-000013 approved for payment |
| A request from another site's page is refused | 403, for both an outside origin and the development screen's origin |
| A waiting review survives the API pod being deleted | inv-000388 still awaiting review after replacement |
| Recovery's "the invoice itself looks wrong" message, live | inv-000388 (a line sum off by $1.00): recovery re-read the amounts, OCR backed them, and the screen suggested returning the invoice ([screenshot](k3d-v1/review-screen-on-k3d.jpg)). Until now this message was covered only by tests. |

## What changed in the code to get there

- **The API's allowed origins are configurable** (`REVIEW_ORIGINS`). On k3d the screen is on port 8080, and only that origin is added. Tested: another origin is still refused.
- **The vision reader accepts `host.k3d.internal`**, k3d's name for this machine, next to `host.docker.internal`. The local-only boundary is unchanged: no other host is accepted. Tested.
- **The runtime image runs `invoice-review serve`.** A new `ui` image stage builds the screen and serves it with nginx.

## Found on the way

- **The first rollout crash-looped:** the vision reader refused `host.k3d.internal` as an Ollama address off this machine. The guard did its job; the alias was added on purpose, with a test.
- **An image rebuilt under the same tag needs `rollout restart`.** Helm sees no change in the chart and keeps the old pod.

## Limits

- One node and one API replica, because the workbench is SQLite (ADR 0013). Scaling out would need a server database and is out of scope.
- No TLS: everything listens on loopback only.
- The images are built and imported locally. A registry, image signing and an SBOM step would come with going public.
