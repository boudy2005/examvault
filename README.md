# ExamVault — Cloud-Deployed Verified Past Exam Archive

**CSE363 Cloud Computing — Alamein International University (AIU)**

ExamVault is a containerized, security-segmented 5-service web application deployed on **AWS Infrastructure-as-a-Service (IaaS)** (`Amazon VPC`, `Amazon EC2`, `Amazon EBS`, `Amazon S3`, and `AWS IAM`). It provides university students and faculty/TA reviewers with a moderated academic archive where students submit past exam PDFs, reviewers inspect and approve submissions (or append corrected solution revisions under immutable object keys), and students search and download verified exam PDFs with full version history.

### Milestone Documentation
- **Milestone B (Technical Checkpoint — Docker, Compose, VPC/EC2 & EBS Foundation):** [`docs/Milestone_B.md`](docs/Milestone_B.md)
- **Milestone C (Final Technical Report & T1–T8 Evidence):** [`docs/ExamVault_Technical_Report.md`](docs/ExamVault_Technical_Report.md) ([PDF](docs/ExamVault_Technical_Report.pdf)) · [`docs/test_evidence_log.md`](docs/test_evidence_log.md)

### Bonus Work (AI Agent / MCP + Azure Second Cloud)
- **Bonus 1 — AI Agent / MCP Server & Caddy HTTPS (10-Mark Bonus):** [`docs/Bonus_MCP_Agent.md`](docs/Bonus_MCP_Agent.md)
  - Remote Streamable HTTP endpoint: **`https://<YOUR_DOMAIN>/mcp`** (port `443` via Caddy TLS; `http://localhost:8080/mcp` locally)
  - Tools: `search_exams` *(read)*, `check_solution_status` *(read, per-user scoped)*, `request_solution_review` *(write, denied for `readonly` role)*
  - In-app **Ask ExamVault AI** agent dynamically discovers tools from `/mcp` at runtime and displays a visible step-by-step tool-call trace
  - **Claude Custom Connector:** Settings -> Connectors -> Add custom connector -> URL `https://<YOUR_DOMAIN>/mcp`, header `Authorization: Bearer <claude-user-token>`
  - **OpenAI Codex (`~/.codex/config.toml`):**
    ```toml
    # Export token in shell first (never commit): export EXAMVAULT_MCP_TOKEN="your-token-here"
    [mcp_servers.examvault]
    url = "https://<YOUR_DOMAIN>/mcp"
    bearer_token_env_var = "EXAMVAULT_MCP_TOKEN"
    ```
  - Full tool schemas, per-user/role token setup, Gemini CLI alternative, and troubleshooting: [`docs/Bonus_MCP_Agent.md`](docs/Bonus_MCP_Agent.md)
- **Bonus 2 — Azure Second-Cloud Deployment (Terraform IaC):** [`docs/Bonus_Azure_MultiCloud.md`](docs/Bonus_Azure_MultiCloud.md) · [`docs/azure_test_evidence.md`](docs/azure_test_evidence.md)
- **AWS vs. Azure Engineering Comparison:** [`docs/azure_vs_aws.md`](docs/azure_vs_aws.md)

**Compose Launch Matrix (Local / AWS+HTTPS / Azure+HTTPS):**
```bash
# Local development (HTTP on :8080, MCP on http://localhost:8080/mcp)
docker compose up --build -d

# AWS EC2 with EBS persistence + Caddy automatic HTTPS (*.sslip.io)
./scripts/set_public_domain.sh
docker compose -f compose.yaml -f compose.aws.yaml -f compose.https.yaml up --build -d

# Azure VM with Managed Disk persistence + Caddy automatic HTTPS (*.cloudapp.azure.com)
./scripts/set_public_domain.sh --domain <vm_fqdn>
docker compose -f compose.yaml -f compose.azure.yaml -f compose.https.yaml up --build -d
```

---

## Architecture Overview

![ExamVault AWS Cloud & Microservices Architecture](docs/examvault_architecture.png)

*(Mermaid source: [`docs/architecture_diagram.mmd`](docs/architecture_diagram.mmd))*

### Microservices & Two-Tier Docker Network Segmentation

Only `frontend` publishes a host port (`80` on AWS EC2; `8080` default locally). Backend APIs, object storage, and PostgreSQL run on isolated internal bridge networks with explicit memory limits sized for a 1 GiB `t3.micro` host:

