#!/usr/bin/env bash
# Read only check that the Lightsail instance exists and the host variable matches.
set -euo pipefail

export AWS_PAGER=""

instance="${LIGHTSAIL_INSTANCE_NAME:?}"
region="${AWS_REGION:?}"
host="${AWS_DEPLOY_HOST:?}"
image="${IMAGE_REF:?}"
dry="${DRY_RUN:?}"

if [[ ! "${instance}" =~ ^[[:alnum:]][[:alnum:]_-]*$ ]]; then
  echo "LIGHTSAIL_INSTANCE_NAME is not a Lightsail instance name" >&2
  exit 1
fi

info="$(
  aws lightsail get-instance \
    --region "${region}" \
    --instance-name "${instance}" \
    --query 'instance.{name:name,state:state.name,publicIp:publicIpAddress,blueprint:blueprintName,bundle:bundleId}' \
    --output json
)"
printf '%s\n' "${info}"

public_ip="$(
  printf '%s' "${info}" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("publicIp") or "", end="")'
)"
if [ -z "${public_ip}" ]; then
  echo "Lightsail did not return a public IP for ${instance}" >&2
  exit 1
fi

if [ "${host}" = "${public_ip}" ]; then
  :
elif command -v getent >/dev/null 2>&1; then
  resolved="$(getent ahostsv4 "${host}" | awk 'NR == 1 {print $1}')"
  if [ "${resolved}" != "${public_ip}" ]; then
    echo "AWS_DEPLOY_HOST does not match the instance public IP ${public_ip}" >&2
    exit 1
  fi
else
  echo "AWS_DEPLOY_HOST does not match the instance public IP ${public_ip}" >&2
  exit 1
fi

echo "Image: ${image}"
echo "Dry run: ${dry}"
if [ "${dry}" = "true" ]; then
  echo "Dry run: port 22 stays closed and the host is not changed."
fi

if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  {
    echo "## AWS deploy"
    echo
    echo "Image: \`${image}\`"
    echo
    echo "Instance: \`${instance}\`"
    echo
    echo "Dry run: ${dry}"
  } >> "${GITHUB_STEP_SUMMARY}"
fi
