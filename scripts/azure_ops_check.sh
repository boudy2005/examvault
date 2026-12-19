#!/usr/bin/env bash
# ==============================================================================
# ExamVault — Azure Operations & Security Readiness Audit (Workstation CLI)
# ==============================================================================
# Runs from the operator workstation (after `az login`) to verify Azure VM state,
# LUN 0 data disk attachment, private/versioned Blob Storage security flags,
# least-privilege Managed Identity RBAC scope, and NSG inbound rules.
#
# Usage:
#   ./scripts/azure_ops_check.sh --resource-group <rg> --vm <vm_name> --storage-account <acct>
# ==============================================================================
set -euo pipefail

RG=""
VM_NAME="examvault-vm"
STORAGE_ACCOUNT=""
NSG_NAME="examvault-public-nsg"
FAILED=0

usage() {
  cat <<EOF
Usage: $(basename "$0") --resource-group RG --storage-account NAME [OPTIONS]

Options:
  --resource-group RG       Azure Resource Group name (required)
  --storage-account NAME    Azure Storage Account name (required)
  --vm NAME                 Azure VM name (default: ${VM_NAME})
  --nsg NAME                Public subnet NSG name (default: ${NSG_NAME})
  -h, --help                Show this help message and exit
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --resource-group)  RG="${2:-}"; shift 2 ;;
    --vm)              VM_NAME="${2:-}"; shift 2 ;;
    --storage-account) STORAGE_ACCOUNT="${2:-}"; shift 2 ;;
    --nsg)             NSG_NAME="${2:-}"; shift 2 ;;
    -h|--help)         usage; exit 0 ;;
    *)                 echo "[ERROR] Unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ -z "${RG}" || -z "${STORAGE_ACCOUNT}" ]]; then
  echo "[ERROR] --resource-group and --storage-account are required." >&2
  usage >&2
  exit 2
fi

if ! command -v az >/dev/null 2>&1; then
  echo "[ERROR] Azure CLI ('az') is not installed or not in PATH." >&2
  exit 1
fi

pass() { echo "  [PASS] $*"; }
fail() { echo "  [FAIL] $*" >&2; FAILED=1; }

echo "========================================================================"
echo " ExamVault Azure Operations & Security Audit"
echo " Timestamp (UTC): $(date -u +"%Y-%m-%dT%H:%M:%SZ") | RG: ${RG}"
echo "========================================================================"

echo ""
echo "[1/6] Checking active Azure CLI subscription..."
if az account show --query "{Subscription:name,Id:id,Tenant:tenantId,User:user.name}" -o table; then
  pass "Azure CLI authenticated"
else
  fail "Azure CLI is not authenticated (run 'az login')"
fi

echo ""
echo "[2/6] Checking VM power state (${VM_NAME})..."
POWER_STATE="$(az vm get-instance-view -g "${RG}" -n "${VM_NAME}" \
  --query "instanceView.statuses[?starts_with(code, 'PowerState/')].displayStatus | [0]" -o tsv || true)"
echo "      PowerState: ${POWER_STATE:-unknown}"
if [[ "${POWER_STATE}" == "VM running" ]]; then
  pass "VM '${VM_NAME}' is running"
else
  fail "VM '${VM_NAME}' state is '${POWER_STATE:-unknown}' (expected 'VM running')"
fi

