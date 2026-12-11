# OOBIR on the Azure k3s Cluster

This document covers the Kubernetes manifests under `deploy/k8s/` for the
existing Azure `netweather` k3s cluster. The manifests are committed for review
only: nothing here has been applied, DNS has not been changed, and no image has
been published by this change.

## Scope

The stack mirrors the Docker Compose services without Ollama:

- `postgres`: `timescale/timescaledb:latest-pg16`, ClusterIP only, PVC-backed.
- `app`: `ghcr.io/greg-2600/oobir@sha256:1d9a2560171f86270fafc8503880c00f9bc8494bc4600983810bcd26ce707ce4`, the FastAPI API on port `2009`.
- `daily-sync`: the same image with `python scripts/daily_sync_scheduler.py`.
- `web`: `nginx:alpine` serving the static UI and proxying `/api` to the app.
- `oobir-postgres-backup`: a CronJob that writes `pg_dump` files to a PVC.

AI stays off with `OOBIR_AI_ENABLED=false`, so there is no Ollama deployment and
no model storage request.

## Cluster assumptions

- The k3s server node is `netweather` (amd64, 4 GB). The agent node is
  `netweather-agent-1` (arm64, 944 MB).
- Traefik is installed with a Let's Encrypt HTTP challenge resolver named
  `letsencrypt`, matching the existing `netweather.westcountytech.com` Ingress.
- The PVCs omit `storageClassName`, so they use the cluster default. This is
  expected to be k3s `local-path`; confirm before applying.
- PostgreSQL is never published on the host. The `oobir-postgres` Service is
  `ClusterIP` only.

## Node pinning

Every OOBIR pod, including the backup CronJob, has both:

- `nodeSelector: kubernetes.io/hostname: netweather`.
- A required node affinity with `kubernetes.io/hostname NotIn
  netweather-agent-1`.

There are no tolerations. The scheduler can only place OOBIR workloads on the
amd64 server node, and the arm64 agent node is explicitly excluded.

## Secrets

No Secret is committed. `deploy/k8s/secret.yaml.example` is documentation only
and is not listed in `kustomization.yaml`. The workloads reference the
`oobir-secrets` Secret with `secretKeyRef`.

Required keys:

| Key | Used by |
| --- | ------- |
| `POSTGRES_PASSWORD` | Postgres, app, daily-sync, backup CronJob |
| `OOBIR_API_KEYS` | App API authentication, web nginx proxy |

Optional key:

| Key | Used by |
| --- | ------- |
| `OOBIR_LLM_API_KEY` | Hosted OpenAI-compatible backend, only if AI is enabled later |

Create the Secret after the rollout is approved, using locally generated values
so no credential is written to git or shell history in plain text:

```bash
kubectl create namespace oobir --dry-run=client -o yaml | kubectl apply -f -
kubectl create secret generic oobir-secrets \
  --namespace oobir \
  --from-literal=POSTGRES_PASSWORD="$(openssl rand -base64 32)" \
  --from-literal=OOBIR_API_KEYS="$(openssl rand -hex 32)" \
  --dry-run=client -o yaml | kubectl apply -f -
```

Add `OOBIR_LLM_API_KEY` only if a hosted AI backend will be used. Keep the value
out of git and out of command output.

The web container reads only `OOBIR_API_KEYS` from the Secret. A small entrypoint
script takes the first key from the comma separated list, trims it, and exports
that single value for the nginx template. The script never prints the value, and
the key stays inside nginx. No HTML or JavaScript file receives the key, and no
response header sends it back to the browser.

## Storage

| PVC | Size | Purpose |
| --- | ---- | ------- |
| `oobir-postgres-data` | `8Gi` | PostgreSQL/TimescaleDB data directory |
| `oobir-postgres-backups` | `5Gi` | Compressed `pg_dump` backups |

Both use `ReadWriteOnce` and the default storage class. The workspace has no
persistent cache or model PVC; the app cache is container-local and AI models
are not used.

## Resource budget

The requests and limits leave room for the k3s control plane on a 4 GB server.

| Workload | CPU request | CPU limit | Memory request | Memory limit |
| -------- | ----------- | --------- | -------------- | ------------ |
| postgres | `100m` | `500m` | `512Mi` | `1Gi` |
| app | `100m` | `500m` | `256Mi` | `768Mi` |
| daily-sync | `50m` | `250m` | `64Mi` | `512Mi` |
| web | `25m` | `100m` | `16Mi` | `64Mi` |
| backup Job | `50m` | `250m` | `64Mi` | `256Mi` |

## Networking and Ingress

All Services are `ClusterIP`. There is no `LoadBalancer` and no `NodePort` for
PostgreSQL or any other service.

The Ingress uses host `oobir.westcountytech.com` and the existing Traefik
resolver:

```yaml
annotations:
  traefik.ingress.kubernetes.io/router.entrypoints: websecure
  traefik.ingress.kubernetes.io/router.tls: "true"
  traefik.ingress.kubernetes.io/router.tls.certresolver: letsencrypt
```

Path `/` goes to the `oobir-web` Service. That nginx instance serves the static
UI and proxies `/api/`, `/docs`, `/openapi.json`, and `/redoc` to
`oobir-app:2009`, so the UI and API share the hostname.

## Web proxy authentication and rate limits