| Service | Base Image (Pinned) | Internal Port | Host Port | Networks | Memory Cap | EC2 Steady / Active RAM | Persistent Storage |
| :--- | :--- | :---: | :---: | :--- | :---: | :---: | :--- |
| **`frontend`** | `nginx:1.27-alpine` | `80` | `80` (AWS) / `8080` (Local) | `frontend-net` | `64m` | `5.0 MiB` / `3.5 MiB` | Stateless static SPA + reverse proxy (`403` on `/internal/*`) |
| **`submission-review-service`** | `python:3.12-slim` (multi-stage, `appuser`) | `8001` | *None* | `frontend-net`, `backend-net` | `160m` | `24.3 MiB` / `56.85 MiB` | PostgreSQL `review_db` (`review_user`) |
| **`catalog-service`** | `python:3.12-slim` (multi-stage, `appuser`) | `8002` | *None* | `frontend-net`, `backend-net` | `160m` | `26.5 MiB` / `59.13 MiB` | PostgreSQL `catalog_db` (`catalog_user`) |
| **`document-service`** | `python:3.12-slim` (multi-stage, `appuser`) | `8003` | *None* | `backend-net` *only* | `160m` | `18.1 MiB` / `38.6 MiB` | Versioned PDF store (`v1.pdf`, `v2.pdf`, `metadata.json`) on EBS |
| **`postgres`** | `postgres:16-alpine` | `5432` | *None* | `backend-net` *only* | `256m` | `18.5 MiB` / `24.27 MiB` | `review_db` & `catalog_db` (`db/init.sql` role/schema isolation) on EBS |

---

## Repository Structure

```text
examvault/
├── catalog-service/             # Verified exam catalog API (FastAPI, port 8002)
│   ├── Dockerfile               # Multi-stage python:3.12-slim, non-root appuser
│   ├── .dockerignore
│   ├── config.py
│   ├── db.py
│   ├── main.py
│   └── requirements.txt
├── submission-review-service/   # Student upload & passcode-gated review API (FastAPI, port 8001)
│   ├── Dockerfile
│   ├── .dockerignore
│   ├── config.py
│   ├── db.py
│   ├── main.py
│   └── requirements.txt
├── document-service/            # Internal immutable-versioned PDF object service (FastAPI, port 8003)
│   ├── Dockerfile
│   ├── .dockerignore
│   ├── config.py
│   ├── main.py
│   ├── storage.py
│   └── requirements.txt
├── mcp-service/                 # Authenticated Streamable HTTP MCP server (port 8004, frontend-net only)
│   ├── Dockerfile               # Multi-stage python:3.12-slim, non-root appuser
│   ├── .dockerignore
│   ├── auth.py                  # Constant-time per-client Bearer auth + sliding-window rate limiter
│   ├── backend.py               # Async internal API bridge to catalog & submission services
│   ├── config.py                # Fail-closed token and environment validation
│   ├── server.py                # FastMCP 3 tools + /healthz + optional Gemini /agent/chat
│   └── requirements.txt
├── caddy/
│   └── Caddyfile                # Automatic Let's Encrypt HTTPS reverse proxy -> frontend:80
├── frontend/                    # Static SPA + Nginx reverse proxy (port 80)
│   ├── Dockerfile               # nginx:1.27-alpine
│   ├── .dockerignore
│   ├── nginx.conf               # Blocks /internal/* (403); proxies /api/*, /mcp & /agent/*
│   ├── index.html
│   ├── styles.css
│   └── app.js
├── db/
│   └── init.sql                 # Idempotent PostgreSQL 16 role, DB & public-schema isolation script
├── infra/
│   └── azure/                   # Terraform IaC for Azure second cloud (VNet, NSG, B1s VM, Disk, Blob, RBAC)
├── scripts/
│   ├── aws_ops_check.sh         # 42-line 4-service AWS CLI check (STS/IAM, EC2, EBS, S3)
│   ├── set_public_domain.sh     # Auto-detects AWS/Azure IP or sets FQDN in .env for Caddy TLS
│   ├── mcp_smoke_test.py        # End-to-end M1-M6 + rate-limit MCP verification script
│   ├── backup_to_azure_blob.sh  # Managed Identity backup (separate DBs + PDFs + JSON + User-Delegation SAS)
│   ├── azure_ops_check.sh       # Multi-resource Azure CLI operational & security audit
│   └── azure_identity_deny_test.sh # Proves Azure Managed Identity least-privilege boundaries
├── docs/
│   ├── Milestone_B.md           # Milestone B technical checkpoint index & existing evidence links
│   ├── ExamVault_Technical_Report.md
│   ├── test_evidence_log.md     # Structured T1–T8 verification table
│   ├── Bonus_MCP_Agent.md       # Bonus 1 architecture, tools, token security & Gemini CLI guide
│   ├── Bonus_Azure_MultiCloud.md # Bonus 2 Azure Terraform walkthrough, Z1-Z8 & cost analysis
│   ├── azure_vs_aws.md          # Side-by-side AWS vs Azure comparison & engineering trade-offs
│   ├── azure_test_evidence.md   # Z1-Z8 + M7 live Azure verification log
│   ├── bonus_architecture.mmd   # Combined MCP + Multi-Cloud Mermaid architecture diagram
│   ├── architecture_diagram.mmd # Mermaid source
│   ├── examvault_architecture.png
│   └── samples/
│       └── CSE363_Sample_Midterm_2026.pdf
├── evidence/
│   ├── logs/                    # Raw command transcripts (01 through 10, secrets redacted)
│   └── screenshots/             # AWS Console (aws_01–aws_05), live Chrome (aws_08), & native PowerShell screenshots (aws_06–aws_15)
├── compose.yaml                 # Portable base Docker Compose stack (6 services, port 8080 default)
├── compose.aws.yaml             # AWS EC2 + EBS bind-mount override (/mnt/examvault-pgdata/*)
├── compose.azure.yaml           # Azure VM + Managed Data Disk bind-mount override (/mnt/examvault-pgdata/*)
├── compose.https.yaml           # Caddy automatic Let's Encrypt HTTPS override (ports 80 & 443)
├── .env.example                 # Safe configuration template (copy to gitignored .env)
└── .gitignore                   # Blocks .env, *.pem, *.key, temporary credentials, Terraform state, and runtime data
```

