#!/usr/bin/env bash
# One time, idempotent host tuning for the 1 GiB Azure VM (Standard_B2ats_v2).
# Runs on the VM as root. Ensures a 2 GiB swapfile that survives reboots,
# a low swappiness, a small journald footprint, and no multipath daemon.
# Touches no secrets, no Docker data, and no application files.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "host-tune: must run as root" >&2
  exit 1
fi

SWAPFILE=/swapfile
if ! swapon --show=NAME --noheadings | grep -qx "${SWAPFILE}"; then
  if [ ! -f "${SWAPFILE}" ]; then
    fallocate -l 2G "${SWAPFILE}"
    chmod 600 "${SWAPFILE}"
    mkswap "${SWAPFILE}" >/dev/null
  fi
  swapon "${SWAPFILE}"
fi
if ! grep -qE "^${SWAPFILE}[[:space:]]" /etc/fstab; then
  printf '%s none swap sw 0 0\n' "${SWAPFILE}" >> /etc/fstab
fi

printf 'vm.swappiness = 20\n' > /etc/sysctl.d/99-oobir-swap.conf
sysctl -q -p /etc/sysctl.d/99-oobir-swap.conf

install -d -m 0755 /etc/systemd/journald.conf.d
printf '[Journal]\nSystemMaxUse=48M\nRuntimeMaxUse=24M\n' \
  > /etc/systemd/journald.conf.d/99-oobir-small.conf
systemctl restart systemd-journald
journalctl --vacuum-size=48M >/dev/null 2>&1 || true

systemctl disable --now multipathd.service multipathd.socket >/dev/null 2>&1 || true

echo "host-tune: OK"