The app runs with `OOBIR_AUTH_ENABLED=true`. The browser has no login and no API
key, so nginx adds `X-API-Key` to proxied API requests. Only `GET` and `HEAD`
requests receive the header. Every other method on `/api/` returns HTTP 405
before it reaches the app. Public visitors can therefore use `GET` and `HEAD`
reads through this proxy, but they cannot inject or clear data. The write routes
`POST /api/cache-flush`, `DELETE /api/cache/{symbol}`, and
`DELETE /api/cache/expired` are blocked by the method rule. The app also
requires `X-API-Key` for those writes, so the published API port cannot flush
or delete the cache anonymously. `GET /api/cache/stats` and
`GET /api/cache-info` stay readable without a key. `POST /api/batch/fundamentals`
and `POST /api/batch/price-history` are also blocked by the same rule. The
read-only `GET /api/batch/fundamentals?symbols=AAPL,MSFT` form is available for
the browser portfolio, watchlist, and dividend pages. No write route can be
reached with `GET`; the app also rejects those methods.

The key never reaches the browser. It is added only inside nginx, after the
template is rendered at container start. The template under
`/etc/nginx/templates` contains the `${OOBIR_API_KEY}` variable rather than a
literal key, and `NGINX_ENVSUBST_FILTER` is limited to that variable so nginx
runtime variables such as `$host` are left alone.

Rate limits are keyed on the client IP. Because Traefik sits in front, nginx
trusts `X-Forwarded-For` from the private ranges and uses the forwarded client
address. General `/api/` traffic allows about 5 requests per second with a burst
of 10. Heavy routes allow about 1 request per second with a burst of 3. The
heavy routes are `/api/ml/`, `/api/predict/`, `/api/price-history/`,
`/api/option-chain/`, and `/api/export/price-history/`. Over limit requests
return HTTP 429. `GET /api/health` is exempt from the shared limit so probes are
not easily rejected.

DNS for `oobir.westcountytech.com` is not changed by this work. The operator
must point the hostname at the cluster and approve the rollout before Traefik
can complete the ACME challenge.

## Applying the manifests

Do not apply these manifests until the operator approves the PR and the DNS and
image prerequisites are confirmed. When approved:

1. Confirm the pinned `ghcr.io/greg-2600/oobir@sha256:1d9a2560171f86270fafc8503880c00f9bc8494bc4600983810bcd26ce707ce4` image exists and is pullable by
   the cluster. This PR does not build or publish images.
2. Create the namespace and `oobir-secrets` Secret as described above.
3. Apply the manifests with kustomize.
4. Check that every pod lands on `netweather` and none on `netweather-agent-1`.

```bash
kubectl kustomize deploy/k8s
kubectl apply -k deploy/k8s
kubectl -n oobir get pods -o wide
kubectl -n oobir get ingress
```

The expected Pods are `oobir-postgres`, `oobir-app`, `oobir-daily-sync`, and
`oobir-web`. The backup CronJob creates a Job on its schedule.

## Backup and restore

The `oobir-postgres-backup` CronJob runs daily at `03:30` UTC. It writes a
custom-format dump to `/backups` on the `oobir-postgres-backups` PVC and deletes
dumps older than 14 days. It uses `secretKeyRef` for the password and is pinned
to `netweather` like the other workloads.

To restore, scale the writers down, mount the backup PVC in a temporary pod, and
run `pg_restore` against the `oobir-postgres` Service:

```bash
kubectl -n oobir scale deployment/oobir-app deployment/oobir-daily-sync --replicas=0
kubectl -n oobir run oobir-restore --rm -it --restart=Never \
  --image=timescale/timescaledb:latest-pg16 \
  --overrides='{"spec":{"nodeSelector":{"kubernetes.io/hostname":"netweather"},"containers":[{"name":"oobir-restore","image":"timescale/timescaledb:latest-pg16","stdin":true,"tty":true,"env":[{"name":"PGHOST","value":"oobir-postgres"},{"name":"PGUSER","value":"oobir"},{"name":"PGDATABASE","value":"oobir"},{"name":"PGPASSWORD","valueFrom":{"secretKeyRef":{"name":"oobir-secrets","key":"POSTGRES_PASSWORD"}}}],"volumeMounts":[{"name":"backups","mountPath":"/backups"}]}],"volumes":[{"name":"backups","persistentVolumeClaim":{"claimName":"oobir-postgres-backups"}}]}}' \
  -- sh
```

Inside the temporary pod, list the dumps and restore the chosen file:

```bash
ls -l /backups
pg_restore -h oobir-postgres -U oobir -d oobir --clean --if-exists \
  /backups/oobir-YYYYMMDD-HHMMSS.dump
exit
```

After the restore, scale the app and daily-sync deployments back to `1`.

## Rollback

To stop all OOBIR workloads without deleting data, scale the deployments to
zero and suspend the backup CronJob:

```bash
kubectl -n oobir scale deployment/oobir-web deployment/oobir-app \
  deployment/oobir-daily-sync deployment/oobir-postgres --replicas=0
kubectl -n oobir patch cronjob oobir-postgres-backup --type merge \
  -p '{"spec":{"suspend":true}}'
```

The PVCs and the Secret remain in place. Removing the manifests later does not
delete the PVCs or the Secret unless they are deleted explicitly.

## What this change does not do

- It does not apply anything to the cluster.
- It does not change DNS or request a certificate.
- It does not build or publish images.
- It does not deploy Ollama.
- It does not add a Secret with credential values.
- It does not open PostgreSQL to the host or create `LoadBalancer`/`NodePort`
  Services.

The pull request is held for operator review and must not be merged by
automation.
