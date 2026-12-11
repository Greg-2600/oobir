#!/usr/bin/env bash
# Resolve a tag or digest to ghcr.io/greg-2600/oobir@sha256:...
# Writes the ref to stdout and, in Actions, to GITHUB_OUTPUT as ref=.
set -euo pipefail

repo="greg-2600/oobir"
prefix="ghcr.io/${repo}"
event="${GITHUB_EVENT_NAME:-workflow_dispatch}"
input="${INPUT_IMAGE:-}"

if [ -z "${input}" ]; then
  case "${event}" in
    workflow_run)
      input="sha-${HEAD_SHA:?HEAD_SHA is required after publish-image}"
      ;;
    release)
      input="${RELEASE_TAG:?RELEASE_TAG is required for a release deploy}"
      ;;
    workflow_dispatch)
      input="sha-${GITHUB_SHA:?GITHUB_SHA is required}"
      ;;
    *)
      echo "Cannot choose an image for event ${event}" >&2
      exit 1
      ;;
  esac
fi

input="$(printf '%s' "${input}" | tr -d '[:space:]')"

manifest=""
expected=""
case "${input}" in
  sha256:[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]*)
    manifest="${input}"
    expected="${input}"
    ;;
  "${prefix}@sha256:"*)
    manifest="${input#*@}"
    expected="${manifest}"
    ;;
  "${prefix}:"*)
    manifest="${input#*:}"
    ;;
  */*)
    echo "Refusing image outside ${prefix}" >&2
    exit 1
    ;;
  *)
    manifest="${input}"
    ;;
esac

if [ -n "${expected}" ]; then
  if ! printf '%s' "${expected}" | grep -Eq '^sha256:[0-9a-f]{64}$'; then
    echo "Image digest is not sha256 and 64 hex characters" >&2
    exit 1
  fi
elif ! printf '%s' "${manifest}" | grep -Eq '^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$'; then
  echo "Image tag is empty or uses unsupported characters" >&2
  exit 1
fi

token_json="$(
  curl -fsSL --retry 3 --retry-delay 2 \
    "https://ghcr.io/token?service=ghcr.io&scope=repository:${repo}:pull"
)"
token="$(
  printf '%s' "${token_json}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"], end="")'
)"

accept="application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"
headers="$(
  curl -fsSL --retry 3 --retry-delay 2 -D - -o /dev/null \
    -H "Authorization: Bearer ${token}" \
    -H "Accept: ${accept}" \
    "https://ghcr.io/v2/${repo}/manifests/${manifest}"
)"
digest="$(
  printf '%s\n' "${headers}" | python3 -c '
import sys
vals = []
for line in sys.stdin:
    if line.lower().startswith("docker-content-digest:"):
        vals.append(line.split(":", 1)[1].strip())
print(vals[-1] if vals else "", end="")
'
)"

if ! printf '%s' "${digest}" | grep -Eq '^sha256:[0-9a-f]{64}$'; then
  echo "GHCR did not return a digest for ${prefix} manifest ${manifest}" >&2
  exit 1
fi
if [ -n "${expected}" ] && [ "${digest}" != "${expected}" ]; then
  echo "GHCR digest does not match the requested digest" >&2
  exit 1
fi

ref="${prefix}@${digest}"
if [ -n "${GITHUB_OUTPUT:-}" ]; then
  printf 'ref=%s\n' "${ref}" >> "${GITHUB_OUTPUT}"
fi
printf '%s\n' "${ref}"
