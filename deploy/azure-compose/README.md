# Azure Docker Compose production path

This directory is the production stack for the Azure VM `netweather`
(Standard_B2ats_v2, 1 GiB, Ubuntu 24.04). It replaces the k3s namespace `oobir`
and the k3s-hosted Prometheus on that one host. k3s is removed from the host
but the old `deploy/k8s` and `deploy/azure` files stay in the repository for
rollback. `deploy/aws` is a separate path and is not changed by this stack.

## Layout

```text
deploy/azure-compose/
  docker-compose.yml          one Compose project named oobir
  Caddyfile                   TLS edge for oobir and netweather
  .env.example                names only, never values
  nginx/                      shared keys match live oobir-web-nginx; the
                              template adds Docker DNS for Compose upstreams
  monitoring/                 Prometheus scrape config, blackbox config, rules
  scripts/
    deploy.sh                 workstation or GitHub Actions runner
    remote-deploy.sh          runs on the VM as root via az vm run-command
    pg-backup.sh              nightly pg_dump, run by the systemd timer
  systemd/                    oobir-pg-backup service and timer
```

On the host the deploy creates this layout. The bundle keeps the
`deploy/azure-compose` path so the `../../db/init` bind mount resolves to
`/opt/oobir/db/init`.

```text
/opt/oobir/
  .env                        mode 600, written by the operator only
  image.env                   written by remote-deploy.sh
  pgdata/                     Postgres data, bind mount
  secrets/netweather-token    mode 0400, uid 65534, never committed
  backups/                    nightly dumps, 14 day retention
  deploy/azure-compose/       this directory, refreshed each deploy
  db/init/                    db/init from this repository
  scripts/                    installed deploy and backup helpers
```

`remote-deploy.sh` replaces `deploy/azure-compose` and `db/init`, but leaves
`.env`, `pgdata/`, `secrets/`, and `backups/` untouched.

## memory-whole site

The `memory-whole.westcountytech.com` block in `Caddyfile` proxies to the
separate `memory-whole` Compose project on the VM (`/opt/memory-whole`), which
joins the external `oobir_default` Docker network. If that container is absent,
Caddy returns 502 only for `memory-whole.westcountytech.com`; the oobir and
netweather sites are unaffected.

## Services and memory budget

The production host is a 1 GiB Standard_B2ats_v2 (the free tier size on an
Azure for Students subscription) with a 2 GiB swapfile. Run
`scripts/host-tune.sh` on the VM once (as root, for example through
`az vm run-command`) to create the swapfile, set swappiness to 20, cap the
journal, and stop the multipath daemon. It is safe to run again.

| Service | `mem_limit` | Typical working set | Notes |
| --- | --- | --- | --- |
| caddy | 64m | 20-40m | ports 80/443, TLS, both hostnames |
| web | 32m | 10-20m | nginx on `127.0.0.1:2009` |
| app | 512m | about 240m | FastAPI, health at `/api/health` |
| daily-sync | 256m | about 50m | 18:00 America/New_York |
| postgres | 384m | about 100m | TimescaleDB, 64 MB shared_buffers, 40 connections |
| prometheus | 160m | about 100m | 2 day and 512 MB retention, GOMEMLIMIT 112MiB |
| blackbox | 32m | about 10m | probes netweather `/healthz` |

The limits are ceilings, not reservations. The observed working set is about
600 MiB for the containers plus about 300 MiB for the host. AI is disabled
(`OOBIR_AI_ENABLED=false`). If the host ever needs headroom for a manual
backtest, resize the VM up instead of raising every limit. The previous 2 GiB
sizing (Standard_B1ms) used 768m for app and postgres, 512m for daily-sync, and
256m for prometheus with 3 day and 1 GB retention.

## First time cutover from k3s

Do this once, from the Azure VM, before the first Compose deploy. The old k3s
data must stay under `/var/lib/rancher` until you have a dump you trust.

### 1. Install Docker and the Compose plugin

```bash
sudo apt-get update
sudo apt-get install -y docker.io docker-compose-v2
sudo systemctl enable --now docker
docker compose version
```

### 2. Record the exact live Postgres digest