echo ""
echo "[3/6] Checking persistent data disk attached at LUN 0..."
LUN0_DISK="$(az vm show -g "${RG}" -n "${VM_NAME}" \
  --query "storageProfile.dataDisks[?lun==\`0\`].name | [0]" -o tsv || true)"
if [[ -n "${LUN0_DISK}" ]]; then
  pass "Data disk '${LUN0_DISK}' is attached at LUN 0"
else
  fail "No data disk found at LUN 0 on VM '${VM_NAME}'"
fi

echo ""
echo "[4/6] Checking Blob Storage security flags & versioning (${STORAGE_ACCOUNT})..."
ALLOW_PUBLIC="$(az storage account show -g "${RG}" -n "${STORAGE_ACCOUNT}" --query "allowBlobPublicAccess" -o tsv)"
ALLOW_SHARED_KEY="$(az storage account show -g "${RG}" -n "${STORAGE_ACCOUNT}" --query "allowSharedKeyAccess" -o tsv)"
VERSIONING="$(az storage account blob-service-properties show -g "${RG}" -n "${STORAGE_ACCOUNT}" --query "isVersioningEnabled" -o tsv)"
echo "      allowBlobPublicAccess=${ALLOW_PUBLIC} | allowSharedKeyAccess=${ALLOW_SHARED_KEY} | isVersioningEnabled=${VERSIONING}"

[[ "${ALLOW_PUBLIC}" == "false" ]]     && pass "Public blob access disabled" || fail "allowBlobPublicAccess is '${ALLOW_PUBLIC}' (expected false)"
[[ "${ALLOW_SHARED_KEY}" == "false" ]] && pass "Shared account keys disabled" || fail "allowSharedKeyAccess is '${ALLOW_SHARED_KEY}' (expected false)"
[[ "${VERSIONING}" == "true" ]]        && pass "Blob versioning enabled"     || fail "isVersioningEnabled is '${VERSIONING}' (expected true)"

echo ""
echo "[5/6] Checking VM System-Assigned Managed Identity RBAC scope..."
PRINCIPAL_ID="$(az vm show -g "${RG}" -n "${VM_NAME}" --query "identity.principalId" -o tsv)"
STORAGE_ID="$(az storage account show -g "${RG}" -n "${STORAGE_ACCOUNT}" --query "id" -o tsv)"
ROLES_TABLE="$(az role assignment list --assignee "${PRINCIPAL_ID}" --all \
  --query "[].{Role:roleDefinitionName,Scope:scope}" -o table)"
echo "${ROLES_TABLE}"
ROLE_COUNT="$(az role assignment list --assignee "${PRINCIPAL_ID}" --all --query "length(@)" -o tsv)"
FIRST_ROLE="$(az role assignment list --assignee "${PRINCIPAL_ID}" --all --query "[0].roleDefinitionName" -o tsv)"
FIRST_SCOPE="$(az role assignment list --assignee "${PRINCIPAL_ID}" --all --query "[0].scope" -o tsv)"

if [[ "${ROLE_COUNT}" == "1" && "${FIRST_ROLE}" == "Storage Blob Data Contributor" && "${FIRST_SCOPE,,}" == "${STORAGE_ID,,}" ]]; then
  pass "VM identity has exactly 1 least-privilege role (Storage Blob Data Contributor on ${STORAGE_ACCOUNT})"
else
  fail "Unexpected VM RBAC assignments (count=${ROLE_COUNT}, role='${FIRST_ROLE}', scope='${FIRST_SCOPE}')"
fi

echo ""
echo "[6/6] Checking NSG inbound rules (${NSG_NAME})..."
az network nsg rule list -g "${RG}" --nsg-name "${NSG_NAME}" \
  --query "[?direction=='Inbound'].{Priority:priority,Name:name,Access:access,Port:destinationPortRange,Source:sourceAddressPrefix}" \
  -o table
OPEN_PORTS="$(az network nsg rule list -g "${RG}" --nsg-name "${NSG_NAME}" \
  --query "[?direction=='Inbound' && access=='Allow'].destinationPortRange" -o tsv | sort | tr '\n' ' ' | sed 's/ $//')"
echo "      Allowed inbound ports: ${OPEN_PORTS}"
if [[ "${OPEN_PORTS}" == "22 443 80" ]]; then
  pass "NSG allows only TCP 22, 80, and 443 inbound (5432 and 8001-8004 denied by default)"
else
  fail "Unexpected allowed inbound ports: '${OPEN_PORTS}' (expected '22 443 80')"
fi

echo ""
echo "========================================================================"
if [[ "${FAILED}" -eq 0 ]]; then
  echo " [SUCCESS] All Azure ExamVault security & readiness checks passed."
  echo "========================================================================"
  exit 0
else
  echo " [FAILED] One or more Azure audit checks failed (see above)." >&2
  echo "========================================================================"
  exit 1
fi
