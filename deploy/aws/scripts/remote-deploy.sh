#!/usr/bin/env bash
# Runs on the Lightsail host as root. Pulls the pinned digest, starts Compose,
# checks health, rolls back to the previous digest on failure, and on success
# keeps only the last 3 oobir images. Prints `deploy: OK` on success.
set -euo pipefail

IMAGE_REF="${IMAGE_REF:?}"
OOBIR_DOMAIN="${OOBIR_DOMAIN:?}"
HOST_IP="${HOST_IP:?}"

if ! printf '%s' "${IMAGE_REF}" | grep -Eq '^ghcr\.io/greg-2600/oobir@sha256:[0-9a-f]{64}$'; then
  echo "Refusing unexpected image ref" >&2
  exit 1
fi
if ! printf '%s' "${OOBIR_DOMAIN}" | grep -Eq '^[A-Za-z0-9.-]+$'; then
  echo "Refusing unexpected domain" >&2
  exit 1
fi

install -d -m 0750 /opt/oobir /opt/oobir/scripts /opt/oobir/backups
payload_root="$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"

cp "${payload_root}/docker-compose.yml" /opt/oobir/docker-compose.yml
cp "${payload_root}/Caddyfile" /opt/oobir/Caddyfile
rm -rf /opt/oobir/nginx
cp -a "${payload_root}/nginx" /opt/oobir/nginx
chmod 0755 /opt/oobir/nginx/05-derive-proxy-key.envsh
install -m 0755 "${payload_root}/scripts/pg-dump.sh" /opt/oobir/scripts/pg-dump.sh
install -m 0755 "${payload_root}/scripts/remote-deploy.sh" /opt/oobir/scripts/remote-deploy.sh
rm -rf /opt/oobir/db
install -d /opt/oobir/db
cp -a "${payload_root}/db/init" /opt/oobir/db/init
if [ -f "${payload_root}/.env.example" ]; then
  install -m 0644 "${payload_root}/.env.example" /opt/oobir/.env.example
fi

if [ ! -s /opt/oobir/.env ]; then
  echo "Missing /opt/oobir/.env. Create it on the host before deploying." >&2
  exit 1
fi
chmod 0600 /opt/oobir/.env
if ! grep -q '^POSTGRES_PASSWORD=.\+' /opt/oobir/.env; then
  echo "POSTGRES_PASSWORD is empty in /opt/oobir/.env" >&2
  exit 1
fi
if ! grep -q '^OOBIR_API_KEYS=.\+' /opt/oobir/.env; then
  echo "OOBIR_API_KEYS is empty in /opt/oobir/.env" >&2
  exit 1
fi

write_image_env() {
  image="$1"
  tmp="$(mktemp /opt/oobir/image.env.XXXXXX)"
  printf 'OOBIR_IMAGE=%s\nOOBIR_DOMAIN=%s\n' "${image}" "${OOBIR_DOMAIN}" > "${tmp}"
  chmod 0644 "${tmp}"
  mv "${tmp}" /opt/oobir/image.env
}

compose() {
  docker compose \
    --project-directory /opt/oobir \
    --env-file /opt/oobir/.env \
    --env-file /opt/oobir/image.env \
    -f /opt/oobir/docker-compose.yml \
    "$@"
}

PREVIOUS_IMAGE=""
if docker inspect oobir-app >/dev/null 2>&1; then
  PREVIOUS_IMAGE="$(docker inspect --format '{{.Config.Image}}' oobir-app)"
fi

deploy_stack() {
  # Called from an if, so set -e does not stop this function. Return on failure.
  docker pull "${IMAGE_REF}" || return 1
  write_image_env "${IMAGE_REF}" || return 1
  compose run --rm --no-deps web-assets || return 1
  compose up -d --no-deps --no-recreate postgres || return 1
  compose up -d --no-deps --force-recreate app daily-sync web caddy || return 1
}

