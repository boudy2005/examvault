#!/usr/bin/env bash
# ==============================================================================
# ExamVault — Configure Public HTTPS Domain & PUBLIC_BASE_URL in .env
# ==============================================================================
# Detects the current VM public IP via AWS IMDSv2 or Azure IMDS (or accepts an
# explicit --domain FQDN such as *.cloudapp.azure.com), computes a free
# wildcard DNS hostname (<dashed-ip>.sslip.io or nip.io fallback), and updates
# EXAMVAULT_DOMAIN + PUBLIC_BASE_URL inside .env safely (preserving chmod 600).
#
# Usage:
#   ./scripts/set_public_domain.sh [--domain <fqdn>] [--suffix sslip.io|nip.io] [--env-file .env]
# ==============================================================================
set -euo pipefail

DOMAIN=""
SUFFIX="sslip.io"
ENV_FILE=".env"

usage() {
  cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Options:
  --domain FQDN        Use an explicit FQDN (e.g. examvault-abc123.eastus.cloudapp.azure.com)
  --suffix SUFFIX      Wildcard DNS suffix when auto-detecting IP (default: sslip.io; fallback: nip.io)
  --env-file PATH      Path to .env file to update (default: .env)
  -h, --help           Show this help message and exit
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --domain)
      DOMAIN="${2:-}"
      shift 2
      ;;
    --suffix)
      SUFFIX="${2:-}"
      shift 2
      ;;
    --env-file)
      ENV_FILE="${2:-}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "[ERROR] Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

detect_public_ip() {
  local ip="" token=""

  # 1. AWS EC2 IMDSv2
  token="$(curl -fsS --connect-timeout 2 -X PUT \
    "http://169.254.169.254/latest/api/token" \
    -H "X-aws-ec2-metadata-token-ttl-seconds: 60" 2>/dev/null || true)"
  if [[ -n "${token}" ]]; then
    ip="$(curl -fsS --connect-timeout 2 \
      -H "X-aws-ec2-metadata-token: ${token}" \
      "http://169.254.169.254/latest/meta-data/public-ipv4" 2>/dev/null || true)"
  fi

  # 2. Azure VM IMDS fallback
  if [[ -z "${ip}" ]]; then
    ip="$(curl -fsS --connect-timeout 2 \
      -H "Metadata: true" \
      "http://169.254.169.254/metadata/instance/network/interface/0/ipv4/ipAddress/0/publicIpAddress?api-version=2021-02-01&format=text" 2>/dev/null || true)"
  fi

  # Basic IPv4 validation
  if [[ "${ip}" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
    printf '%s' "${ip}"
    return 0
  fi
  return 1
}

upsert_env_var() {
  local file="$1" key="$2" value="$3"
  local tmp_file
  tmp_file="$(mktemp)"
  if [[ -f "${file}" ]]; then
    awk -v k="${key}" -v v="${value}" '
      BEGIN { found = 0 }
      $0 ~ ("^" k "=") { print k "=" v; found = 1; next }
      { print }
      END { if (!found) print k "=" v }
    ' "${file}" > "${tmp_file}"
  else
    printf '%s=%s\n' "${key}" "${value}" > "${tmp_file}"
  fi
  mv "${tmp_file}" "${file}"
  chmod 600 "${file}"
}

if [[ -z "${DOMAIN}" ]]; then
  if ! PUBLIC_IP="$(detect_public_ip)"; then
    echo "[ERROR] Could not auto-detect public IPv4 via AWS IMDSv2 or Azure IMDS." >&2
    echo "        Pass --domain <your-fqdn> explicitly." >&2
    exit 1
  fi
  DASHED_IP="${PUBLIC_IP//./-}"
  DOMAIN="${DASHED_IP}.${SUFFIX}"
fi

# Strip accidental scheme or trailing slash
DOMAIN="${DOMAIN#https://}"
DOMAIN="${DOMAIN#http://}"
DOMAIN="${DOMAIN%/}"

if [[ ! -f "${ENV_FILE}" ]]; then
  echo "[ERROR] ${ENV_FILE} does not exist. Create it from .env.example first." >&2
  exit 1
fi

upsert_env_var "${ENV_FILE}" "EXAMVAULT_DOMAIN" "${DOMAIN}"
upsert_env_var "${ENV_FILE}" "PUBLIC_BASE_URL" "https://${DOMAIN}"

echo "Updated ${ENV_FILE} (mode 600):"
echo "  EXAMVAULT_DOMAIN=${DOMAIN}"
echo "  PUBLIC_BASE_URL=https://${DOMAIN}"
echo ""
echo "App URL : https://${DOMAIN}"
echo "MCP URL : https://${DOMAIN}/mcp"
echo ""
echo "Next step (restart Caddy and mcp-service):"
echo "  AWS   : docker compose -f compose.yaml -f compose.aws.yaml -f compose.https.yaml up -d caddy mcp-service"
echo "  Azure : docker compose -f compose.yaml -f compose.azure.yaml -f compose.https.yaml up -d caddy mcp-service"