The Compose file has no default for `POSTGRES_IMAGE`. Pin the digest that is
actually running, not the floating tag. `latest-pg16` must never float under a
production data directory: a new TimescaleDB minor could change the on-disk
format.

```bash
sudo k3s crictl inspecti timescale/timescaledb:latest-pg16 \
  | jq -r '.status.repoDigests[]'
```

Put the `timescale/timescaledb@sha256:...` value in `POSTGRES_IMAGE` in
`/opt/oobir/.env`. If `jq` is not installed, install it or read the same
`repoDigests` field from `sudo k3s crictl inspecti ...`.

### 3. Stop writers and copy the Postgres data directory

```bash
sudo k3s kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml -n oobir \
  scale deployment/oobir-app deployment/oobir-daily-sync --replicas=0
sudo k3s kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml -n oobir \
  scale deployment/oobir-postgres --replicas=0
sudo k3s kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml -n oobir \
  wait --for=delete pod -l app.kubernetes.io/component=postgres --timeout=180s
```

Wait until no Postgres pod remains. Then copy the local-path volume:

```bash
pvc_dir="$(sudo find /var/lib/rancher/k3s/storage -maxdepth 1 -type d \
  -name '*_oobir_oobir-postgres-data' -print -quit)"
test -n "${pvc_dir}"
sudo install -d -m 0700 /opt/oobir/pgdata
sudo cp -a "${pvc_dir}/." /opt/oobir/pgdata/
sudo rm -f /opt/oobir/pgdata/postmaster.pid
```

The copy preserves ownership. The image's Postgres user is uid 999; confirm
`sudo stat -c '%u:%g' /opt/oobir/pgdata` looks like `999:999`. Do not use a
dump for this step; the database files are copied while Postgres is stopped.

### 4. Write `/opt/oobir/.env` from the k3s Secret, on the VM only

Create the file with restrictive permissions. The values are moved from the
`oobir-secrets` Secret directly into the file and are never printed.

```bash
sudo install -d -m 0750 /opt/oobir
sudo install -m 0600 /dev/null /opt/oobir/.env
sudo bash -c 'umask 077; {
  printf "POSTGRES_PASSWORD=%s\n" "$(k3s kubectl -n oobir get secret oobir-secrets -o jsonpath="{.data.POSTGRES_PASSWORD}" | base64 -d)"
  printf "OOBIR_API_KEYS=%s\n" "$(k3s kubectl -n oobir get secret oobir-secrets -o jsonpath="{.data.OOBIR_API_KEYS}" | base64 -d)"
  printf "OOBIR_LLM_API_KEY=%s\n" ""
  printf "POSTGRES_IMAGE=%s\n" "$(k3s crictl inspecti timescale/timescaledb:latest-pg16 | jq -r ".status.repoDigests[0]")"
} > /opt/oobir/.env'
sudo chmod 0600 /opt/oobir/.env
```

The five names are `POSTGRES_PASSWORD`, `OOBIR_API_KEYS`,
`OOBIR_LLM_API_KEY`, `OOBIR_IMAGE`, and `POSTGRES_IMAGE`. `OOBIR_IMAGE` is
optional in `.env`; the deploy writes `/opt/oobir/image.env`, which overrides
it with the digest being deployed. `OOBIR_LLM_API_KEY` stays empty because AI
is off. Confirm the required values are non-empty without showing them:

```bash
sudo stat -c '%a %n' /opt/oobir/.env
sudo grep -c '^POSTGRES_PASSWORD=.\+' /opt/oobir/.env
sudo grep -c '^OOBIR_API_KEYS=.\+' /opt/oobir/.env
sudo grep -c '^POSTGRES_IMAGE=timescale/timescaledb@sha256:[0-9a-f]\{64\}$' /opt/oobir/.env
```

### 5. Write the netweather bearer token, on the VM only

Prometheus reads the token from a file so no secret appears in the Compose
file or the repository. The live netweather ServiceMonitor uses the Secret
`netweather-auth` and key `token` in namespace `netweather`.

```bash
sudo install -d -m 0700 /opt/oobir/secrets
sudo bash -c 'umask 077; k3s kubectl -n netweather get secret netweather-auth \
  -o jsonpath="{.data.token}" | base64 -d > /opt/oobir/secrets/netweather-token'
sudo chown 65534:65534 /opt/oobir/secrets/netweather-token
sudo chmod 0400 /opt/oobir/secrets/netweather-token
```

