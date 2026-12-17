#!/usr/bin/env bash
# ==============================================================================
# ExamVault — Automated PostgreSQL & Catalog S3 Versioned Backup Script (R7 / T7)
# ==============================================================================
# Creates a consistent compressed PostgreSQL logical backup (review_db and
# catalog_db) plus a live verified-catalog JSON export, uploads them to the
# private versioned Amazon S3 bucket, lists the resulting S3 VersionIds, and
# optionally generates a short-lived presigned download URL.
#
# Authentication: Uses EC2 IAM Instance Profile (LabRole) — ZERO embedded keys.
#
# Usage:
#   ./scripts/backup_to_s3.sh [--bucket examvault-archive-645450316037] \
#                             [--presign] [--redact-presign] [--expires-in 900]
# ==============================================================================

set -euo pipefail

REGION="${AWS_DEFAULT_REGION:-us-east-1}"
BUCKET="examvault-archive-645450316037"
KEY_PREFIX="backups"
PG_CONTAINER="examvault-postgres-1"
CATALOG_API_URL="http://127.0.0.1/api/catalog/exams"
GENERATE_PRESIGN=0
REDACT_PRESIGN=0
EXPIRES_IN=900

usage() {
  cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Options:
  --bucket NAME            Target versioned S3 bucket (default: ${BUCKET})
  --region REGION          AWS region (default: ${REGION})
  --key-prefix PREFIX      S3 key prefix (default: ${KEY_PREFIX})
  --pg-container NAME      PostgreSQL container name (default: ${PG_CONTAINER})
  --catalog-url URL        Local catalog API endpoint (default: ${CATALOG_API_URL})
  --presign                Print a short-lived presigned URL for catalog export
  --redact-presign         Mask temporary token/signature fields in presigned output
  --expires-in SECONDS     Presigned URL TTL in seconds (default: ${EXPIRES_IN})
  -h, --help               Show this help message and exit
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --bucket)
      BUCKET="$2"
      shift 2
      ;;
    --region)
      REGION="$2"
      shift 2
      ;;
    --key-prefix)
      KEY_PREFIX="${2%/}"
      shift 2
      ;;
    --pg-container)
      PG_CONTAINER="$2"
      shift 2
      ;;
    --catalog-url)
      CATALOG_API_URL="$2"
      shift 2
      ;;
    --presign)
      GENERATE_PRESIGN=1
      shift
      ;;
    --redact-presign)
      REDACT_PRESIGN=1
      shift
      ;;
    --expires-in)
      EXPIRES_IN="$2"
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

TMP_DIR="$(mktemp -d /tmp/examvault-backup.XXXXXX)"
cleanup() {
  rm -rf "${TMP_DIR}"
}
trap cleanup EXIT

if ! aws s3api head-bucket --bucket "${BUCKET}" --region "${REGION}" >/dev/null 2>&1; then
  if aws s3api head-bucket --bucket "${BUCKET}-cse363" --region "${REGION}" >/dev/null 2>&1; then
    BUCKET="${BUCKET}-cse363"
  else
    echo "[ERROR] Target S3 bucket '${BUCKET}' does not exist or is inaccessible." >&2
    exit 1
  fi
fi

TIMESTAMP_UTC="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
PG_DUMP_FILE="${TMP_DIR}/examvault_postgres_dump.sql.gz"
CATALOG_EXPORT_FILE="${TMP_DIR}/examvault_catalog_export.json"

echo "[1/4] Dumping isolated PostgreSQL databases from '${PG_CONTAINER}'..."
docker exec "${PG_CONTAINER}" sh -c \
  'pg_dump -U "${POSTGRES_USER:-postgres}" --clean --if-exists review_db && pg_dump -U "${POSTGRES_USER:-postgres}" --clean --if-exists catalog_db' \
  | gzip -9 > "${PG_DUMP_FILE}"

echo "[2/4] Exporting verified exam catalog JSON from '${CATALOG_API_URL}'..."
RAW_CATALOG="$(curl -fsS "${CATALOG_API_URL}")"
cat <<EOF > "${CATALOG_EXPORT_FILE}"
{
  "exported_at_utc": "${TIMESTAMP_UTC}",
  "catalog": ${RAW_CATALOG}
}
EOF

PG_S3_KEY="${KEY_PREFIX}/examvault_postgres_dump.sql.gz"
CAT_S3_KEY="${KEY_PREFIX}/examvault_catalog_export.json"

echo "[3/4] Uploading backups to private versioned bucket s3://${BUCKET}/${KEY_PREFIX}/..."
aws s3api put-object \
  --region "${REGION}" \
  --bucket "${BUCKET}" \
  --key "${PG_S3_KEY}" \
  --body "${PG_DUMP_FILE}" \
  --content-type "application/gzip" >/dev/null

aws s3api put-object \
  --region "${REGION}" \
  --bucket "${BUCKET}" \
  --key "${CAT_S3_KEY}" \
  --body "${CATALOG_EXPORT_FILE}" \
  --content-type "application/json" >/dev/null

echo "[4/4] Verifying latest S3 object versions..."
aws s3api list-object-versions \
  --region "${REGION}" \
  --bucket "${BUCKET}" \
  --prefix "${KEY_PREFIX}/" \
  --query 'Versions[0:6].{Key:Key,VersionId:VersionId,IsLatest:IsLatest,Size:Size,LastModified:LastModified}' \
  --output table

if [[ "${GENERATE_PRESIGN}" -eq 1 ]]; then
  PRESIGNED_URL="$(aws s3 presign "s3://${BUCKET}/${CAT_S3_KEY}" --expires-in "${EXPIRES_IN}" --region "${REGION}")"
  if [[ "${REDACT_PRESIGN}" -eq 1 ]]; then
    PRESIGNED_URL="$(echo "${PRESIGNED_URL}" | sed -E 's/(X-Amz-Credential=)[^&]+/\1REDACTED_ROLE_CREDENTIAL/g; s/(X-Amz-Security-Token=)[^&]+/\1REDACTED_STS_TOKEN/g; s/(X-Amz-Signature=)[^&]+/\1REDACTED_HEX_SIGNATURE/g')"
  fi
  echo ""
  echo "Presigned Catalog Export URL (TTL ${EXPIRES_IN}s):"
  echo "${PRESIGNED_URL}"
fi

echo "[SUCCESS] Backup completed at ${TIMESTAMP_UTC}."
