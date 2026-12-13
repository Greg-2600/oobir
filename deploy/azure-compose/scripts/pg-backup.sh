#!/usr/bin/env bash
# Nightly custom-format dump on the Azure VM. The systemd timer runs it at
# 03:30 UTC, matching the old k3s CronJob, and keeps 14 days of dumps.
set -euo pipefail

ROOT="/opt/oobir"
PROJECT="${ROOT}/deploy/azure-compose"

if [ ! -s "${ROOT}/.env" ] || [ ! -f "${ROOT}/image.env" ]; then
  echo "pg-backup: ${ROOT}/.env and ${ROOT}/image.env must exist" >&2
  exit 1
fi
if [ ! -f "${PROJECT}/docker-compose.yml" ]; then
  echo "pg-backup: missing ${PROJECT}/docker-compose.yml" >&2
  exit 1
fi

install -d -m 0700 "${ROOT}/backups"
stamp="$(date -u +%Y%m%d-%H%M%S)"
out="${ROOT}/backups/oobir-${stamp}.dump"
tmp="${out}.partial"
trap 'rm -f "${tmp}"' EXIT

docker compose \
  --project-directory "${PROJECT}" \
  --env-file "${ROOT}/.env" \
  --env-file "${ROOT}/image.env" \
  -f "${PROJECT}/docker-compose.yml" \
  exec -T postgres \
  pg_dump -U oobir -d oobir -Fc > "${tmp}"

mv "${tmp}" "${out}"
trap - EXIT
find "${ROOT}/backups" -type f -name 'oobir-*.dump' -mtime +14 -delete
echo "pg-backup: wrote ${out}"