`remote-deploy.sh` refuses to deploy unless this file is mode 0400 and owned by
uid 65534. The Prometheus container runs as that uid and reads the file through
a read-only bind mount. Never commit the file or paste its value anywhere.

### 6. Stop and disable k3s without deleting its data

```bash
sudo systemctl disable --now k3s
sudo systemctl disable --now k3s-agent 2>/dev/null || true
sudo ss -ltnp 'sport = :80 or sport = :443'
```

The last command should show nothing. Do not delete `/var/lib/rancher`; it is
the rollback copy of the k3s datastore and Postgres volume.

### 7. Run the first Compose deploy

From a workstation or CI runner with `az` logged in:

```bash
IMAGE_REF="ghcr.io/greg-2600/oobir@sha256:<64 hex>"
DRY_RUN=true bash deploy/azure-compose/scripts/deploy.sh
DRY_RUN=false bash deploy/azure-compose/scripts/deploy.sh
```

The script builds a bundle of this directory plus `db/init`, sends it with
`az vm run-command`, waits for the app health, the nginx health, and the HTTPS
health for `oobir.westcountytech.com`, then prints `deploy: OK`. If the nginx
health fails after the app is healthy, it restarts `oobir-web` once and checks
again. It also installs and enables the backup timer. The deploy does not touch
DNS.

Caddy obtains new Let's Encrypt certificates for `oobir.westcountytech.com`
and `netweather.westcountytech.com` over HTTP-01. Ports 80 and 443 must already
be open in the Azure NSG. The old k3s Traefik certificates are not reused.

### 8. Confirm the new stack

```bash
curl -fsS https://oobir.westcountytech.com/api/health
curl -fsS http://127.0.0.1:9090/-/healthy
sudo systemctl list-timers oobir-pg-backup.timer
sudo docker stats --no-stream
```

Prometheus should show `up{job="netweather"} == 1` and
`probe_success{job="netweather-healthz"} == 1` after the first two scrapes.
The token file is required: if it is missing or unreadable, Prometheus exits
rather than silently scraping without auth.

## Rollback to k3s

Rollback is only safe while the Compose database has no writes you need, or
after dumping it and restoring into k3s. The k3s Postgres volume was never
modified by Compose.

```bash
cd /opt/oobir/deploy/azure-compose
sudo docker compose \
  --project-directory /opt/oobir/deploy/azure-compose \
  --env-file /opt/oobir/.env \
  --env-file /opt/oobir/image.env \
  down
sudo systemctl disable --now oobir-pg-backup.timer
sudo systemctl enable --now k3s
sudo k3s kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml -n oobir \
  scale deployment/oobir-postgres deployment/oobir-app \
  deployment/oobir-daily-sync deployment/oobir-web --replicas=1
```

Do not use `docker compose down -v` during a rollback: that would remove the
named Caddy, web, and Prometheus volumes. The Postgres data is a host bind
mount and is not removed by `down`.

## Deploy script notes

`scripts/deploy.sh` accepts `IMAGE_REF` as a digest, or `INPUT_IMAGE` as a tag
that `deploy/scripts/resolve-image.sh` resolves against GHCR. It validates the
digest before sending anything. `DRY_RUN=true` builds and checks the bundle
without calling Azure.

`scripts/remote-deploy.sh` validates the image digest, refuses a missing or
non-0600 `.env`, refuses a missing or wrongly-owned token, and only writes
`OOBIR_IMAGE` into `image.env`. It never reads a value out of `.env` into the
log. Azure caps run-command output at about 4 KB, so the remote script prints
only short status lines.

## Backups

The systemd timer runs `/opt/oobir/scripts/pg-backup.sh` daily at 03:30 UTC,
matching the old k3s CronJob. It writes
`/opt/oobir/backups/oobir-YYYYmmdd-HHMMSS.dump` in custom format and deletes
dumps older than 14 days. Check it with:

```bash
systemctl status oobir-pg-backup.timer
journalctl -u oobir-pg-backup.service -n 20
sudo ls -lt /opt/oobir/backups | head
```
