#!/usr/bin/env bash
# One SSH session: pipe a tarball of the host files and run remote-deploy.sh.
# The Lightsail certificate is short lived, so this does not scp and then ssh.
set -euo pipefail

export AWS_PAGER=""

ROOT="$(CDPATH='' cd -- "$(dirname -- "$0")/../../.." && pwd)"
cd "${ROOT}"

instance="${LIGHTSAIL_INSTANCE_NAME:?}"
region="${AWS_REGION:?}"
image="${IMAGE_REF:?}"
domain="${OOBIR_DOMAIN:?}"
ssh_user="${AWS_SSH_USER:?}"

if ! printf '%s' "${image}" | grep -Eq '^ghcr\.io/greg-2600/oobir@sha256:[0-9a-f]{64}$'; then
  echo "Refusing unexpected image ref" >&2
  exit 1
fi
if [[ ! "${ssh_user}" =~ ^[a-z_][a-z0-9_-]{0,31}$ ]]; then
  echo "AWS_SSH_USER is not a usable account name" >&2
  exit 1
fi
if [[ ! "${instance}" =~ ^[[:alnum:]][[:alnum:]_-]*$ ]]; then
  echo "LIGHTSAIL_INSTANCE_NAME is not a Lightsail instance name" >&2
  exit 1
fi

workdir="$(mktemp -d)"
cleanup() {
  if [ -d "${workdir}" ]; then
    find "${workdir}" -type f -exec rm -f {} +
    rm -rf "${workdir}"
  fi
}
trap cleanup EXIT
chmod 700 "${workdir}"

aws lightsail get-instance-access-details \
  --region "${region}" \
  --instance-name "${instance}" \
  --protocol ssh \
  --output json > "${workdir}/access.json"

python3 - "${workdir}" <<'PY'
import json
import os
import sys

dest = sys.argv[1]
with open(os.path.join(dest, "access.json"), encoding="utf-8") as handle:
    access = json.load(handle)["accessDetails"]

def write_secret(name, text):
    path = os.path.join(dest, name)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
        if not text.endswith("\n"):
            handle.write("\n")

cert = access.get("certKey") or ""
key = access.get("privateKey") or ""
user = access.get("username") or ""
ip = access.get("ipAddress") or ""
if "PRIVATE KEY" not in key:
    sys.stderr.write("privateKey is not a PEM private key\n")
    sys.exit(1)
if "ssh-" not in cert:
    sys.stderr.write("certKey is not an SSH certificate\n")
    sys.exit(1)
if not user or not ip:
    sys.stderr.write("access details are missing username or ipAddress\n")
    sys.exit(1)
write_secret("lightsail", key)
write_secret("lightsail-cert.pub", cert)
lines = []
for item in access.get("hostKeys") or []:
    algo = (item.get("algorithm") or "").strip()
    pub = (item.get("publicKey") or "").strip()
    if not algo or not pub or algo == "x509-cert":
        continue
    if pub.startswith("ssh-") or pub.startswith("ecdsa-"):
        parts = pub.split()
        if len(parts) >= 2:
            algo, pub = parts[0], parts[1]
    lines.append(f"{ip} {algo} {pub}\n")
with open(os.path.join(dest, "known_hosts"), "w", encoding="utf-8") as handle:
    handle.writelines(lines)
with open(os.path.join(dest, "meta"), "w", encoding="utf-8") as handle:
    handle.write(f"{user}\n{ip}\n")
PY
rm -f "${workdir}/access.json"

api_user="$(sed -n '1p' "${workdir}/meta")"
api_ip="$(sed -n '2p' "${workdir}/meta")"
rm -f "${workdir}/meta"

if [[ ! "${api_ip}" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then
  echo "Lightsail returned an unexpected address" >&2
  exit 1
fi
if [ "${api_user}" != "${ssh_user}" ]; then
  echo "AWS_SSH_USER (${ssh_user}) does not match the Lightsail user (${api_user})" >&2
  exit 1
fi

host="${AWS_DEPLOY_HOST:?}"
if [ "${host}" != "${api_ip}" ]; then
  resolved="$(getent ahostsv4 "${host}" | awk 'NR == 1 {print $1}')"
  if [ "${resolved}" != "${api_ip}" ]; then
    echo "AWS_DEPLOY_HOST does not match the instance public IP" >&2
    exit 1
  fi
fi

staging="$(mktemp -d "${workdir}/staging.XXXXXX")"
cp deploy/aws/docker-compose.yml deploy/aws/Caddyfile deploy/aws/.env.example "${staging}/"
cp -a deploy/aws/nginx "${staging}/nginx"
mkdir -p "${staging}/scripts" "${staging}/db/init"
cp deploy/aws/scripts/remote-deploy.sh deploy/aws/scripts/pg-dump.sh "${staging}/scripts/"
cp -a db/init/. "${staging}/db/init/"

q_image="$(printf '%q' "${image}")"
q_domain="$(printf '%q' "${domain}")"
q_ip="$(printf '%q' "${api_ip}")"
remote_cmd="set -euo pipefail; payload=\$(mktemp -d); trap 'rm -rf \"\$payload\"' EXIT; tar -xzf - -C \"\$payload\"; IMAGE_REF=${q_image} OOBIR_DOMAIN=${q_domain} HOST_IP=${q_ip} bash \"\$payload/scripts/remote-deploy.sh\""
quoted_cmd="$(printf '%q' "${remote_cmd}")"

strict="accept-new"
if [ -s "${workdir}/known_hosts" ]; then
  strict="yes"
else
  echo "Lightsail returned no SSH host keys; this session accepts the new host key" >&2
fi

ssh_opts=(
  -i "${workdir}/lightsail"
  -o "CertificateFile=${workdir}/lightsail-cert.pub"
  -o "IdentitiesOnly=yes"
  -o "BatchMode=yes"
  -o "PasswordAuthentication=no"
  -o "PreferredAuthentications=publickey"
  -o "StrictHostKeyChecking=${strict}"
  -o "UserKnownHostsFile=${workdir}/known_hosts"
  -o "ConnectTimeout=10"
  -o "ConnectionAttempts=15"
  -o "ServerAliveInterval=15"
  -o "ServerAliveCountMax=4"
)

set -o pipefail
# quoted_cmd is already a single shell word for the remote bash -c.
# shellcheck disable=SC2029
tar -C "${staging}" -czf - . \
  | ssh "${ssh_opts[@]}" "${api_user}@${api_ip}" \
    "sudo -n bash -c ${quoted_cmd}" \
  | tee "${workdir}/remote.log"

if ! grep -qx 'deploy: OK' "${workdir}/remote.log"; then
  echo "remote deploy did not report success" >&2
  exit 1
fi
