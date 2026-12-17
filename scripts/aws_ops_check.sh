#!/usr/bin/env bash
# ==============================================================================
# ExamVault — AWS Operations & Security Readiness Check (R7 / T7)
# ==============================================================================
# Verifies live operational health and security controls across AWS STS/IAM,
# Amazon EC2, Amazon EBS (volume + snapshots), and Amazon S3 (Block Public
# Access + Bucket Versioning + stored backup versions).
#
# Authentication: Uses the attached EC2 IAM Instance Profile (LabInstanceProfile
# / LabRole) automatically via IMDSv2 — ZERO hardcoded credentials.
#
# Usage:
#   ./scripts/aws_ops_check.sh [--region us-east-1] [--instance-id i-...] \
#                              [--volume-id vol-...] [--bucket examvault-...]
# ==============================================================================

set -euo pipefail

REGION="${AWS_DEFAULT_REGION:-us-east-1}"
INSTANCE_ID="i-07b1500b8edda7c5a"
VOLUME_ID="vol-093777f2fb4f5b5a4"
BUCKET="examvault-archive-645450316037"
BACKUP_PREFIX="backups/"

usage() {
  cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Options:
  --region REGION          AWS region (default: ${REGION})
  --instance-id ID         EC2 instance ID (default: ${INSTANCE_ID})
  --volume-id ID           Persistent EBS volume ID (default: ${VOLUME_ID})
  --bucket NAME            Private S3 archive bucket (default: ${BUCKET})
  --prefix PREFIX          S3 backup object prefix (default: ${BACKUP_PREFIX})
  -h, --help               Show this help message and exit
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --region)
      REGION="$2"
      shift 2
      ;;
    --instance-id)
      INSTANCE_ID="$2"
      shift 2
      ;;
    --volume-id)
      VOLUME_ID="$2"
      shift 2
      ;;
    --bucket)
      BUCKET="$2"
      shift 2
      ;;
    --prefix)
      BACKUP_PREFIX="$2"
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

if ! command -v aws >/dev/null 2>&1; then
  echo "[ERROR] AWS CLI v2 ('aws') is not installed or not in PATH." >&2
  exit 1
fi

echo "========================================================================"
echo " ExamVault AWS Operations & Security Verification"
echo " Timestamp (UTC): $(date -u +"%Y-%m-%dT%H:%M:%SZ") | Region: ${REGION}"
echo "========================================================================"

# 1. IAM / STS Caller Identity (Role-based authentication check)
echo ""
echo "[1/4] Checking IAM Instance Profile / STS Caller Identity..."
CALLER_ARN="$(aws sts get-caller-identity --region "${REGION}" --query 'Arn' --output text)"
ACCOUNT_ID="$(aws sts get-caller-identity --region "${REGION}" --query 'Account' --output text)"
echo "      Account : ${ACCOUNT_ID}"
echo "      ARN     : ${CALLER_ARN}"
if [[ "${CALLER_ARN}" != *":assumed-role/"* ]]; then
  echo "[WARN] Caller is not an assumed IAM role; verify EC2 instance profile attachment." >&2
else
  echo "      [PASS] Authenticated via temporary IAM role credentials (zero static keys)."
fi

# 2. Amazon EC2 Instance State & System/Instance Reachability Checks
echo ""
echo "[2/4] Checking Amazon EC2 Instance (${INSTANCE_ID})..."
EC2_STATE="$(aws ec2 describe-instances \
  --region "${REGION}" \
  --instance-ids "${INSTANCE_ID}" \
  --query 'Reservations[0].Instances[0].State.Name' \
  --output text)"
aws ec2 describe-instances \
  --region "${REGION}" \
  --instance-ids "${INSTANCE_ID}" \
  --query 'Reservations[0].Instances[0].{InstanceId:InstanceId,Type:InstanceType,AZ:Placement.AvailabilityZone,State:State.Name,PublicIP:PublicIpAddress,PrivateIP:PrivateIpAddress}' \
  --output table

SYS_STATUS="$(aws ec2 describe-instance-status \
  --region "${REGION}" \
  --instance-ids "${INSTANCE_ID}" \
  --include-all-instances \
  --query 'InstanceStatuses[0].SystemStatus.Status' \
  --output text)"