wait_local() {
  url="http://127.0.0.1:2009/api/health"
  attempt=1
  while [ "${attempt}" -le 24 ]; do
    if curl -fsS --max-time 10 "${url}"; then
      printf '\n'
      return 0
    fi
    echo "health attempt ${attempt}/24 failed for ${url}" >&2
    attempt=$((attempt + 1))
    sleep 5
  done
  return 1
}

wait_public() {
  url="https://${OOBIR_DOMAIN}/api/health"
  attempt=1
  while [ "${attempt}" -le 18 ]; do
    if curl -fsS --max-time 15 \
      --resolve "${OOBIR_DOMAIN}:443:127.0.0.1" \
      "${url}"; then
      printf '\n'
      return 0
    fi
    echo "public health attempt ${attempt}/18 failed for ${url}" >&2
    attempt=$((attempt + 1))
    sleep 10
  done
  return 1
}

dns_points_here() {
  resolved=""
  if command -v getent >/dev/null 2>&1; then
    resolved="$(getent ahostsv4 "${OOBIR_DOMAIN}" | awk 'NR == 1 {print $1}')"
  fi
  [ -n "${resolved}" ] && [ "${resolved}" = "${HOST_IP}" ]
}

rollback() {
  echo "deploy: health check failed" >&2
  if [ -n "${PREVIOUS_IMAGE}" ] && [ "${PREVIOUS_IMAGE}" != "${IMAGE_REF}" ]; then
    echo "deploy: rolling back to ${PREVIOUS_IMAGE}" >&2
    IMAGE_REF="${PREVIOUS_IMAGE}"
    if deploy_stack && wait_local; then
      echo "deploy: rolled back to ${PREVIOUS_IMAGE}" >&2
    else
      echo "deploy: rollback failed" >&2
    fi
  else
    echo "deploy: no previous image to roll back to" >&2
  fi
  exit 1
}

if ! deploy_stack || ! wait_local; then
  rollback
fi

if dns_points_here; then
  echo "DNS for ${OOBIR_DOMAIN} points at this host; checking HTTPS" >&2
  if ! wait_public; then
    rollback
  fi
else
  echo "Public DNS for ${OOBIR_DOMAIN} does not point at ${HOST_IP}; local health is the gate" >&2
fi

install_cron() {
  cat > /etc/cron.d/oobir-pg-dump <<'EOF'
SHELL=/bin/sh
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
30 3 * * * root /opt/oobir/scripts/pg-dump.sh >> /var/log/oobir-pg-dump.log 2>&1
EOF
  chmod 0644 /etc/cron.d/oobir-pg-dump
}
install_cron

history="/opt/oobir/image-history"
printf '%s\n' "${IMAGE_REF}" >> "${history}"
kept="$(mktemp)"
set +o pipefail
tac "${history}" | awk 'NF && !seen[$0]++' | head -n 3 | tac > "${kept}"
set -o pipefail
mv "${kept}" "${history}"
chmod 0644 "${history}"

docker image ls -q --no-trunc --filter "reference=ghcr.io/greg-2600/oobir" \
  | awk '!seen[$0]++' \
  | while read -r id; do
    [ -n "${id}" ] || continue
    digests="$(docker image inspect --format '{{range .RepoDigests}}{{.}}{{"\n"}}{{end}}' "${id}")"
    if [ -z "${digests}" ]; then
      continue
    fi
    keep_this=0
    while read -r digest_ref; do
      [ -n "${digest_ref}" ] || continue
      if grep -Fxq "${digest_ref}" "${history}"; then
        keep_this=1
      fi
    done <<< "${digests}"
    if [ "${keep_this}" -eq 1 ]; then
      continue
    fi
    if [ -n "$(docker ps -aq --filter "ancestor=${id}")" ]; then
      continue
    fi
    docker rmi "${id}" || true
  done || echo "image prune did not finish; the new containers are still up" >&2

printf '%s\n' "deploy: OK"
