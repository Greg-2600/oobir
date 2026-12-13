#!/usr/bin/env bash
# Runner side of the Azure Docker Compose deploy. Run from a checkout with
# `az` already logged in (the Deploy workflow uses OIDC). For a manual run,
# set IMAGE_REF to a published digest, or INPUT_IMAGE to a tag for
# deploy/scripts/resolve-image.sh to resolve. DRY_RUN=true builds the bundle
# and prints the plan without calling Azure.
set -euo pipefail

ROOT="$(CDPATH='' cd -- "$(dirname -- "$0")/../../.." && pwd)"
cd "${ROOT}"

group="${AZURE_RESOURCE_GROUP:-netweather-rg}"
vm="${AZURE_VM_NAME:-netweather}"
dry="${DRY_RUN:-false}"

if [[ ! "${group}" =~ ^[[:alnum:]._-]+$ ]]; then
  echo "AZURE_RESOURCE_GROUP has unsupported characters" >&2
  exit 1
fi
if [[ ! "${vm}" =~ ^[[:alnum:]._-]+$ ]]; then
  echo "AZURE_VM_NAME has unsupported characters" >&2
  exit 1
fi
case "${dry}" in
  true | false) ;;
  *)
    echo "DRY_RUN must be true or false" >&2
    exit 1
    ;;
esac

if [ -n "${IMAGE_REF:-}" ]; then
  image="${IMAGE_REF}"
elif [ -n "${INPUT_IMAGE:-}" ]; then
  image="$(INPUT_IMAGE="${INPUT_IMAGE}" bash deploy/scripts/resolve-image.sh)"
else
  echo "IMAGE_REF or INPUT_IMAGE is required" >&2
  exit 1
fi
image="$(printf '%s' "${image}" | tr -d '[:space:]')"
if ! printf '%s' "${image}" | grep -Eq '^ghcr\.io/greg-2600/oobir@sha256:[0-9a-f]{64}$'; then
  echo "Refusing unexpected image ref" >&2
  exit 1
fi

work="$(mktemp -d)"
cleanup() {
  find "${work}" -type f -exec rm -f {} + 2>/dev/null || true
  rm -rf "${work}"
}
trap cleanup EXIT
chmod 700 "${work}"

bundle="${work}/bundle.tar.gz"
tar --exclude='deploy/azure-compose/.env' \
  -czf "${bundle}" deploy/azure-compose db/init
if [ ! -s "${bundle}" ]; then
  echo "Compose bundle is empty" >&2
  exit 1
fi
if tar -tzf "${bundle}" | grep -qx 'deploy/azure-compose/\.env'; then
  echo "Refusing to send a .env file" >&2
  exit 1
fi

b64="$(base64 -w0 "${bundle}")"
script="${work}/run-command.sh"
{
  printf '%s\n' '#!/usr/bin/env bash'
  printf '%s\n' 'set -euo pipefail'
  printf 'export OOBIR_IMAGE=%q\n' "${image}"
  printf 'export BUNDLE_B64=%q\n' "${b64}"
  tail -n +2 deploy/azure-compose/scripts/remote-deploy.sh
} > "${script}"
bash -n "${script}"

echo "Azure Compose VM ${vm} in ${group}"
echo "Image: ${image}"
echo "Bundle: $(wc -c < "${bundle}") bytes"

if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  {
    echo "## Azure Compose deploy"
    echo
    echo "Image: \`${image}\`"
    echo
    echo "VM: \`${vm}\` in \`${group}\`"
    echo
    echo "Dry run: ${dry}"
  } >> "${GITHUB_STEP_SUMMARY}"
fi

if [ "${dry}" = "true" ]; then
  echo "Dry run: not calling az vm run-command."
  exit 0
fi

if ! command -v az >/dev/null 2>&1; then
  echo "az is not installed" >&2
  exit 1
fi

result="${work}/run-command.json"
set +e
az vm run-command invoke \
  --resource-group "${group}" \
  --name "${vm}" \
  --command-id RunShellScript \
  --scripts "@${script}" \
  --output json > "${result}"
status=$?
set -e

cat "${result}"
if [ "${status}" -ne 0 ]; then
  echo "az vm run-command failed with status ${status}" >&2
fi

python3 - "${result}" <<'PY'
import json
import sys

path = sys.argv[1]
try:
    with open(path, encoding="utf-8") as handle:
        doc = json.load(handle)
except (OSError, json.JSONDecodeError) as exc:
    sys.stderr.write(f"run-command returned no JSON ({exc})\n")
    sys.exit(1)
values = doc.get("value") or []
text = "\n".join(item.get("message") or "" for item in values)
code = " ".join(item.get("code") or "" for item in values)
if "deploy: OK" not in text:
    sys.stderr.write(f"remote deploy did not report success ({code or 'unknown'})\n")
    sys.exit(1)
PY

if [ "${status}" -ne 0 ]; then
  exit "${status}"
fi
