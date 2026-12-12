#!/usr/bin/env bash
# Nightly custom-format dump. Cron runs this at 03:30 UTC, matching Azure.
set -euo pipefail

cd /opt/oobir
if [ ! -s /opt/oobir/.env ] || [ ! -f /opt/oobir/image.env ]; then
  echo "pg-dump: /opt/oobir/.env and /opt/oobir/image.env must exist" >&2
  exit 1
fi

install -d -m 0700 /opt/oobir/backups
stamp="$(date -u +%Y%m%d-%H%M%S)"
out="/opt/oobir/backups/oobir-${stamp}.dump"
tmp="${out}.partial"
trap 'rm -f "${tmp}"' EXIT

docker compose \
  --project-directory /opt/oobir \
  --env-file /opt/oobir/.env \
  --env-file /opt/oobir/image.env \
  -f /opt/oobir/docker-compose.yml \
  exec -T postgres \
  pg_dump -U oobir -d oobir -Fc > "${tmp}"

mv "${tmp}" "${out}"
trap - EXIT
find /opt/oobir/backups -type f -name 'oobir-*.dump' -mtime +14 -delete
echo "pg-dump: wrote ${out}"
