#!/usr/bin/env bash
# ExamVault AWS health check (R7 / T7) - STS, EC2, EBS, and S3.
# Uses the attached EC2 IAM Role (LabRole) with zero hardcoded keys.
# Override defaults via env vars: AWS_REGION, INSTANCE_ID, VOLUME_ID, BUCKET.
set -euo pipefail

REGION="${AWS_REGION:-us-east-1}"
INSTANCE_ID="${INSTANCE_ID:-i-07b1500b8edda7c5a}"
VOLUME_ID="${VOLUME_ID:-vol-093777f2fb4f5b5a4}"
BUCKET="${BUCKET:-examvault-archive-645450316037}"

# Confirm AWS CLI is installed before running cloud checks.
command -v aws >/dev/null 2>&1 || { echo "[ERROR] AWS CLI not found." >&2; exit 1; }

# 1. STS / IAM Role: expect Account 645450316037 and assumed-role/LabRole.
echo "=== [1/4] STS / IAM Identity ==="
aws sts get-caller-identity --region "$REGION" --output table

# 2. EC2 Instance: expect State=running, t3.micro, and current AMI/PublicIP.
echo "=== [2/4] EC2 Instance ($INSTANCE_ID) ==="
aws ec2 describe-instances --region "$REGION" --instance-ids "$INSTANCE_ID" \
  --query 'Reservations[0].Instances[0].{Id:InstanceId,AMI:ImageId,Type:InstanceType,State:State.Name,PublicIP:PublicIpAddress}' \
  --output table

# 3. EBS Volume & Snapshots: expect in-use 10 GiB gp3 volume and completed 100% snapshot.
echo "=== [3/4] EBS Volume ($VOLUME_ID) & Snapshots ==="
aws ec2 describe-volumes --region "$REGION" --volume-ids "$VOLUME_ID" \
  --query 'Volumes[0].{Id:VolumeId,SizeGiB:Size,Type:VolumeType,State:State}' \
  --output table
aws ec2 describe-snapshots --region "$REGION" --owner-ids self --filters "Name=volume-id,Values=$VOLUME_ID" \
  --query 'Snapshots[*].{Id:SnapshotId,State:State,Progress:Progress,SizeGiB:VolumeSize}' \
  --output table

# 4. S3 Private Bucket: expect all 4 BPA flags True, Versioning Enabled, and listed VersionIds.
echo "=== [4/4] S3 Bucket ($BUCKET) ==="
aws s3api get-public-access-block --region "$REGION" --bucket "$BUCKET" --output table
aws s3api get-bucket-versioning --region "$REGION" --bucket "$BUCKET" --output table
aws s3api list-object-versions --region "$REGION" --bucket "$BUCKET" --prefix "backups/" \
  --query 'Versions[0:4].{Key:Key,VersionId:VersionId,IsLatest:IsLatest,Size:Size}' \
  --output table

echo "[PASS] All 4 AWS checks (STS, EC2, EBS, S3) succeeded."
