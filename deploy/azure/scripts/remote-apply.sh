#!/usr/bin/env bash
# Runs on the Azure VM as root via az vm run-command.
# Expects a gzipped overlay tar on stdin named by ${payload}.
set -euo pipefail

payload="${payload:?}"
ts="$(date -u +%Y%m%dT%H%M%SZ)"
backup_file="/root/oobir-overlay-backup-${ts}.yaml"
backup_dir="/root/oobir-overlay-backup-${ts}"
install -d -m 0700 /root/oobir-deploy

if [ -f /root/oobir-deploy/overlay/kustomization.yaml ]; then
  cp -a /root/oobir-deploy/overlay/kustomization.yaml "${backup_file}"
  mkdir -p "${backup_dir}"
  cp -a /root/oobir-deploy/overlay/. "${backup_dir}/"
fi

tar -xzf "${payload}" -C /root/oobir-deploy

if grep -E '^[[:space:]]*name:[[:space:]]*oobir-postgres[[:space:]]*$' /root/oobir-deploy/overlay/*.yaml; then
  echo "refusing to apply an overlay that names oobir-postgres" >&2
  exit 1
fi

image_ref="$(sed -n 's/^# image: //p' /root/oobir-deploy/overlay/kustomization.yaml | head -n 1)"
if ! printf '%s' "${image_ref}" | grep -Eq '^ghcr\.io/greg-2600/oobir@sha256:[0-9a-f]{64}$'; then
  echo "overlay is missing a pinned image ref" >&2
  exit 1
fi

if command -v kubectl >/dev/null 2>&1 && kubectl get namespace oobir >/dev/null 2>&1; then
  kube() { kubectl "$@"; }
else
  kube() { k3s kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml "$@"; }
fi

rollback() {
  echo "deploy: failed, attempting rollback" >&2
  if [ -d "${backup_dir}" ]; then
    rm -rf /root/oobir-deploy/overlay
    mkdir -p /root/oobir-deploy/overlay
    cp -a "${backup_dir}/." /root/oobir-deploy/overlay/
  fi
  kube -n oobir rollout undo deployment/oobir-app || true
  kube -n oobir rollout undo deployment/oobir-daily-sync || true
  kube -n oobir rollout undo deployment/oobir-web || true
  exit 1
}

kube apply -k /root/oobir-deploy/overlay
kube -n oobir set image deployment/oobir-app "app=${image_ref}"
kube -n oobir set image deployment/oobir-daily-sync "daily-sync=${image_ref}"
kube -n oobir set image deployment/oobir-web "copy-web-assets=${image_ref}"

if ! kube -n oobir rollout status deployment/oobir-app --timeout=300s; then
  rollback
fi
if ! kube -n oobir rollout status deployment/oobir-daily-sync --timeout=300s; then
  rollback
fi
if ! kube -n oobir rollout status deployment/oobir-web --timeout=300s; then
  rollback
fi

healthy=0
attempt=1
while [ "${attempt}" -le 24 ]; do
  if kube -n oobir exec deploy/oobir-app -c app -- \
    curl -fsS --max-time 10 http://127.0.0.1:2009/api/health; then
    printf '\n'
    healthy=1
    break
  fi
  echo "health attempt ${attempt}/24 failed" >&2
  attempt=$((attempt + 1))
  sleep 5
done
if [ "${healthy}" -ne 1 ]; then
  rollback
fi

printf '%s\n' "deploy: OK"
