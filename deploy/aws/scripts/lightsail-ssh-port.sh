#!/usr/bin/env bash
# Open or close Lightsail tcp/22. open records opened=true only after success.
set -euo pipefail

export AWS_PAGER=""

usage() {
  echo "usage: lightsail-ssh-port.sh open|close" >&2
  exit 2
}

valid_ip() {
  local ip part
  ip="$1"
  [[ "${ip}" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] || return 1
  for part in "${BASH_REMATCH[@]:1}"; do
    if [ "$((10#${part}))" -gt 255 ]; then
      return 1
    fi
  done
}

if [ "$#" -ne 1 ]; then
  usage
fi

action="${1}"
instance="${LIGHTSAIL_INSTANCE_NAME:?}"
region="${AWS_REGION:?}"

if [[ ! "${instance}" =~ ^[[:alnum:]][[:alnum:]_-]*$ ]]; then
  echo "LIGHTSAIL_INSTANCE_NAME is not a Lightsail instance name" >&2
  exit 1
fi
if [[ ! "${region}" =~ ^[a-z]{2}-[a-z]+-[0-9]+$ ]]; then
  echo "AWS_REGION is not an AWS region name" >&2
  exit 1
fi

case "${action}" in
  open)
    if [ -z "${GITHUB_OUTPUT:-}" ]; then
      echo "GITHUB_OUTPUT is not set" >&2
      exit 1
    fi
    runner_ip="$(curl -4 -fsS --max-time 10 https://checkip.amazonaws.com | tr -d '[:space:]')"
    if ! valid_ip "${runner_ip}"; then
      echo "Could not determine the runner public IPv4 address" >&2
      exit 1
    fi
    echo "Opening tcp/22 for ${runner_ip}/32 on ${instance}"
    aws lightsail open-instance-public-ports \
      --region "${region}" \
      --instance-name "${instance}" \
      --port-info "fromPort=22,toPort=22,protocol=tcp,cidrs=${runner_ip}/32"
    printf 'opened=true\n' >> "${GITHUB_OUTPUT}"
    printf 'cidr=%s/32\n' "${runner_ip}" >> "${GITHUB_OUTPUT}"
    ;;
  close)
    echo "Closing tcp/22 on ${instance}"
    attempt=1
    while [ "${attempt}" -le 3 ]; do
      if aws lightsail close-instance-public-ports \
        --region "${region}" \
        --instance-name "${instance}" \
        --port-info "fromPort=22,toPort=22,protocol=tcp"; then
        exit 0
      fi
      attempt=$((attempt + 1))
      sleep 3
    done
    echo "Failed to close tcp/22. Check the instance firewall." >&2
    exit 1
    ;;
  *)
    usage
    ;;
esac
