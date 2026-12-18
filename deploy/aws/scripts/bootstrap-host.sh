#!/usr/bin/env bash
# One time host setup for the Lightsail box. Run as root. Idempotent.
# Installs Docker, the Compose plugin, a 2 GB swap file, and the dump cron.
# SSM is documented at the end and is not installed: Lightsail has no native SSM.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Run this script as root." >&2
  exit 1
fi

arch="$(uname -m)"
if [ "${arch}" != "x86_64" ]; then
  echo "This host is ${arch}. The published oobir image is linux/amd64 only." >&2
  exit 1
fi

compose_version="v5.8.1"
compose_sha="cf2713394ca63900da5d00e0be12045634cea93a504e1ab2f2ae24eed7f2d359"

install_packages_debian() {
  export DEBIAN_FRONTEND=noninteractive
  apt-get update
  apt-get install -y ca-certificates curl tar cron docker.io
  systemctl enable --now docker
  systemctl enable --now cron
}

install_packages_amzn() {
  dnf install -y ca-certificates curl tar cronie docker
  systemctl enable --now docker
  systemctl enable --now crond
}

if [ -r /etc/os-release ]; then
  # shellcheck disable=SC1091
  . /etc/os-release
else
  ID=""
fi

case "${ID:-}" in
  ubuntu | debian)
    install_packages_debian
    ;;
  amzn | fedora | rhel)
    install_packages_amzn
    ;;
  *)
    echo "Unsupported distro: ${ID:-unknown}. Use Ubuntu or Amazon Linux." >&2
    exit 1
    ;;
esac

install_compose_plugin() {
  plugin_dir="/usr/local/lib/docker/cli-plugins"
  install -d "${plugin_dir}" /usr/libexec/docker/cli-plugins
  tmp="$(mktemp)"
  curl -fsSL \
    "https://github.com/docker/compose/releases/download/${compose_version}/docker-compose-linux-x86_64" \
    -o "${tmp}"
  echo "${compose_sha}  ${tmp}" | sha256sum -c -
  install -m 0755 "${tmp}" "${plugin_dir}/docker-compose"
  ln -sfn "${plugin_dir}/docker-compose" /usr/libexec/docker/cli-plugins/docker-compose
  rm -f "${tmp}"
}

if ! docker compose version >/dev/null 2>&1; then
  install_compose_plugin
fi
docker compose version

install_swap() {
  swap_file="/swapfile"
  if ! swapon --show | awk 'NR > 1 {print $1}' | grep -qx "${swap_file}"; then
    if [ ! -f "${swap_file}" ]; then
      if ! fallocate -l 2G "${swap_file}"; then
        dd if=/dev/zero of="${swap_file}" bs=1M count=2048
      fi
      chmod 600 "${swap_file}"
      mkswap "${swap_file}"
    fi
    swapon "${swap_file}"
  fi
  if ! grep -qE '^/swapfile[[:space:]]' /etc/fstab; then
    printf '%s\n' '/swapfile none swap sw 0 0' >> /etc/fstab
  fi
}

install_swap

if [ -n "${SUDO_USER:-}" ] && [ "${SUDO_USER}" != "root" ]; then
  usermod -aG docker "${SUDO_USER}"
fi

install -d -m 0750 /opt/oobir /opt/oobir/backups /opt/oobir/scripts /opt/oobir/db/init

script_dir="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
if [ -f "${script_dir}/pg-dump.sh" ]; then
  install -m 0755 "${script_dir}/pg-dump.sh" /opt/oobir/scripts/pg-dump.sh
  cat > /etc/cron.d/oobir-pg-dump <<'EOF'
SHELL=/bin/sh
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
30 3 * * * root /opt/oobir/scripts/pg-dump.sh >> /var/log/oobir-pg-dump.log 2>&1
EOF
  chmod 0644 /etc/cron.d/oobir-pg-dump
fi

cat <<'EOF'

Host packages are installed.
Create /opt/oobir/.env before the first deploy. Names only, values on the host:
  POSTGRES_PASSWORD
  OOBIR_API_KEYS
  OOBIR_LLM_API_KEY   (optional)
chmod 600 /opt/oobir/.env
The deploy workflow never writes this file.

Open Lightsail ports 80 and 443 to the public. Leave port 22 closed.
The deploy workflow opens port 22 to the runner for one SSH session, then closes it.

SSM is not part of this path. Lightsail has no native Systems Manager.
The deploy uses a short lived key from `aws lightsail get-instance-access-details`
(fields certKey and privateKey) over a single SSH session.

EC2 alternative, not used by the workflow: an Amazon Linux or Ubuntu AMI on
t3.small or t3a.small already includes the SSM agent. Attach an instance
profile that allows AmazonSSMManagedInstanceCore, keep port 22 closed, and
send the same remote script with `aws ssm send-command` and document
AWS-RunShellScript. That needs a different IAM policy than the Lightsail role.
Do not install the SSM agent on Lightsail unless you also create a hybrid
activation. The workflow will not call SSM.
EOF