---

## Prerequisites

- **Local Development:** Docker Engine 24+ and Docker Compose v2 (`docker compose version`).
- **AWS Cloud Deployment:**
  - Ubuntu 26.04.1 LTS EC2 instance (`ami-0bea84de378110048`, `t3.micro` with 2 GiB swap recommended) using native Ubuntu `docker.io` (`29.1.3`) + `docker-compose-v2` (`2.40.3`) packages (not upstream `docker-ce`/`docker-compose-plugin`), deployed in VPC public subnet `10.0.1.0/24` (`subnet-04f3c7ccfe4b3cfd2`) alongside reserved private subnet `10.0.2.0/24` (`subnet-0d89d190af72dbdd7`), with Security Group inbound `TCP 80` (`0.0.0.0/0`) and `TCP 22` (restricted to operator `/32` IP).
  - Attached dedicated Amazon EBS `gp3` volume formatted `ext4` and mounted at `/mnt/examvault-pgdata`.
  - Attached IAM Instance Profile (`LabInstanceProfile` / `LabRole` in AWS Academy Learner Lab, or custom least-privilege EC2 role) — **never store static AWS access keys on EC2**.
  - AWS CLI v2 installed on EC2 for S3 backups, EBS snapshots, and operational checks.

---

## Quick Start — Local Docker Compose

1. **Create a local `.env` from `.env.example`** (never commit `.env`):
   ```bash
   cp .env.example .env
   ```
   Replace all `CHANGE_ME_*` placeholders in `.env` with strong local passwords/tokens (set `REVIEWER_PASSCODE` to protect the Reviewer Queue, or leave empty to disable the passcode prompt locally).

2. **Build and start all 5 containers:**
   ```bash
   docker compose up --build -d
   docker compose ps
   ```

3. **Open the web application:**
   - Student Archive & Reviewer Queue: `http://localhost:8080`
   - Health probes:
     ```bash
     curl http://localhost:8080/api/submissions/health
     curl http://localhost:8080/api/catalog/health
     ```

4. **Stop containers while keeping local volumes:**
   ```bash
   docker compose down
   ```

---

## AWS EC2 + EBS + S3 Deployment Guide

### 1. Mount Persistent Amazon EBS Volume (`/mnt/examvault-pgdata`)
On a fresh EBS volume (e.g., `/dev/nvme1n1` — **only run `mkfs.ext4` once on an unformatted volume!**):
```bash
sudo blkid /dev/nvme1n1 || sudo mkfs.ext4 /dev/nvme1n1
sudo mkdir -p /mnt/examvault-pgdata
# Add UUID entry with 'defaults,nofail' to /etc/fstab so reboots never hang:
echo "UUID=$(sudo blkid -s UUID -o value /dev/nvme1n1) /mnt/examvault-pgdata ext4 defaults,nofail 0 2" | sudo tee -a /etc/fstab
sudo mount -a
sudo mkdir -p /mnt/examvault-pgdata/pgdata /mnt/examvault-pgdata/objects
sudo chown -R 1000:1000 /mnt/examvault-pgdata/objects

# Ensure Docker always waits for the EBS volume mount on EC2 reboots:
sudo mkdir -p /etc/systemd/system/docker.service.d
printf "[Unit]\nRequiresMountsFor=/mnt/examvault-pgdata\n" | sudo tee /etc/systemd/system/docker.service.d/wait-ebs.conf
sudo systemctl daemon-reload
```