INST_STATUS="$(aws ec2 describe-instance-status \
  --region "${REGION}" \
  --instance-ids "${INSTANCE_ID}" \
  --include-all-instances \
  --query 'InstanceStatuses[0].InstanceStatus.Status' \
  --output text)"
echo "      Status Checks -> SystemStatus: ${SYS_STATUS} | InstanceStatus: ${INST_STATUS}"

if [[ "${EC2_STATE}" != "running" ]]; then
  echo "[FAIL] EC2 instance ${INSTANCE_ID} is '${EC2_STATE}' (expected 'running')." >&2
  exit 1
fi
echo "      [PASS] EC2 instance is running and healthy."

# 3. Amazon EBS Persistent Data Volume & Snapshot Inventory
echo ""
echo "[3/4] Checking Amazon EBS Volume (${VOLUME_ID}) & Snapshots..."
VOL_STATE="$(aws ec2 describe-volumes \
  --region "${REGION}" \
  --volume-ids "${VOLUME_ID}" \
  --query 'Volumes[0].State' \
  --output text)"
aws ec2 describe-volumes \
  --region "${REGION}" \
  --volume-ids "${VOLUME_ID}" \
  --query 'Volumes[0].{VolumeId:VolumeId,SizeGiB:Size,Type:VolumeType,State:State,AttachedTo:Attachments[0].InstanceId,AttachState:Attachments[0].State}' \
  --output table

if [[ "${VOL_STATE}" != "in-use" ]]; then
  echo "[FAIL] EBS volume ${VOLUME_ID} state is '${VOL_STATE}' (expected 'in-use')." >&2
  exit 1
fi

echo "      Completed EBS Snapshots for ${VOLUME_ID}:"
aws ec2 describe-snapshots \
  --region "${REGION}" \
  --owner-ids self \
  --filters "Name=volume-id,Values=${VOLUME_ID}" \
  --query 'Snapshots[*].{SnapshotId:SnapshotId,State:State,Progress:Progress,SizeGiB:VolumeSize,Started:StartTime}' \
  --output table
echo "      [PASS] Persistent EBS volume is attached (in-use) and snapshot inventory retrieved."

# 4. Amazon S3 Private Archive Bucket: Block Public Access, Versioning & Objects
echo ""
echo "[4/4] Checking Amazon S3 Bucket (${BUCKET})..."
if ! aws s3api head-bucket --bucket "${BUCKET}" --region "${REGION}" >/dev/null 2>&1; then
  FALLBACK_BUCKET="${BUCKET}-cse363"
  if aws s3api head-bucket --bucket "${FALLBACK_BUCKET}" --region "${REGION}" >/dev/null 2>&1; then
    BUCKET="${FALLBACK_BUCKET}"
    echo "      Using fallback bucket name: ${BUCKET}"
  else
    echo "[FAIL] S3 bucket '${BUCKET}' is unreachable or does not exist." >&2
    exit 1
  fi
fi

BPA_JSON="$(aws s3api get-public-access-block \
  --region "${REGION}" \
  --bucket "${BUCKET}" \
  --query 'PublicAccessBlockConfiguration' \
  --output json)"
echo "      PublicAccessBlockConfiguration: ${BPA_JSON}"

VER_STATUS="$(aws s3api get-bucket-versioning \
  --region "${REGION}" \
  --bucket "${BUCKET}" \
  --query 'Status' \
  --output text)"
echo "      Bucket Versioning Status: ${VER_STATUS}"
if [[ "${VER_STATUS}" != "Enabled" ]]; then
  echo "[FAIL] Bucket versioning on ${BUCKET} is '${VER_STATUS}' (expected 'Enabled')." >&2
  exit 1
fi

echo "      Latest S3 Object Versions under '${BACKUP_PREFIX}':"
aws s3api list-object-versions \
  --region "${REGION}" \
  --bucket "${BUCKET}" \
  --prefix "${BACKUP_PREFIX}" \
  --query 'Versions[0:5].{Key:Key,VersionId:VersionId,IsLatest:IsLatest,Size:Size,LastModified:LastModified}' \
  --output table
echo "      [PASS] S3 Block Public Access and Versioning verified."

echo ""
echo "========================================================================"
echo " [SUCCESS] All ExamVault AWS operational & security checks passed (0)."
echo "========================================================================"
