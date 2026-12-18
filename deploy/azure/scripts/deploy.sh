#!/usr/bin/env bash
# Runner side of the Azure deploy. Dry run authenticates and prints the overlay.
set -euo pipefail

ROOT="$(CDPATH='' cd -- "$(dirname -- "$0")/../../.." && pwd)"
cd "${ROOT}"

image="${IMAGE_REF:?}"
dry="${DRY_RUN:?}"
group="${AZURE_RESOURCE_GROUP:?}"
vm="${AZURE_VM_NAME:?}"

if [[ ! "${group}" =~ ^[[:alnum:]._-]+$ ]]; then
  echo "AZURE_RESOURCE_GROUP has unsupported characters" >&2
  exit 1
fi
if [[ ! "${vm}" =~ ^[[:alnum:]._-]+$ ]]; then
  echo "AZURE_VM_NAME has unsupported characters" >&2
  exit 1
fi

work="$(mktemp -d)"
trap 'rm -rf "${work}"' EXIT
IMAGE_REF="${image}" bash deploy/azure/scripts/render-overlay.sh "${work}"

echo "Azure VM ${vm} in ${group}"
az vm show \
  --resource-group "${group}" \
  --name "${vm}" \
  --query '{name:name,location:location,provisioningState:provisioningState}' \
  --output json

echo "Overlay kustomization:"
cat "${work}/overlay/kustomization.yaml"

if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  {
    echo "## Azure deploy"
    echo
    echo "Image: \`${image}\`"
    echo
    echo "VM: \`${vm}\`"
    echo
    echo "Dry run: ${dry}"
  } >> "${GITHUB_STEP_SUMMARY}"
fi

if [ "${dry}" = "true" ]; then
  echo "Dry run: not calling az vm run-command."
  exit 0
fi

script="${work}/run-command.sh"
bash deploy/azure/scripts/build-run-command.sh "${work}" > "${script}"
result="${work}/run-command.json"
set +e
az vm run-command invoke \
  --resource-group "${group}" \
  --name "${vm}" \
  --command-id RunShellScript \
  --scripts "@${script}" \
  --output json > "${result}"
set -e

python3 - "${result}" <<'PY'
import json
import sys

path = sys.argv[1]
try:
    doc = json.load(open(path, encoding="utf-8"))
except (OSError, json.JSONDecodeError) as exc:
    sys.stderr.write(f"run-command returned no JSON ({exc})\n")
    sys.exit(1)
values = doc.get("value") or []
text = "\n".join(item.get("message") or "" for item in values)
code = " ".join(item.get("code") or "" for item in values)
sys.stdout.write(text + "\n")
if "succeeded" not in code.lower():
    sys.stderr.write(f"run-command status: {code or 'unknown'}\n")
    sys.exit(1)
if "deploy: OK" not in text:
    sys.stderr.write("remote deploy did not report success\n")
    sys.exit(1)
PY