### 2. Configure `.env` and Launch with `compose.aws.yaml`
```bash
git clone https://github.com/boudy2005/examvault.git ~/examvault
cd ~/examvault
cp .env.example .env
chmod 600 .env
# Edit .env: set APP_PORT=80 and strong values for POSTGRES_PASSWORD,
# REVIEW_DB_PASSWORD, CATALOG_DB_PASSWORD, INTERNAL_API_TOKEN, and REVIEWER_PASSCODE.

docker compose -f compose.yaml -f compose.aws.yaml up --build -d
docker compose ps
```
> *Historical Note:* Screenshot `aws_06` grepped `/mnt/examvault-pgdata` inside EC2's earlier `compose.yaml` copy before those two EBS bind mounts were separated cleanly into `compose.aws.yaml` in Git.

### 3. Provision Private Versioned S3 Archive & Run Backups
```bash
BUCKET="examvault-archive-$(aws sts get-caller-identity --query Account --output text)"
aws s3api create-bucket --bucket "$BUCKET" --region us-east-1
aws s3api put-public-access-block --bucket "$BUCKET" \
  --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-versioning --bucket "$BUCKET" --versioning-configuration Status=Enabled

chmod +x scripts/aws_ops_check.sh
BUCKET="$BUCKET" ./scripts/aws_ops_check.sh
```

---

## Verification & Operational Testing (T1–T8)

Full results, timestamps, commands, and evidence pointers are recorded in [`docs/test_evidence_log.md`](docs/test_evidence_log.md):

- **T1 (End-to-End Browser Workflow):** Upload `docs/samples/CSE363_Sample_Midterm_2026.pdf` -> unlock Reviewer Queue -> Approve & Publish -> confirm `1 verified exam` and PDF download (`evidence/screenshots/aws_08_t1_live_app_published.png`).
- **T2 (Container Cooperation & RAM Budget):** All 5 services `(healthy)`, `182.35 MiB` active / `92.3 MiB` steady-state RAM (`evidence/logs/02_t2_containers_healthy.txt`).
- **T3 (EBS Persistence):** Full `docker compose down && docker compose up -d` retains PostgreSQL rows and PDF files (`evidence/logs/04_t3_ebs_persistence.txt`).
- **T4 (S3 Versioning & Presigned Access — Lab 4 Console Workflow):** In AWS S3 Console, confirmed Block Public Access = `On` (all 4 protections), Bucket Versioning = `Enabled`, **Show versions** displaying `v1`/`v2` Version IDs, direct Object URL returning XML `AccessDenied`, and **Actions → Share with a presigned URL** (15 min) loading catalog JSON cleanly (`evidence/logs/08_t4_s3_versioning_presigned.txt`, `aws_13a`–`aws_13e`).
- **T5 (EBS Snapshot & Read-Only Restore — Lab 3 Console + Terminal Workflow):** In EC2 Console, restored `snap-01d39f072f7f4410b` to temporary volume `vol-09df5464b0d35a083` (`Restored Volume`), attached as `/dev/sdg` (`/dev/nvme2n1`), verified `pgdata/PG_VERSION` and `objects/exams` via SSH (`-o ro,noload`), unmounted, and immediately detached/deleted `vol-09df5464b0d35a083` leaving only the 2 live `in-use` volumes (`evidence/logs/09_t5_ebs_snapshot_restore.txt`, `aws_14a`–`aws_14d`).
- **T6 (Network & IAM Boundaries):** External `Test-NetConnection` passes port `80` (`True`) and fails ports `5432` and `8002` (`False`); EC2 `LabRole` passes `ec2:DescribeInstances` and denies `iam:CreateUser` (`AccessDenied`) (`evidence/logs/06_t6_network_security.txt`, `evidence/logs/07_t6_iam_tests.txt`).
- **T7 (AWS CLI Automation):** `./scripts/aws_ops_check.sh` verifies STS, EC2, EBS, and S3 with exit code `0` (`evidence/logs/10_t7_cli_script.txt`).
- **T8 (Failure Diagnosis & Recovery):** Stopping `catalog-service` surfaces `502 Bad Gateway` + Nginx upstream DNS log; restarting recovers `(healthy)` and `200 OK` (`evidence/logs/05_t8_failure_recovery.txt`).

