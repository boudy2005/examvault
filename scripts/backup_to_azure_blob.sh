#!/usr/bin/env bash
# ==============================================================================
# ExamVault — Automated Azure Blob Versioned Backup Script (Managed Identity)
# ==============================================================================
# Runs on the Azure VM using System-Assigned Managed Identity (`az login --identity`)
# with ZERO storage account keys. Backs up:
#   1. Isolated PostgreSQL dumps: review_db.sql.gz & catalog_db.sql.gz (restorable separately!)
#   2. Persistent PDF object store archive: objects.tar.gz (/mnt/examvault-pgdata/objects)
#   3. Live verified catalog JSON export: catalog_export.json
# Uploads all 4 files to the private versioned Azure Blob container and
# optionally generates a User-Delegation SAS URL (Azure counterpart to S3 Presign).
#
# Usage:
#   ./scripts/backup_to_azure_blob.sh --account <storage_account> \
#       [--container examvault-backups] [--project examvault] \
#       [--sas] [--sas-minutes 15] [--redact-sas]
# ==============================================================================
set -euo pipefail

ACCOUNT=""
CONTAINER="examvault-backups"
PROJECT="examvault"
DATA_ROOT="/mnt/examvault-pgdata"
KEY_PREFIX="backups"
GENERATE_SAS=0
SAS_MINUTES=15
REDACT_SAS=0

usage() {
  cat <<EOF
Usage: $(basename "$0") --account NAME [OPTIONS]

Options:
  --account NAME        Target Azure Storage Account name (required)
  --container NAME      Private Blob container name (default: ${CONTAINER})
  --project NAME        Docker Compose project prefix (default: ${PROJECT})
  --data-root PATH      Host path holding objects/ directory (default: ${DATA_ROOT})
  --prefix PREFIX       Blob virtual prefix (default: ${KEY_PREFIX})
  --sas                 Generate a short-lived User-Delegation SAS URL for catalog_export.json
  --sas-minutes MIN     SAS lifetime in minutes (default: ${SAS_MINUTES})
  --redact-sas          Mask sig= signature field when printing SAS URL
  -h, --help            Show this help message and exit
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --account)      ACCOUNT="${2:-}"; shift 2 ;;
    --container)    CONTAINER="${2:-}"; shift 2 ;;
    --project)      PROJECT="${2:-}"; shift 2 ;;
    --data-root)    DATA_ROOT="${2:-}"; shift 2 ;;
    --prefix)       KEY_PREFIX="${2%/}"; shift 2 ;;
    --sas)          GENERATE_SAS=1; shift ;;
    --sas-minutes)  SAS_MINUTES="${2:-15}"; shift 2 ;;
    --redact-sas)   REDACT_SAS=1; shift ;;
    -h|--help)      usage; exit 0 ;;
    *)              echo "[ERROR] Unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ -z "${ACCOUNT}" ]]; then
  echo "[ERROR] --account <storage_account> is required." >&2
  usage >&2
  exit 2
fi

if ! command -v az >/dev/null 2>&1; then
  echo "[ERROR] Azure CLI ('az') is not installed." >&2
  exit 1
fi

PG_CONTAINER="${PROJECT}-postgres-1"
CATALOG_CONTAINER="${PROJECT}-catalog-service-1"

TMP_DIR="$(mktemp -d /var/tmp/examvault-az-backup.XXXXXX)"
cleanup() {
  rm -rf "${TMP_DIR}"
}
trap cleanup EXIT

TIMESTAMP_UTC="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"

echo "[1/5] Authenticating via VM System-Assigned Managed Identity (zero keys)..."
az login --identity --only-show-errors >/dev/null

echo "[2/5] Dumping isolated PostgreSQL databases separately (${PG_CONTAINER})..."
docker exec "${PG_CONTAINER}" sh -c \
  'pg_dump -U "${POSTGRES_USER:-postgres}" --clean --if-exists review_db' \
  | gzip -9 > "${TMP_DIR}/review_db.sql.gz"

docker exec "${PG_CONTAINER}" sh -c \
  'pg_dump -U "${POSTGRES_USER:-postgres}" --clean --if-exists catalog_db' \
  | gzip -9 > "${TMP_DIR}/catalog_db.sql.gz"

echo "[3/5] Archiving PDF object store (${DATA_ROOT}/objects) & exporting catalog JSON..."
if [[ -d "${DATA_ROOT}/objects" ]]; then
  tar -czf "${TMP_DIR}/objects.tar.gz" -C "${DATA_ROOT}" objects
else
  echo "[WARN] ${DATA_ROOT}/objects not found; creating empty objects archive." >&2
  mkdir -p "${TMP_DIR}/empty_objects"
  tar -czf "${TMP_DIR}/objects.tar.gz" -C "${TMP_DIR}" empty_objects
fi

RAW_CATALOG="$(docker exec "${CATALOG_CONTAINER}" python -c \
  "import urllib.request, sys; sys.stdout.write(urllib.request.urlopen('http://127.0.0.1:8002/api/catalog/exams', timeout=10).read().decode())")"

cat <<EOF > "${TMP_DIR}/catalog_export.json"
{
  "exported_at_utc": "${TIMESTAMP_UTC}",
  "cloud": "azure",
  "catalog": ${RAW_CATALOG}
}
EOF

echo "[4/5] Uploading versioned backups to https://${ACCOUNT}.blob.core.windows.net/${CONTAINER}/${KEY_PREFIX}/..."
for fname in review_db.sql.gz catalog_db.sql.gz objects.tar.gz catalog_export.json; do
  az storage blob upload \
    --auth-mode login \
    --account-name "${ACCOUNT}" \
    --container-name "${CONTAINER}" \
    --name "${KEY_PREFIX}/${fname}" \
    --file "${TMP_DIR}/${fname}" \
    --overwrite true \
    --only-show-errors >/dev/null
done

echo "[5/5] Verifying Azure Blob object versions..."
az storage blob list \
  --auth-mode login \
  --account-name "${ACCOUNT}" \
  --container-name "${CONTAINER}" \
  --prefix "${KEY_PREFIX}/" \
  --include v \
  --query "[].{Name:name,VersionId:versionId,Current:isCurrentVersion,Size:properties.contentLength}" \
  --output table \
  --only-show-errors

if [[ "${GENERATE_SAS}" -eq 1 ]]; then
  EXPIRY="$(date -u -d "+${SAS_MINUTES} minutes" +"%Y-%m-%dT%H:%MZ")"
  SAS_URL="$(az storage blob generate-sas \
    --as-user \
    --auth-mode login \
    --account-name "${ACCOUNT}" \
    --container-name "${CONTAINER}" \
    --name "${KEY_PREFIX}/catalog_export.json" \
    --permissions r \
    --expiry "${EXPIRY}" \
    --https-only \
    --full-uri \
    --output tsv \
    --only-show-errors)"
  if [[ "${REDACT_SAS}" -eq 1 ]]; then
    SAS_URL="$(echo "${SAS_URL}" | sed -E 's/(sig=)[^&]+/\1REDACTED_SAS_SIGNATURE/g; s/(skoid=)[^&]+/\1REDACTED_OID/g; s/(sktid=)[^&]+/\1REDACTED_TID/g')"
  fi
  echo ""
  echo "User-Delegation SAS URL (valid ${SAS_MINUTES}m until ${EXPIRY}):"
  echo "${SAS_URL}"
fi

echo "[SUCCESS] Azure Blob backup completed at ${TIMESTAMP_UTC}."
