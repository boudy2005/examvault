#!/usr/bin/env bash
# ==============================================================================
# ExamVault — Azure Managed Identity Least-Privilege Positive & Negative Test
# ==============================================================================
# Run ON THE AZURE VM to prove System-Assigned Managed Identity boundaries:
#   1. POSITIVE: Uploading a blob to the scoped backup container succeeds.
#   2. NEGATIVE: Listing VMs (`az vm list`) returns empty / AuthorizationFailed.
#   3. NEGATIVE: Self-escalating to Owner (`az role assignment create`) fails with AuthorizationFailed.
#   4. NEGATIVE: Listing storage accounts (`az storage account list`) returns empty / denied.
#
# Usage (on Azure VM):
#   ./scripts/azure_identity_deny_test.sh --account <storage_account> [--container examvault-backups]
# ==============================================================================
set -euo pipefail

ACCOUNT=""
CONTAINER="examvault-backups"
FAILED=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --account)   ACCOUNT="${2:-}"; shift 2 ;;
    --container) CONTAINER="${2:-}"; shift 2 ;;
    -h|--help)
      echo "Usage: $(basename "$0") --account <storage_account> [--container examvault-backups]"
      exit 0
      ;;
    *) echo "[ERROR] Unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ -z "${ACCOUNT}" ]]; then
  echo "[ERROR] --account <storage_account> is required." >&2
  exit 2
fi

echo "=== Authenticating via Azure VM Managed Identity (IMDS, zero static keys) ==="
az login --identity --only-show-errors >/dev/null
SUB_ID="$(az account show --query id -o tsv)"
PRINCIPAL_ID="$(az account show --query user.name -o tsv)"
echo "Subscription : ${SUB_ID}"
echo "Identity     : ${PRINCIPAL_ID}"

# 1. Positive test: Upload a small probe blob to the permitted container
echo ""
echo "[1/4] POSITIVE: Upload probe blob to ${ACCOUNT}/${CONTAINER}..."
PROBE_FILE="$(mktemp)"
trap 'rm -f "${PROBE_FILE}"' EXIT
printf 'examvault managed identity probe %s\n' "$(date -u +"%Y-%m-%dT%H:%M:%SZ")" > "${PROBE_FILE}"
if az storage blob upload \
  --auth-mode login \
  --account-name "${ACCOUNT}" \
  --container-name "${CONTAINER}" \
  --name "probes/identity-check.txt" \
  --file "${PROBE_FILE}" \
  --overwrite true \
  --only-show-errors >/dev/null; then
  echo "  [PASS] Scoped blob write succeeded via Managed Identity."
else
  echo "  [FAIL] Expected scoped blob write to succeed." >&2
  FAILED=1
fi

# 2. Negative test: List VMs (should be empty or AuthorizationFailed)
echo ""
echo "[2/4] NEGATIVE: az vm list (must return empty [] or AuthorizationFailed)..."
set +e
VM_OUT="$(az vm list -o json 2>&1)"
VM_CODE=$?
set -e
echo "      Output: ${VM_OUT}"
if [[ "${VM_CODE}" -ne 0 ]] || [[ "${VM_OUT}" == "[]" ]]; then
  echo "  [PASS] VM cannot enumerate VMs across subscription."
else
  echo "  [FAIL] Unexpected VM visibility for Managed Identity." >&2
  FAILED=1
fi

# 3. Negative test: Privilege escalation via role assignment create
echo ""
echo "[3/4] NEGATIVE: Attempt Owner role assignment (must fail with AuthorizationFailed)..."
VM_OID="$(curl -fsS -H "Metadata: true" \
  "http://169.254.169.254/metadata/identity/oauth2/token?api-version=2018-02-01&resource=https://management.azure.com/" \
  | python3 -c "import sys,json,base64; tok=json.load(sys.stdin)['access_token'].split('.')[1]; tok+='='*(-len(tok)%4); print(json.loads(base64.urlsafe_b64decode(tok))['oid'])")"
set +e
ROLE_OUT="$(az role assignment create \
  --assignee-object-id "${VM_OID}" \
  --assignee-principal-type ServicePrincipal \
  --role Owner \
  --scope "/subscriptions/${SUB_ID}" 2>&1)"
ROLE_CODE=$?
set -e
echo "      Output: ${ROLE_OUT}"
if [[ "${ROLE_CODE}" -ne 0 ]] && echo "${ROLE_OUT}" | grep -qiE "AuthorizationFailed|Forbidden|does not have authorization"; then
  echo "  [PASS] Role escalation blocked with AuthorizationFailed."
else
  echo "  [FAIL] Expected AuthorizationFailed on role escalation attempt!" >&2
  FAILED=1
fi

# 4. Negative test: List storage accounts (control plane should be empty or denied)
echo ""
echo "[4/4] NEGATIVE: az storage account list (must return empty [] or AuthorizationFailed)..."
set +e
SA_OUT="$(az storage account list -o json 2>&1)"
SA_CODE=$?
set -e
echo "      Output: ${SA_OUT}"
if [[ "${SA_CODE}" -ne 0 ]] || [[ "${SA_OUT}" == "[]" ]]; then
  echo "  [PASS] VM cannot list storage accounts at the ARM control plane."
else
  echo "  [FAIL] Unexpected storage account control-plane access." >&2
  FAILED=1
fi

echo ""
if [[ "${FAILED}" -eq 0 ]]; then
  echo "[SUCCESS] Azure Managed Identity least-privilege boundaries verified."
  exit 0
else
  echo "[FAILED] One or more Managed Identity boundary checks failed." >&2
  exit 1
fi