---

## Troubleshooting Guide

- **`"This site can't be reached"` After Stopping/Starting EC2 in AWS Academy Learner Lab:**
  1. **Dynamic IPv4 & HTTPS Link Trap:** Without an Elastic IP, stopping and starting EC2 assigns a new Public IPv4 (e.g., `44.203.235.247` -> `44.193.199.209` -> `34.239.251.251` -> `44.198.190.109`). In the AWS EC2 Console, clicking the **"open address"** link defaults to `https://` (closed TCP port `443`); always open **`http://<ACTIVE_EC2_IP>`** explicitly over HTTP port `80`.
  2. **EBS Mount vs. Docker Boot Order:** Ensure `/etc/systemd/system/docker.service.d/wait-ebs.conf` sets `RequiresMountsFor=/mnt/examvault-pgdata` so `docker.service` never starts containers before `/dev/nvme1n1` is mounted.
- **`502 Bad Gateway` or `504 Gateway Time-out` on `/api/catalog/*` or `/api/submissions/*`:**
  Check `docker compose ps -a` and `docker compose logs --tail 20 frontend`. Nginx resolves Docker DNS via `127.0.0.11 valid=10s`; if an upstream container stopped, restart it (`docker compose up -d`) and wait ~10–15 seconds for its healthcheck to pass.
- **Mounting an EBS Snapshot Restore Volume on the Same EC2 Host Fails (`wrong fs type / duplicate UUID`):**
  A volume restored from a snapshot of `/dev/nvme1n1` carries the identical `ext4` filesystem UUID. Always mount snapshot-test volumes read-only with journal replay disabled: `sudo mount -o ro,noload /dev/<nvmeXn1> /mnt/restore-test`.
- **`aws s3 presign` URL Returns `403 Forbidden` When Tested with `curl -I`:**
  `aws s3 presign` signs an HTTP `GET` (`s3:GetObject`) request under SigV4, whereas `curl -I` sends `HEAD` (`s3:HeadObject`), causing `SignatureDoesNotMatch`. Test presigned URLs with `GET`: `curl -s -D - -o /dev/null "$URL"`.
- **`write error (disk full?)` Extracting Archives in `/tmp` on Ubuntu 26.04 `t3.micro`:**
  Ubuntu mounts `/tmp` as a RAM-backed `tmpfs` (~454 MiB on `t3.micro`). Extract large installers (such as AWS CLI v2) under `/var/tmp`, which resides on the 16 GiB `gp3` root disk.

---

## Tested AWS Cleanup & Cost-Safety Teardown Checklist

When decommissioning the project after grading (do **not** run before final demo/grading is complete):

1. **Delete temporary or restored EBS volumes first:**
   Verify with `aws ec2 describe-volumes --region us-east-1` that no `available` (unattached) EBS volumes exist.
2. **Empty all object versions & delete markers, then delete the S3 bucket:**
   *(Versioned S3 buckets cannot be deleted until all `Versions` and `DeleteMarkers` are removed.)*
   ```bash
   aws s3api list-object-versions --bucket examvault-archive-645450316037 --output json \
     | python3 -c 'import json,sys,subprocess; d=json.load(sys.stdin); objs=[{"Key":o["Key"],"VersionId":o["VersionId"]} for k in ("Versions","DeleteMarkers") for o in d.get(k,[])]; objs and subprocess.run(["aws","s3api","delete-objects","--bucket","examvault-archive-645450316037","--delete",json.dumps({"Objects":objs})],check=True)'
   aws s3api delete-bucket --bucket examvault-archive-645450316037 --region us-east-1
   ```
3. **Delete EBS Snapshots:**
   ```bash
   aws ec2 delete-snapshot --region us-east-1 --snapshot-id snap-01d39f072f7f4410b
   ```
4. **Terminate EC2 Instance & Delete Persistent Data EBS Volume:**
   - Terminate `i-07b1500b8edda7c5a` (its 16 GiB root volume `DeleteOnTermination=true` removes automatically).
   - Once detached/available, delete `vol-093777f2fb4f5b5a4` (`10 GiB gp3`).
5. **Verify Zero Billable Network Artifacts:**
   - Confirm **0 Elastic IPs** allocated (`aws ec2 describe-addresses`) and **0 NAT Gateways** provisioned (`aws ec2 describe-nat-gateways`), then delete `examvault-ec2-sg`, subnets, route tables, `igw-0bbae0c9dc76ecb65`, and `vpc-07d687d25097d9170`.
