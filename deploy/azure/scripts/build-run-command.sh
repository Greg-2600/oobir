#!/usr/bin/env bash
# Print a self contained shell script that applies the rendered overlay.
set -euo pipefail

root_dir="${1:?overlay parent directory}"
if [ ! -f "${root_dir}/overlay/kustomization.yaml" ]; then
  echo "Missing ${root_dir}/overlay/kustomization.yaml" >&2
  exit 1
fi

script_dir="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
payload="$(mktemp)"
trap 'rm -f "${payload}"' EXIT
tar -C "${root_dir}" -czf "${payload}" overlay

cat <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
payload="$(mktemp)"
trap 'rm -f "${payload}"' EXIT
base64 -d > "${payload}" <<'END_PAYLOAD'
EOF
base64 -w0 "${payload}"
printf '\n%s\n' "END_PAYLOAD"
tail -n +2 "${script_dir}/remote-apply.sh"
