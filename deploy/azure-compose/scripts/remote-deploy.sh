#!/usr/bin/env bash
# Runs on the Azure VM as root via az vm run-command.
# Inputs (exported by the caller): OOBIR_IMAGE and BUNDLE_B64, where the
# bundle is a base64 tar.gz containing deploy/azure-compose and db/init.
# Keeps /opt/oobir/.env, pgdata, secrets, and backups. Prints `deploy: OK`
# only after the local and HTTPS health checks pass. Never prints env values.
set -euo pipefail

IMAGE_REF="${OOBIR_IMAGE:?OOBIR_IMAGE is required}"
BUNDLE_B64="${BUNDLE_B64:?BUNDLE_B64 is required}"
ROOT="/opt/oobir"
PROJECT="${ROOT}/deploy/azure-compose"
PUBLIC_DOMAIN="oobir.westcountytech.com"

if [ "$(id -u)" -ne 0 ]; then
  echo "deploy: must run as root" >&2
  exit 1
fi
if ! printf '%s' "${IMAGE_REF}" | grep -Eq '^ghcr\.io/greg-2600/oobir@sha256:[0-9a-f]{64}$'; then
  echo "deploy: refusing unexpected image ref" >&2
  exit 1
fi
if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
  echo "deploy: docker and docker compose v2 are required" >&2
  exit 1
fi

if [ ! -s "${ROOT}/.env" ]; then
  echo "deploy: missing ${ROOT}/.env; create it on the host first" >&2
  exit 1
fi
env_mode="$(stat -c '%a' "${ROOT}/.env")"
if [ "${env_mode}" != "600" ]; then
  echo "deploy: ${ROOT}/.env must be mode 600 (found ${env_mode})" >&2
  exit 1
fi
if ! grep -q '^POSTGRES_PASSWORD=.\+' "${ROOT}/.env"; then
  echo "deploy: POSTGRES_PASSWORD is empty in ${ROOT}/.env" >&2
  exit 1
fi
if ! grep -q '^OOBIR_API_KEYS=.\+' "${ROOT}/.env"; then
  echo "deploy: OOBIR_API_KEYS is empty in ${ROOT}/.env" >&2
  exit 1
fi
if ! grep -Eq '^POSTGRES_IMAGE=timescale/timescaledb@sha256:[0-9a-f]{64}$' "${ROOT}/.env"; then
  echo "deploy: POSTGRES_IMAGE must pin timescale/timescaledb@sha256:<64 hex>" >&2
  exit 1
fi

token="${ROOT}/secrets/netweather-token"
if [ ! -f "${token}" ]; then
  echo "deploy: missing ${token}; create it on the host only" >&2
  exit 1
fi
if [ "$(stat -c '%u:%a' "${token}")" != "65534:400" ]; then
  echo "deploy: ${token} must be uid 65534 and mode 400" >&2
  exit 1
fi

work="$(mktemp -d)"
cleanup() {
  find "${work}" -type f -exec rm -f {} + 2>/dev/null || true
  rm -rf "${work}"
}
trap cleanup EXIT
chmod 700 "${work}"

printf '%s' "${BUNDLE_B64}" | base64 -d > "${work}/bundle.tar.gz"
tar -tzf "${work}/bundle.tar.gz" >/dev/null
tar -xzf "${work}/bundle.tar.gz" -C "${work}"
if [ ! -f "${work}/deploy/azure-compose/docker-compose.yml" ] ||
  [ ! -d "${work}/deploy/azure-compose/nginx" ] ||
  [ ! -d "${work}/db/init" ]; then
  echo "deploy: bundle is missing expected files" >&2
  exit 1
fi

install -d -m 0750 "${ROOT}" "${ROOT}/backups" "${ROOT}/deploy"
install -d -m 0700 "${ROOT}/secrets"
install -d -m 0755 "${ROOT}/scripts"
rm -rf "${ROOT}/deploy/azure-compose"
cp -a "${work}/deploy/azure-compose" "${ROOT}/deploy/azure-compose"
rm -rf "${ROOT}/db"
cp -a "${work}/db" "${ROOT}/db"
chmod 0755 "${PROJECT}/nginx/05-derive-proxy-key.envsh"
install -m 0755 "${PROJECT}/scripts/pg-backup.sh" "${ROOT}/scripts/pg-backup.sh"
install -m 0755 "${PROJECT}/scripts/remote-deploy.sh" "${ROOT}/scripts/remote-deploy.sh"

install -m 0644 "${PROJECT}/systemd/oobir-pg-backup.service" \
  /etc/systemd/system/oobir-pg-backup.service
install -m 0644 "${PROJECT}/systemd/oobir-pg-backup.timer" \
  /etc/systemd/system/oobir-pg-backup.timer
systemctl daemon-reload
systemctl enable --now oobir-pg-backup.timer >/dev/null

write_image_env() {
  image="$1"
  tmp="$(mktemp "${ROOT}/image.env.XXXXXX")"
  printf 'OOBIR_IMAGE=%s\n' "${image}" > "${tmp}"
  chmod 0644 "${tmp}"
  mv "${tmp}" "${ROOT}/image.env"
}
write_image_env "${IMAGE_REF}"

compose() {
  docker compose \
    --project-directory "${PROJECT}" \
    --env-file "${ROOT}/.env" \
    --env-file "${ROOT}/image.env" \
    -f "${PROJECT}/docker-compose.yml" \
    "$@"
}

compose pull --quiet
compose up -d --remove-orphans

wait_app_health() {
  attempt=1
  while [ "${attempt}" -le 60 ]; do
    status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' \
      oobir-app 2>/dev/null || true)"
    if [ "${status}" = "healthy" ]; then
      echo "deploy: app healthy"
      return 0
    fi
    sleep 5
    attempt=$((attempt + 1))
  done
  echo "deploy: app did not become healthy" >&2
  return 1
}

wait_http_200() {
  url="$1"
  attempts="$2"
  delay="$3"
  attempt=1
  while [ "${attempt}" -le "${attempts}" ]; do
    code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 "${url}" 2>/dev/null || true)"
    if [ "${code}" = "200" ]; then
      echo "deploy: ${url} returned 200"
      return 0
    fi
    sleep "${delay}"
    attempt=$((attempt + 1))
  done
  echo "deploy: ${url} did not return 200" >&2
  return 1
}

wait_app_health
if ! wait_http_200 "http://127.0.0.1:2009/api/health" 24 5; then
  echo "deploy: web health check failed; restarting oobir-web once" >&2
  compose restart web
  echo "deploy: oobir-web restarted; retrying web health check" >&2
  wait_http_200 "http://127.0.0.1:2009/api/health" 12 5
fi

# The Azure public address does not reliably hairpin from the VM itself.
# Force the domain to loopback so Caddy still proves the certificate and
# hostname while the external DNS record stays untouched.
wait_https() {
  url="https://${PUBLIC_DOMAIN}/api/health"
  attempt=1
  while [ "${attempt}" -le 18 ]; do
    if curl -fsS --max-time 15 \
      --resolve "${PUBLIC_DOMAIN}:443:127.0.0.1" \
      -o /dev/null "${url}"; then
      echo "deploy: ${url} is healthy"
      return 0
    fi
    sleep 10
    attempt=$((attempt + 1))
  done
  echo "deploy: ${url} did not pass the HTTPS check" >&2
  return 1
}
wait_https

printf '%s\n' "deploy: OK"
