#!/usr/bin/env bash
# Write an overlay that updates web, app, and daily-sync only.
# Postgres, backups, ingress, and storage are not copied.
set -euo pipefail

dest="${1:?destination directory}"
image_ref="${IMAGE_REF:?}"
if ! printf '%s' "${image_ref}" | grep -Eq '^ghcr\.io/greg-2600/oobir@sha256:[0-9a-f]{64}$'; then
  echo "Refusing unexpected image ref" >&2
  exit 1
fi

root="$(CDPATH='' cd -- "$(dirname -- "$0")/../../.." && pwd)"
overlay="${dest}/overlay"
mkdir -p "${overlay}"

for name in app.yaml daily-sync.yaml web.yaml; do
  python3 - "${root}/deploy/k8s/${name}" "${overlay}/${name}" "${image_ref}" <<'PY'
import re
import sys

src, dst, image = sys.argv[1:]
text = open(src, encoding="utf-8").read()
pattern = re.compile(r"ghcr\.io/greg-2600/oobir(?:@sha256:[0-9a-f]{64}|:[^\s\"']+)?")
updated, count = pattern.subn(image, text)
if count < 1:
    sys.stderr.write(f"no oobir image in {src}\n")
    sys.exit(1)
open(dst, "w", encoding="utf-8").write(updated)
PY
done

digest="${image_ref##*@}"
cat > "${overlay}/kustomization.yaml" <<EOF
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
# image: ${image_ref}
resources:
  - app.yaml
  - daily-sync.yaml
  - web.yaml
images:
  - name: ghcr.io/greg-2600/oobir
    newName: ghcr.io/greg-2600/oobir
    digest: ${digest}
EOF

if grep -E '^[[:space:]]*name:[[:space:]]*oobir-postgres[[:space:]]*$' "${overlay}"/*.yaml; then
  echo "Refusing to render an overlay that names oobir-postgres" >&2
  exit 1
fi
