#!/usr/bin/env bash
# Fail when a required repository variable was not passed in the environment.
set -euo pipefail

missing=0
for name in "$@"; do
  if [ -z "${!name:-}" ]; then
    echo "Missing repository variable: ${name}" >&2
    missing=1
  fi
done

exit "${missing}"
