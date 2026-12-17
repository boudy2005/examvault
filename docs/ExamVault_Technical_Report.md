# ExamVault — Containerized Cloud Application on AWS

**University:** Alamein International University — Faculty of Computer Science & Engineering  
**Course:** CSE363 — Cloud Computing (Fall 2026)  
**Repository:** https://github.com/boudy2005/examvault  
**Submission Date:** December 2026  

## Team Members

| # | Full Name | AIU Student ID | Lead Role |
| :-: | :--- | :--- | :--- |
| 1 | [Abdelrahman Mahmoud Hassan] | [23102366] | Solution Architect / Researcher |
| 2 | [Ahmed Elgohary] | [23101549] | AWS Compute & Networking |
| 3 | [Emad Zaki] | [23101580] | Identity & Storage |
| 4 | [Abdelrahman Mahmoud Gamal] | [23101578] | Docker & Deployment |
| 5 | [Abdelrahman Emadeldin] | [23101893] | Automation & Cost |
| 6 | [Khaled Mohamed Hamdy] | [23101890] | Testing & Documentation |

---
---

## Section 1: Introduction

### 1.1 Problem Statement
University students preparing for midterms and finals frequently rely on past exam papers shared informally across fragmented messaging groups and personal cloud drives. That ad-hoc distribution creates three recurring operational problems:
1. **Unverified or mislabeled materials:** Uploaded files often contain incorrect course codes, wrong semesters, corrupted scans, or erroneous unofficial solutions.
2. **Silent overwrites and lost revision history:** When teaching assistants or students correct an answer key, replacing a shared link breaks bookmarks or discards prior versions without an audit trail.
3. **Lack of defense-in-depth security and durability:** Student-run hosting setups typically run monolithic applications with exposed database ports, root-privileged containers, and ephemeral container filesystems that lose all uploads upon container recreation.

### 1.2 Target Users
ExamVault serves two primary user groups at Alamein International University (AIU):
- **AIU Students (Public Consumers & Contributors):** Browse and filter verified past exams by course code, semester, exam type, or keyword; inspect full PDF revision histories; download verified exam PDFs; and submit new candidate exam PDFs into a moderation queue.
- **Course Reviewers (Faculty & Teaching Assistants):** Unlock a passcode-protected Reviewer Queue, preview pending PDF uploads inline, standardize course metadata (`course_code`, `exam_type`, `display_title`, `reviewer_note`), approve/publish verified exams to the public catalog (or reject invalid uploads), and append corrected PDF solution revisions (`v2`, `v3`, ...) while keeping each exam's permanent `object_key` immutable.

### 1.3 Scope & Core Workflows
ExamVault intentionally targets a disciplined, cost-aware **AWS Infrastructure-as-a-Service (IaaS)** architecture running five cooperating Docker containers on a single `t3.micro` Amazon EC2 instance backed by dedicated Amazon EBS block storage, private versioned Amazon S3 archival storage, custom VPC network segmentation, and role-based AWS IAM authentication. Out of scope for this milestone are multi-region active-active replication, managed Kubernetes (EKS), and paid NAT Gateways.

The platform implements **two core end-to-end workflows**:
1. **Workflow A — Exam Submission, Moderation & Immutable Revisioning:** A student uploads a PDF (`<= 20 MB`, validated for `.pdf` extension and `%PDF-` magic bytes) via `POST /api/submissions`. `submission-review-service` stores version `v1` in `document-service` (`exams/<uuid>.pdf`) and records a `Pending` row in `review_db`. A reviewer unlocks the Reviewer Queue (`X-Reviewer-Passcode`), edits metadata if needed, and clicks **Approve & Publish** (`PATCH /api/submissions/{id}`), which transactionally synchronizes the published record into `catalog-service` over an internal-only authenticated route (`PUT /internal/exams/{id}` with `X-Internal-Token`). Subsequent solution corrections (`POST /api/submissions/{id}/revisions`) append `v2.pdf`, `v3.pdf`, etc. under the exact same `object_key`.
2. **Workflow B — Verified Catalog Discovery & Versioned PDF Streaming:** Students query `GET /api/catalog/exams` with case-insensitive filters (`course_code`, `semester`, `exam_type`, `q`), inspect version history via `GET /api/catalog/exams/{id}/versions`, and stream any specific version or the latest verified PDF via `GET /api/catalog/exams/{id}/download` with sanitized `Content-Disposition` filenames.

---

## Section 2: Architecture

### 2.1 Cloud & Container Architecture Diagram

![ExamVault Cloud & Segmented Microservices Architecture](examvault_architecture.png)

*(Mermaid source file: [`docs/architecture_diagram.mmd`](architecture_diagram.mmd))*

### 2.2 End-to-End Request, Data & Backup Flows
1. **Ingress & Reverse Proxy Flow:** External browsers connect over HTTP `TCP 80` through Internet Gateway `igw-0bbae0c9dc76ecb65` to `examvault-ec2` (`44.203.235.247`), permitted by Security Group `examvault-ec2-sg` (`sg-03874531fd5e462fe`). Inside EC2, **only** `frontend` (`nginx:1.27-alpine`) binds host port `80`. Nginx serves static SPA assets (`index.html`, `styles.css`, `app.js`), explicitly blocks `/internal/*` with `HTTP 403 Forbidden`, and proxies `/api/submissions*` to `submission-review-service:8001` and `/api/catalog*` to `catalog-service:8002` across `frontend-net`.
2. **Internal Service & Database Isolation Flow:** `submission-review-service` and `catalog-service` are dual-homed on `frontend-net` and `backend-net`. On `backend-net`, each service connects to `postgres:5432` using its own least-privilege PostgreSQL role and isolated database (`review_user -> review_db` and `catalog_user -> catalog_db`, enforced by `db/init.sql` with `REVOKE ALL` across databases and `public` schemas). Both API services communicate with `document-service:8003` on `backend-net` for atomic PDF storage and chunked streaming.
3. **Storage & Disaster-Recovery Flow:** Active PostgreSQL data files and versioned PDF directories reside on dedicated 10 GiB `gp3` EBS volume `vol-093777f2fb4f5b5a4` (`/dev/nvme1n1`), mounted persistently at `/mnt/examvault-pgdata`. Point-in-time block backups are captured via EBS Snapshot `snap-01d39f072f7f4410b`, while logical PostgreSQL dumps and catalog JSON exports are pushed by `scripts/backup_to_s3.sh` over HTTPS using `LabInstanceProfile` temporary STS credentials into private versioned S3 bucket `examvault-archive-645450316037`.

### 2.3 AWS IaaS Service Justification
- **Amazon VPC (`vpc-07d687d25097d9170`, `10.0.0.0/16`):** Provides an isolated virtual network with explicit public (`10.0.1.0/24`) and private (`10.0.2.0/24`) subnet boundaries and custom route tables.
- **Amazon EC2 (`i-07b1500b8edda7c5a`, `t3.micro`):** Provides full Linux kernel and Docker Engine control to run five memory-capped containers within a minimal student/Free-Tier compute footprint.
- **Amazon EBS (`vol-093777f2fb4f5b5a4`, 10 GiB `gp3`):** Provides low-latency POSIX block storage (`ext4`, `fsync` atomic rename semantics) decoupled from the root OS disk and container lifecycles, plus point-in-time EBS Snapshots.
- **Amazon S3 (`examvault-archive-645450316037`):** Provides 11-nines durable, off-instance object storage with native Object Versioning, `AES256` server-side encryption, Block Public Access enforcement, and time-bounded SigV4 presigned download URLs.
- **AWS IAM (`LabInstanceProfile` / `LabRole`):** Eliminates long-lived static AWS keys on EC2 by delivering short-lived STS credentials via the EC2 Instance Metadata Service (IMDSv2).

### 2.4 AWS Shared Responsibility Model for ExamVault
- **AWS Responsibility ("Security *of* the Cloud"):** Physical data-center security in `us-east-1a`, Nitro hypervisor isolation, underlying EBS `gp3` volume replication within the Availability Zone, S3 multi-AZ object durability, and IAM/STS control-plane availability.
- **ExamVault Team Responsibility ("Security *in* the Cloud"):**
  - *Network & Firewall Rules:* Restricting `examvault-ec2-sg` inbound to `TCP 80` (`0.0.0.0/0`) and `TCP 22` (admin `/32` IP only), keeping `10.0.2.0/24` route table free of internet routes, and refraining from publishing ports `5432` or `8001`–`8003`.
  - *OS & Container Hardening:* Configuring `/etc/fstab` with `nofail`, running FastAPI containers as non-root `uid=1000(appuser)`, enforcing per-container `mem_limit` caps, blocking `/internal/*` at Nginx, and enforcing constant-time `hmac.compare_digest` checks on `X-Internal-Token` and `X-Reviewer-Passcode`.
  - *Data & Secret Protection:* Enforcing S3 Block Public Access, enabling S3 Versioning, testing EBS snapshot restores, keeping `.env` (`chmod 600`) and `*.pem` out of Git, and redacting STS security tokens from logs.

### 2.5 Two-Layer Network Isolation
ExamVault enforces defense-in-depth across two distinct network layers:
1. **Cloud Perimeter Layer (VPC + Security Group):** `examvault-vpc` separates `examvault-subnet-public1-us-east-1a` (`10.0.1.0/24`, routed to `igw-0bbae0c9dc76ecb65`) from `examvault-subnet-private1-us-east-1a` (`10.0.2.0/24`, `rtb-0c604e7e5b56ac680` with `10.0.0.0/16 -> local` only). At the instance ENI, `examvault-ec2-sg` drops all unsolicited inbound packets except `TCP 80` and admin `TCP 22`, verified externally in Test **T6** (`5432` and `8002` both timed out with `TcpTestSucceeded: False`).
2. **Host Container Layer (Segmented Docker Bridge Networks):** Inside EC2, Docker Compose isolates `frontend-net` (`frontend`, `submission-review-service`, `catalog-service`) from `backend-net` (`submission-review-service`, `catalog-service`, `document-service`, `postgres`). Because `frontend` is **not** attached to `backend-net`, Docker's embedded DNS (`127.0.0.11`) and Linux bridge rules prevent `frontend` from even resolving or routing packets to `postgres` or `document-service` — containing potential web-tier compromise away from the database and raw PDF storage tier.

---

## Section 3: Implementation

### 3.1 Amazon VPC & Security Group Configuration
- **VPC:** `examvault-vpc` (`vpc-07d687d25097d9170`, CIDR `10.0.0.0/16`, DNS hostnames/resolution enabled) — *Evidence:* `evidence/screenshots/aws_01_vpc_resource_map.png`.
- **Subnets & Route Tables:**
  - Public Subnet `subnet-04f3c7ccfe4b3cfd2` (`10.0.1.0/24`, `us-east-1a`) associated with `rtb-0fb0d8e250a156665` (`0.0.0.0/0 -> igw-0bbae0c9dc76ecb65`) — *Evidence:* `evidence/screenshots/aws_02a_public_route_table.png`.
  - Private Subnet `examvault-subnet-private1-us-east-1a` (`10.0.2.0/24`, `us-east-1a`) associated with `rtb-0c604e7e5b56ac680` (`10.0.0.0/16 -> local` only; zero internet or NAT route) — *Evidence:* `evidence/screenshots/aws_02b_private_route_table.png`.
- **Security Group:** `examvault-ec2-sg` (`sg-03874531fd5e462fe`) allowing inbound `TCP 80` (`0.0.0.0/0`) and `TCP 22` (operator `/32` IP); all internal ports (`5432`, `8001`, `8002`, `8003`) closed — *Evidence:* `evidence/screenshots/aws_03_security_group_inbound.png`, `evidence/screenshots/aws_11_t6_network_security.png`.

### 3.2 Amazon EC2 Host & Runtime Setup
- **Instance:** `examvault-ec2` (`i-07b1500b8edda7c5a`), `t3.micro` (2 vCPUs, 1 GiB physical RAM / `908 MiB` kernel-visible RAM), Ubuntu 26.04.1 LTS (`x86_64`), active post-restart Public IP `44.193.199.209` (initial deployment Public IP `44.203.235.247`), Private IP `10.0.1.143`, 16 GiB `gp3` root volume (`vol-01c5468d9d71c3f9d`) — *Evidence:* `evidence/screenshots/aws_04_ec2_instance_details.png`.
- **Memory Safety & Swap:** Configured a persistent `2.0 GiB` `/swapfile` in `/etc/fstab` alongside Docker `29.1.3` and Docker Compose `2.40.3`, ensuring transient build spikes never trigger the Linux OOM killer while runtime containers consume only `92.3 MiB`–`182.1 MiB` of RAM — *Evidence:* `evidence/logs/01_ebs_mount_and_docker_env.txt`, `evidence/screenshots/aws_06_ebs_and_docker_setup.png`.

### 3.3 AWS IAM Access Control & Learner Lab Constraint Matrix
Because AWS Academy Learner Lab restricts `iam:CreateRole`, `iam:CreatePolicy`, and `iam:CreateUser`, ExamVault attaches the pre-provisioned **`LabInstanceProfile` (`LabRole`)** to `i-07b1500b8edda7c5a` and pairs it with strict S3 bucket-level controls and negative IAM boundary testing (CSE363 Section 11 approved alternative).

#### IAM & Access-Control Permission Matrix

| Principal / Identity | Authentication Mechanism | Allowed Actions (Used by ExamVault) | Explicitly Denied / Restricted Actions | Scope & Verification Evidence |
| :--- | :--- | :--- | :--- | :--- |
| **Project Engineering Team** (`AWS Academy Learner Lab Federated User`) | Temporary federated AWS Console / SSO session + `labsuser.pem` SSH key (mode `600`/ACL restricted, gitignored) | Provision & inspect VPC, Subnets, SG, EC2 (`i-07b1500b8edda7c5a`), EBS (`vol-093777f2fb4f5b5a4`), S3 (`examvault-archive-645450316037`); SSH administration on TCP `22` from `/32` IP | Creating custom IAM users/roles/policies; launching unapproved instance families or account-level billing modifications | Console captures `aws_01`–`aws_05`; SSH baseline `aws_06_ebs_and_docker_setup.png` |
| **EC2 Instance Identity** (`arn:aws:sts::645450316037:assumed-role/LabRole/i-07b1500b8edda7c5a`) | `LabInstanceProfile` via IMDSv2 (auto-rotated STS credentials; **zero** `~/.aws/credentials` or env keys) | `sts:GetCallerIdentity`; `ec2:DescribeInstances`, `ec2:DescribeInstanceStatus`, `ec2:DescribeVolumes`, `ec2:CreateSnapshot`, `ec2:CreateVolume`, `ec2:AttachVolume`, `ec2:DetachVolume`, `ec2:DeleteVolume`; `s3:CreateBucket`, `s3:PutBucketPublicAccessBlock`, `s3:PutBucketVersioning`, `s3:PutObject`, `s3:GetObject`, `s3:ListBucketVersions` | **`iam:CreateUser`**, `iam:AttachRolePolicy`, and IAM privilege escalation (`AccessDenied` verified via `aws iam create-user --user-name examvault-denied-test`) | `evidence/logs/07_t6_iam_tests.txt`<br/>`evidence/screenshots/aws_12_t6_iam_tests.png`<br/>`evidence/logs/10_t7_cli_script.txt` |
| **Amazon S3 Bucket Policy & Anonymous Public** (`arn:aws:s3:::examvault-archive-645450316037`) | S3 Block Public Access (`BlockPublicAcls`, `IgnorePublicAcls`, `BlockPublicPolicy`, `RestrictPublicBuckets` = `true`) + SigV4 Presigning | Unauthenticated internet users: **None**. Presigned URL holder: temporary `s3:GetObject` on exact object key for `900` seconds (`--expires-in 900`) | All anonymous/direct HTTPS `GET`/`HEAD`/`LIST`/`PUT` requests (`HTTP/1.1 403 Forbidden`); any method mismatch against a `GET`-signed URL (`HEAD` -> `403`) | `evidence/logs/08_t4_s3_versioning_presigned.txt`<br/>`evidence/screenshots/aws_13_t4_s3_versioning_presigned.png` |

> **Production Least-Privilege Note:** Outside Learner Lab, `LabRole` (which carries broad Vocational Lab policies `VocLabPolicy1..3`) would be replaced by a dedicated `ExamVaultEC2BackupRole` scoped strictly to `s3:PutObject`, `s3:GetObject`, `s3:GetObjectVersion`, and `s3:ListBucketVersions` on `arn:aws:s3:::examvault-archive-645450316037/*` plus condition-scoped `ec2:CreateSnapshot` on `vol-093777f2fb4f5b5a4`.

### 3.4 Amazon EBS Persistent Storage & Snapshot Recovery
- **Persistent Mount & Systemd Boot Ordering:** `examvault-pgdata-ebs` (`vol-093777f2fb4f5b5a4`, 10 GiB `gp3`, `us-east-1a`, `/dev/nvme1n1`) is formatted `ext4` (`UUID=a8240718-2fe5-448e-a51e-71ae86b68918`) and mounted at `/mnt/examvault-pgdata` in `/etc/fstab` with `defaults,nofail 0 2` so EC2 boots safely even if the secondary volume is ever detached. To guarantee `docker.service` never starts containers before `/mnt/examvault-pgdata` is mounted across EC2 stop/start cycles, a systemd drop-in (`/etc/systemd/system/docker.service.d/wait-ebs.conf` setting `RequiresMountsFor=/mnt/examvault-pgdata`) enforces strict mount ordering — *Evidence:* `evidence/screenshots/aws_05_ebs_volume_attached.png`, `evidence/logs/01_ebs_mount_and_docker_env.txt`.
- **Compose Bind-Mount Separation:** Base `compose.yaml` uses portable named volumes (`postgres_data`, `document_data`) for local developers, while `compose.aws.yaml` maps `/mnt/examvault-pgdata/pgdata:/var/lib/postgresql/data` and `/mnt/examvault-pgdata/objects:/app/data/objects` on EC2.
- **Snapshot & Verified Read-Only Restore (T5):** Created snapshot `snap-01d39f072f7f4410b` (`100% completed`), restored temporary `gp3` volume `vol-0554319e14d5c42cc` in `us-east-1a`, attached it as `/dev/sdg` (kernel `/dev/nvme2n1`), mounted it with `sudo mount -o ro,noload /dev/nvme2n1 /mnt/restore-test` (preventing `ext4` duplicate-UUID and journal-replay conflicts with live `/dev/nvme1n1`), confirmed both `pgdata/PG_VERSION` and `objects/exams/3f49805b87154bf4aff94b875c5a3267` existed, and immediately unmounted, detached, and deleted `vol-0554319e14d5c42cc` — *Evidence:* `evidence/logs/09_t5_ebs_snapshot_restore.txt`, `evidence/screenshots/aws_14_t5_ebs_snapshot_restore.png`.

### 3.5 Amazon S3 Private Archive, Versioning & Presigned URLs
- **Bucket Hardening:** Created `examvault-archive-645450316037` in `us-east-1`, enabled all four Block Public Access settings, and enabled Bucket Versioning (`Status: Enabled`) with default `AES256` server-side encryption.
- **Versioning & Prior-Version Recovery (T4):** Uploaded Version 1 (`457` bytes, `VersionId: FEY.gnJrwst9cp78CknOJ39Vh9Vxf6ur`) and Version 2 (`548` bytes, `VersionId: QlRn_1eeLDBmF3jHQk2Bn2Lf..Ym1k86`) under the identical key `backups/examvault_catalog_export.txt`. Retrieved the older `VersionId` via `aws s3api get-object --version-id` to `/tmp/restored_v1.txt` and confirmed exact recovery via `diff -u`.
- **Private vs. Presigned Access:** Direct HTTPS requests returned `HTTP/1.1 403 Forbidden`, whereas a 900-second presigned URL (`aws s3 presign`) returned `HTTP/1.1 200 OK` (`Content-Length: 548`) — *Evidence:* `evidence/logs/08_t4_s3_versioning_presigned.txt`, `evidence/screenshots/aws_13_t4_s3_versioning_presigned.png`.

### 3.6 Docker Containerization & Measured Quality Improvements (R6)
Every microservice uses a custom, pinned Dockerfile (`frontend/Dockerfile`, `submission-review-service/Dockerfile`, `catalog-service/Dockerfile`, `document-service/Dockerfile`) with dedicated `.dockerignore` files:
1. **Multi-Stage Slim & Alpine Builds with Layer-Cached Dependencies:** All three Python services install wheels in a `python:3.12-slim` `builder` stage (`pip install --no-cache-dir --prefix=/install -r requirements.txt`) and copy `/install` into `/usr/local` in a clean final `python:3.12-slim` runtime stage *before* copying `*.py` source files. `frontend` uses `nginx:1.27-alpine` (`73.7 MB`) and `postgres` uses `postgres:16-alpine` (`435 MB`).
2. **Non-Root Container Execution & Pre-Chowned Volume Mounts:** All three FastAPI containers create `appuser` (`useradd --create-home --shell /usr/sbin/nologin appuser`), `chown -R appuser:appuser /app` (including `/app/data/objects` in `document-service`), and run as `uid=1000(appuser) gid=1000(appuser)`.
3. **Healthcheck-Ordered Startup & `t3.micro` Memory Caps:** `compose.yaml` gates startup via `condition: service_healthy` (TCP `pg_isready -h 127.0.0.1` so dependents wait for `01-init.sql` to complete, Python `urllib.request.urlopen` on `/health` endpoints, and `wget --spider` on Nginx) and runs Uvicorn with `--workers 1` under explicit `mem_limit` caps (`800 MiB` total).

#### Real EC2 Measured Docker Optimization Comparison (`evidence/logs/03_r6_docker_measurements.txt`)

| Metric (Measured Live on `examvault-ec2` `i-07b1500b8edda7c5a`) | Unoptimized Baseline (`FROM python:3.12`, Single-Stage, Root, Default Pip Cache) | Optimized Production (`FROM python:3.12-slim`, Multi-Stage `--no-cache-dir`, Non-Root `appuser`) | Measured Improvement |
| :--- | :---: | :---: | :---: |
| **`catalog-service` Unpacked Disk Size (`docker images`)** | `1.7 GB` | **`221 MB`** | **87.0% smaller (`~7.69x` reduction)** |
| **`catalog-service` Image Content Size (`docker image inspect`)** | `442,207,070 B` (`442.2 MB`) | **`53,893,147 B` (`53.9 MB`)** | **87.8% smaller (`-388.3 MB` per image)** |
| **Runtime Process Privilege (`docker exec ... id`)** | `uid=0(root)` | **`uid=1000(appuser)`** (`/usr/sbin/nologin`) | Eliminates root container privilege |
| **5-Container Total Steady-State RAM (`docker stats`)** | Unbounded | **`92.27 MiB` used / `800 MiB` cap** | **10.2% of `908 MiB` `t3.micro` RAM** |
| **5-Container Total Active Post-Upload RAM (`docker stats`)** | Unbounded | **`182.13 MiB` used / `800 MiB` cap** | **20.1% of `908 MiB` `t3.micro` RAM** |

Across all three Python microservices (`catalog-service` `221 MB`, `submission-review-service` `221 MB`, `document-service` `202 MB`), multi-stage `python:3.12-slim` builds saved over **4.4 GB** of unpacked disk space on the 16 GiB EC2 root volume.

### 3.7 AWS CLI Automation (`scripts/aws_ops_check.sh` & `scripts/backup_to_s3.sh`)
Two reusable, credential-free Bash scripts (`set -euo pipefail`, CLI flag parsing, automatic temp-file `trap` cleanup) automate multi-service operations on EC2 (`evidence/logs/10_t7_cli_script.txt`, `evidence/screenshots/aws_15_t7_cli_script.png`):
- `scripts/aws_ops_check.sh` executes four cross-service verification checks (`sts:GetCallerIdentity`, `ec2:DescribeInstances` + `DescribeInstanceStatus`, `ec2:DescribeVolumes` + `DescribeSnapshots`, and `s3api:GetPublicAccessBlock` + `GetBucketVersioning` + `ListObjectVersions`) and exits `0` only when every control passes.
- `scripts/backup_to_s3.sh` streams consistent `pg_dump` backups of `review_db` and `catalog_db` (`gzip -9`) plus a live JSON export of `/api/catalog/exams` into versioned S3 (`backups/examvault_postgres_dump.sql.gz` and `backups/examvault_catalog_export.json`) and optionally outputs a redacted 900s presigned URL.
- **AWS CLI vs. AWS Management Console Comparison:**
  - *Concrete Advantage of AWS CLI:* **Deterministic repeatability and multi-service composability.** A single execution of `./scripts/aws_ops_check.sh` or `./scripts/backup_to_s3.sh` audits four AWS services and creates versioned database/catalog backups in under 6 seconds without manual click-drift across separate Console dashboards.
  - *Concrete Limitation of AWS CLI:* **Steeper query/signing semantics and lack of spatial topology visibility.** Constructing accurate JMESPath `--query` filters and diagnosing subtle protocol constraints—such as `aws s3 presign` generating a `GET`-bound SigV4 signature that returns `403 Forbidden` if probed with `curl -I` (`HEAD`)—is far less obvious than inspecting visual topology tools like the VPC Console Resource Map (`aws_01_vpc_resource_map.png`).

---

## Section 4: Independent Research & Engineering Trade-Offs

### Decision Record 1 — Storage Architecture: Amazon EBS vs. Amazon S3 Placement

- **Decision question:** How should ExamVault partition persistent storage across Amazon EBS (`gp3`) and Amazon S3 (`Standard`) for PostgreSQL relational tables (`review_db`, `catalog_db`), active versioned exam PDFs (`v1.pdf`, `v2.pdf`, `metadata.json`), and off-instance disaster-recovery backups?
- **Alternatives:**
  1. *Alternative A (EBS-Only):* Store PostgreSQL data, active PDFs, and local backup `.sql.gz` files solely on the 10 GiB `gp3` EBS volume (`vol-093777f2fb4f5b5a4`).
  2. *Alternative B (S3-Only / S3-Backed Filesystem Mount):* Store PDFs and database files on Amazon S3 (e.g., via `s3fs`/Mountpoint for S3) without a dedicated data EBS volume.
  3. *Alternative C (Hybrid Tiered Placement — Selected):* Place transactional PostgreSQL data and low-latency active PDF working files on dedicated `gp3` EBS (`vol-093777f2fb4f5b5a4`) with EBS Snapshots (`snap-01d39f072f7f4410b`), while pushing logical DB dumps and versioned catalog archives to a private versioned S3 bucket (`examvault-archive-645450316037`) shared via presigned URLs.
- **Criteria:** POSIX transactional compatibility (`fsync` / atomic `os.replace` locks), durability across Availability Zone failures, granular object version recovery, unit storage cost in `us-east-1`, and operational simplicity within `t3.micro` memory limits.
- **Sources:**
  - AWS Documentation, *Amazon EBS General Purpose SSD (`gp3`) Volumes*: `https://docs.aws.amazon.com/ebs/latest/userguide/ebs-volume-types.html`
  - AWS Documentation, *Amazon S3 Versioning & Mountpoint for Amazon S3 POSIX Semantics*: `https://docs.aws.amazon.com/AmazonS3/latest/userguide/Versioning.html`
  - AWS Pricing, *Amazon EBS and Amazon S3 Pricing (`us-east-1`)*: `https://aws.amazon.com/ebs/pricing/` and `https://aws.amazon.com/s3/pricing/`
- **Evidence:**
  - `[Measured]` On `examvault-ec2`, mounting `/dev/nvme1n1` (`vol-093777f2fb4f5b5a4`, 10 GiB `gp3`) at `/mnt/examvault-pgdata` consumed `72 MiB` (`1%` of `9.8 GiB`) and preserved PostgreSQL tables (`PG_VERSION`, `review_db`, `catalog_db`) and PDF objects (`exams/3f49805b87154bf4aff94b875c5a3267.pdf`, `1,505 B`) with zero data loss across `docker compose down && docker compose up -d` (Test T3) and read-only snapshot restore `snap-01d39f072f7f4410b` (Test T5).
  - `[Measured]` Uploading two revisions of `backups/examvault_catalog_export.txt` (`457 B` and `548 B`) plus `examvault_postgres_dump.sql.gz` (`1,463 B`) to `examvault-archive-645450316037` produced distinct immutable S3 `VersionId`s (`FEY.gnJrwst9cp78CknOJ39Vh9Vxf6ur`, `QlRn_1eeLDBmF3jHQk2Bn2Lf..Ym1k86`), blocked direct HTTPS requests (`403 Forbidden`), and served authorized 900s presigned `GET` requests (`200 OK`) without exposing EC2 ports (Tests T4 & T7).
  - `[Estimated]` In `us-east-1`, `gp3` EBS storage costs `USD 0.08 / GiB-month` (`USD 0.80 / month` for 10 GiB, single-AZ replication), whereas S3 Standard costs `USD 0.023 / GiB-month` (~71% cheaper per GiB, replicated across `>= 3` Availability Zones) plus `USD 0.005` per 1,000 `PUT` requests, while lacking byte-range in-place mutation and POSIX directory locking required by PostgreSQL WAL files.
  - `[Opinion]` Keeping `document-service` behind a clean Python `StorageBackend` abstract base class (`document-service/storage.py`) gives the team fast local/EBS POSIX development today while making a future `S3StorageBackend` drop-in straightforward once traffic outgrows a single 10 GiB EBS volume.
- **Choice and justification:** We chose **Alternative C (Hybrid Tiered Placement)**. PostgreSQL requires true POSIX block semantics (`fsync`, page locks, WAL segments) that S3 object storage cannot natively provide; placing `pgdata/` and active `LocalStorageBackend` files on dedicated `gp3` EBS decouples state from container lifecycles and OS root-disk failures. Pairing EBS with EBS Snapshots *and* multi-AZ versioned S3 logical backups eliminates Alternative A's single-AZ blast radius and enables zero-trust external backup retrieval via presigned URLs.
- **Limitations:** Active uploaded PDFs still reside on a single-AZ 10 GiB EBS volume between scheduled `backup_to_s3.sh` runs or EBS snapshots (creating a non-zero RPO equal to the backup interval), and capacity must be expanded (`modify-volume` + `resize2fs`) or migrated to native S3 object streaming if total PDF uploads approach 10 GiB.

---

### Decision Record 2 — Compute & Network Placement: Single Public-Subnet EC2 + Reserved Private Subnet vs. NAT-Backed Multi-Instance or Managed Containers

- **Decision question:** How should ExamVault deploy its compute and network tiers in `examvault-vpc` to balance network security isolation, operational control, AWS Academy Learner Lab compatibility, and strict student budget constraints?
- **Alternatives:**
  1. *Alternative A (Two-Tier EC2 with Private-Subnet Database + Managed NAT Gateway):* Run Nginx/APIs in `10.0.1.0/24` (public) and a second EC2/RDS database host in `10.0.2.0/24` (private), routing private-subnet outbound package updates through an AWS Managed NAT Gateway.
  2. *Alternative B (Managed Serverless Containers — Amazon ECS on AWS Fargate):* Run the 5 containers as Fargate tasks behind an Application Load Balancer (ALB).
  3. *Alternative C (Single `t3.micro` EC2 in Public Subnet + Strict SG + Dual Docker Bridge Networks + Reserved No-NAT Private Subnet — Selected):* Run all 5 containers on `i-07b1500b8edda7c5a` (`t3.micro`) in `10.0.1.0/24` with `examvault-ec2-sg` blocking all ports except `80` and `/32` `22`, enforce internal tier isolation via `frontend-net` and `backend-net`, and provision `10.0.2.0/24` (`rtb-0c604e7e5b56ac680`, local route only) with **no NAT Gateway**.
- **Criteria:** Hourly/monthly infrastructure cost in `us-east-1`, defense-in-depth security against external database/API probing, compatibility with AWS Academy Learner Lab service policies, and operational observability via standard Linux/Docker CLI tools.
- **Sources:**
  - AWS Documentation, *VPC with Public and Private Subnets and NAT Gateway Pricing*: `https://docs.aws.amazon.com/vpc/latest/userguide/vpc-nat-gateway.html` and `https://aws.amazon.com/vpc/pricing/`
  - AWS Pricing, *Amazon EC2 On-Demand & Elastic Load Balancing / Fargate Pricing (`us-east-1`)*: `https://aws.amazon.com/ec2/pricing/on-demand/` and `https://aws.amazon.com/fargate/pricing/`
  - Docker Documentation, *Packet Filtering, Firewalls, and Custom Bridge Networks*: `https://docs.docker.com/engine/network/drivers/bridge/`
- **Evidence:**
  - `[Measured]` External PowerShell probes from outside AWS (`evidence/logs/06_t6_network_security.txt`) confirmed `44.193.199.209:80` succeeded (`TcpTestSucceeded: True`) while PostgreSQL (`44.193.199.209:5432`) and `catalog-service` (`44.193.199.209:8002`) both failed (`TcpTestSucceeded: False`). Inside EC2, `frontend` is excluded from `backend-net` and Nginx returns `403 Forbidden` on `/internal/*`.
  - `[Measured]` All 5 containers run comfortably on a single `t3.micro` (`908 MiB` kernel RAM + `2.0 GiB` `/swapfile`), consuming `92.27 MiB` steady-state RAM and `182.13 MiB` post-upload active RAM (`evidence/logs/02_t2_containers_healthy.txt`, `03_r6_docker_measurements.txt`).
  - `[Estimated]` In `us-east-1`, a single `t3.micro` On-Demand instance costs `USD 0.0104 / hr` (`~USD 7.59 / month`), whereas adding a single Managed NAT Gateway (`USD 0.045 / hr ≈ USD 32.85 / month` before data fees) + a second `t3.micro` (`USD 7.59 / month`) increases monthly compute/network spend by **more than 5x** (`> USD 48 / month`), and an ALB (`~USD 16.43 / month` base) + 5 Fargate tasks similarly exceeds `USD 35–50 / month` while often hitting Learner Lab IAM role creation blocks (`ecsTaskExecutionRole`).
  - `[Opinion]` Provisioning `examvault-subnet-private1-us-east-1a` (`10.0.2.0/24`) with a strictly local route table (`rtb-0c604e7e5b56ac680`, `USD 0.00` idle cost) cleanly prepares the VPC topology for future RDS/private-DB expansion without burning student credits on an always-on NAT Gateway.
- **Choice and justification:** We chose **Alternative C**. Combining `examvault-ec2-sg` perimeter filtering, single-port Docker publishing (`0.0.0.0:80->80`), and segmented `frontend-net` / `backend-net` Docker bridges delivers verifiable two-layer network isolation on a single `t3.micro` while avoiding `~USD 32.85 / month` in idle NAT Gateway charges and staying 100% compatible with AWS Academy Learner Lab.
- **Limitations:** A single `t3.micro` in `us-east-1a` represents a single host and single Availability Zone failure domain (if `i-07b1500b8edda7c5a` stops or `us-east-1a` experiences an outage, HTTP service is unavailable until recovery, as demonstrated during service stop/start in Test T8), and lacks native TLS termination at an ALB.

---

### Decision Record 3 — Container Architecture & Image Engineering: Multi-Stage Slim Microservices vs. Monolithic Full-Image Container

- **Decision question:** Should ExamVault package its web frontend, moderation workflow, public catalog, PDF storage driver, and database into a segmented multi-container Compose architecture using multi-stage `python:3.12-slim` / `alpine` images, or deploy a single monolithic Python/full-OS container image?
- **Alternatives:**
  1. *Alternative A (Single Monolithic App Container on Standard `python:3.12` Base Image):* Bundle static file serving, submission moderation, public catalog queries, and local file writes into one FastAPI process built with a single-stage `FROM python:3.12` Dockerfile running as `root`.
  2. *Alternative B (5-Container Microservices on Standard `python:3.12` Base Images):* Keep service boundaries separated, but build each Python service using single-stage `FROM python:3.12` without multi-stage `--prefix=/install` or memory limits.
  3. *Alternative C (5-Container Segmented Microservices with Multi-Stage `python:3.12-slim` & `alpine` Images, Non-Root `appuser`, and Single-Worker `mem_limit` Caps — Selected):* Separate `frontend` (`nginx:1.27-alpine`), `submission-review-service`, `catalog-service`, `document-service` (multi-stage `python:3.12-slim`, `uid=1000`), and `postgres` (`postgres:16-alpine`) across `frontend-net` and `backend-net`.
- **Criteria:** Root-disk footprint on a 16 GiB EC2 volume, RAM consumption on a 1 GiB `t3.micro`, fault isolation & blast-radius containment, least-privilege security (DB schema & OS user isolation), and build cache efficiency.
- **Sources:**
  - Docker Documentation, *Multi-Stage Builds & Dockerfile Best Practices*: `https://docs.docker.com/build/building/multi-stage/`
  - Docker Documentation, *Compose Specification — `mem_limit`, `depends_on` Healthchecks, and Networks*: `https://docs.docker.com/reference/compose-file/`
  - OWASP, *Docker Security Cheat Sheet (Rule 2: Set a Non-Root User; Rule 7: Limit Resources)*: `https://cheatsheetseries.owasp.org/cheatsheets/Docker_Security_Cheat_Sheet.html`
- **Evidence:**
  - `[Measured]` Building `catalog-service` on `examvault-ec2` with an unoptimized single-stage `FROM python:3.12` Dockerfile produced a **`1.7 GB`** unpacked image (`442,207,070 B` / `442.2 MB` content size), whereas our multi-stage `FROM python:3.12-slim` Dockerfile (`--no-cache-dir --prefix=/install`, `.dockerignore`, non-root `appuser`) produced a **`221 MB`** unpacked image (`53,893,147 B` / `53.9 MB` content size) — an **87.0% unpacked disk reduction** (`evidence/logs/03_r6_docker_measurements.txt`).
  - `[Measured]` Across three Python services, Alternative B (`3 x 1.7 GB = 5.1 GB`) would consume nearly a third of the 16 GiB root volume (`df -h /` showed `5.6 GiB` total used for the entire OS + all 5 production images!), whereas Alternative C keeps all 5 production images combined (`73.7 MB + 221 MB + 221 MB + 202 MB + 435 MB`) at **`1.15 GB`** unpacked.
  - `[Measured]` In Test T8 (`evidence/logs/05_t8_failure_recovery.txt`), stopping `examvault-catalog-service-1` caused `/api/catalog/health` to return `502 Bad Gateway` while `frontend` (`GET / -> 200`), `postgres`, `document-service`, and `submission-review-service` continued running `(healthy)` without crashing or losing state; restarting `catalog-service` restored full `200 OK` health within 15 seconds.
  - `[Estimated]` Running multi-worker Uvicorn (`--workers 4`) across three Python containers would multiply Python interpreter RSS by ~3–4x (`~350–450 MiB` additional RAM), risking swap thrashing on `t3.micro` (`908 MiB` RAM), whereas `--workers 1` kept total 5-container RAM at `92.3 MiB`–`182.1 MiB`.
  - `[Opinion]` Enforcing separate database roles (`review_user` vs. `catalog_user`) and separate microservice codebases prevents accidental SQL joins across bounded contexts and mirrors production cloud-native service boundaries without requiring Kubernetes overhead.
- **Choice and justification:** We chose **Alternative C**. Multi-stage `python:3.12-slim` and `alpine` images eliminate Alternative B's 5.1 GB disk bloat while preserving Alternative C's security advantages over a monolith: non-root `uid=1000(appuser)` containment, separate `review_db` / `catalog_db` schemas, `backend-net` isolation for `document-service` and `postgres`, and independent failure recovery (Test T8).
- **Limitations:** Inter-service HTTP calls (`submission-review-service -> catalog-service` and `-> document-service`) add local loopback/bridge serialization overhead and require careful distributed error handling (e.g., rolling back `review_db` updates if `_sync_catalog` fails with `HTTP 502`) compared to an in-process monolithic function call.

---

## Section 5: Verification, Testing & Recovery

### 5.1 Summary of Verification Suite (T1–T8)
All eight verification scenarios passed on live AWS infrastructure on **2026-12-17** (complete command-by-command table in [`docs/test_evidence_log.md`](test_evidence_log.md)):
- **T1 (Live End-to-End Browser Workflow — PASS):** Uploaded `CSE363_Sample_Midterm_2026.pdf` (`1,505 B`) on the live EC2 deployment (initial IP `http://44.203.235.247`), unlocked Reviewer Queue with `ExamVaultReview2026`, published submission `#1`, confirmed `1 verified exam` in Student Archive, verified `1,505 B` PDF download, and re-verified the exact published `CSE363` exam live in Chrome on `http://44.193.199.209` after an EC2 stop/start cycle (`aws_08_t1_live_app_published.png`).
- **T2 (Multi-Container Cooperation & Resource Budget — PASS):** Confirmed all 5 containers `(healthy)`, only `frontend` publishing `0.0.0.0:80->80/tcp`, `200 OK` cross-service HTTP logs, and `182.13 MiB` active (`92.27 MiB` steady-state) total RAM (`aws_07_t2_containers_healthy.png`).
- **T3 (EBS Persistence Across Container Recreation — PASS):** Executed `docker compose down && docker compose up -d`; verified `pgdata/` and `objects/exams/3f49805b87154bf4aff94b875c5a3267` persisted on `/dev/nvme1n1`, and confirmed `/api/catalog/exams` and browser reload still returned `CSE363` submission `#1` (`aws_09_t3_ebs_persistence.png`).
- **T4 (S3 Block Public Access, Versioning & Presigned URL — PASS):** Confirmed all 4 BPA flags `true` and `Versioning: Enabled` on `examvault-archive-645450316037`; stored v1 (`457 B`) and v2 (`548 B`), restored prior `VersionId` `FEY.gnJrwst9cp78CknOJ39Vh9Vxf6ur` intact, verified direct HTTPS returned `403 Forbidden`, and verified 900s presigned `GET` returned `200 OK` (`aws_13_t4_s3_versioning_presigned.png`).
- **T5 (EBS Snapshot & Read-Only Volume Restore — PASS):** Created snapshot `snap-01d39f072f7f4410b` (`completed`), restored temp volume `vol-0554319e14d5c42cc`, mounted `-o ro,noload`, verified PostgreSQL and PDF files, and immediately deleted `vol-0554319e14d5c42cc` (`aws_14_t5_ebs_snapshot_restore.png`).
- **T6 (Network & IAM Access Boundaries — PASS):** External `Test-NetConnection` passed TCP `80` (`True`) and failed TCP `5432` and `8002` (`False`) (`aws_11_t6_network_security.png`). On EC2, `LabRole` STS identity succeeded on `ec2:DescribeInstances` and returned `AccessDenied` on `iam:CreateUser` (`aws_12_t6_iam_tests.png`).
- **T7 (AWS CLI Multi-Service Automation — PASS):** Executed `scripts/backup_to_s3.sh` and `scripts/aws_ops_check.sh` across STS, EC2, EBS, and S3 with `EXIT_CODE=0` (`aws_15_t7_cli_script.png`).
- **T8 (Operational Outage Diagnosis & Recovery — PASS):** Simulated backend crash, diagnosed via `docker compose ps -a`, `curl -i`, and `frontend` Nginx error logs, and restored `(healthy)` `200 OK` state (`aws_10_t8_failure_recovery.png`).

### 5.2 Deep Dive: Failure Diagnosis & Recovery (T8) and Point-in-Time Restore (T5)
During **Test T8**, stopping `examvault-catalog-service-1` (`docker stop`) demonstrated clean microservice fault containment:
1. `docker compose ps -a` immediately flagged `examvault-catalog-service-1` as `Exited (0)` while the other four containers remained `Up (healthy)`.
2. Because `frontend/nginx.conf` configures dynamic Docker DNS resolution (`resolver 127.0.0.11 valid=10s ipv6=off;` with variable-backed `proxy_pass $catalog_upstream`), once the 10-second DNS TTL expired, `GET /api/catalog/health` immediately failed fast with `HTTP/1.1 502 Bad Gateway` instead of crashing Nginx on startup, and `docker compose logs frontend` pinpointed the root cause: `catalog-service could not be resolved (2: Server failure)`.
3. Running `docker start examvault-catalog-service-1` re-registered `catalog-service` on `frontend-net` and `backend-net`; within 15 seconds its `/api/catalog/health` probe verified `catalog_db` and `document-service` connectivity and transitioned back to `(healthy)` (`HTTP/1.1 200 OK`).

During **Test T5**, attaching snapshot-restored volume `vol-0554319e14d5c42cc` alongside live `/dev/nvme1n1` highlighted an important Linux block-storage subtlety: because an EBS snapshot is a block-level clone, `/dev/nvme2n1` had the exact same `ext4` UUID (`a8240718-2fe5-448e-a51e-71ae86b68918`) as live `/dev/nvme1n1` plus a dirty journal from the live online snapshot. Mounting with `-o ro,noload` prevented XFS/ext4 UUID collisions and skipped journal writes, allowing non-disruptive verification of `pgdata/PG_VERSION` and `objects/exams/3f49805b87154bf4aff94b875c5a3267` before detaching and deleting the temporary volume.

### 5.3 Honest AWS Academy Learner Lab Limitations
1. **IAM Role & Policy Creation Blocked:** Custom least-privilege roles cannot be created (`iam:CreateUser` / `iam:CreateRole` return `AccessDenied`), requiring reliance on `LabInstanceProfile` (`LabRole`), which grants broader permissions than a production-scoped backup role.
2. **Ephemeral Lab Session Lifecycle & Dynamic Public IPv4:** Learner Lab stops EC2 instances when the 4-hour lab timer expires, and without an Elastic IP, restarting `examvault-ec2` assigns a new public IPv4 address.
3. **HTTP-Only Demo Endpoint:** Because Learner Lab provides no Route 53 hosted domain and ACM certificates cannot be issued for bare EC2 public IPs, external browser traffic runs over HTTP port `80` rather than HTTPS `443`.

---

## Section 6: Cost Analysis, Cleanup Plan & Conclusion

### 6.1 AWS `us-east-1` Estimated Cost Breakdown (On-Demand Monthly vs. 7-Day Project Demo Window)

All rates below reflect official AWS `us-east-1` (N. Virginia) Linux On-Demand pricing (excluding AWS Free Tier discounts so true underlying resource costs are transparent):

| AWS Service & Resource | Provisioned Specification | `us-east-1` Unit Rate (USD) | Full Month (`730 hrs`) | 7-Day Demo Window (`168 hrs` / `0.23 mo`) | Cost-Control Status |
| :--- | :--- | :--- | :---: | :---: | :--- |
| **Amazon EC2 (`examvault-ec2`)** | `1 x t3.micro` (Ubuntu Linux, On-Demand) | `USD 0.0104 / hr` | `USD 7.59` | `USD 1.75` | Minimal 2-vCPU / 1 GiB burstable instance |
| **AWS Public IPv4 Address** | `1 x` In-use dynamic public IPv4 (`44.203.235.247` -> `44.193.199.209`) | `USD 0.0050 / hr` | `USD 3.65` | `USD 0.84` | Charged by AWS since Feb 2024 for all public IPv4s |
| **Amazon EBS Root Volume** | `16 GiB gp3` (`vol-01c5468d9d71c3f9d`, 3000 IOPS) | `USD 0.0800 / GiB-mo` | `USD 1.28` | `USD 0.29` | `DeleteOnTermination=true` |
| **Amazon EBS Data Volume** | `10 GiB gp3` (`vol-093777f2fb4f5b5a4`, 3000 IOPS) | `USD 0.0800 / GiB-mo` | `USD 0.80` | `USD 0.18` | Right-sized 10 GiB persistent DB + PDF volume |
| **Amazon EBS Snapshot** | `snap-01d39f072f7f4410b` (`~0.1 GiB` occupied blocks; `10 GiB` max cap) | `USD 0.0500 / GiB-mo` | `USD 0.01` *(up to `0.50` full)* | `< USD 0.01` *(up to `0.12`)* | Incremental block billing (`72 MiB` used on disk) |
| **Amazon EBS Temp Restore Vol** | `10 GiB gp3` (`vol-0554319e14d5c42cc`, existed `< 3 min`) | `USD 0.0800 / GiB-mo` | `USD 0.00` *(deleted)* | `< USD 0.01` | **Deleted immediately** in Test T5 (`describe-volumes` verified) |
| **Amazon S3 (`examvault-archive-...`)** | `< 10 MiB` S3 Standard + `< 100` `PUT`/`GET` requests | `USD 0.0230 / GiB-mo` + `USD 0.005 / 1k PUT` | `< USD 0.01` | `< USD 0.01` | Versioned logical dumps & catalog exports |
| **VPC, Subnets, Route Tables, IGW, SG** | `examvault-vpc` (`10.0.1.0/24` + `10.0.2.0/24`, **0 NAT GW**) | `USD 0.00` | `USD 0.00` | `USD 0.00` | Avoided Managed NAT Gateway (`USD 32.85/mo` saved!) |
| **Estimated Total** | **Complete Live ExamVault Stack** | — | **`~USD 13.34 / month`** | **`~USD 3.07 / week`** | Fits comfortably inside Learner Lab credit budget |

#### Critical Hidden-Charge Warnings
1. **Managed NAT Gateways (`USD 0.045 / hr = USD 32.85 / month` + `USD 0.045 / GB`):** Never attach a NAT Gateway to `examvault-subnet-private1-us-east-1a` unless actively required; a single forgotten NAT Gateway costs ~2.5x the entire ExamVault stack.
2. **Unattached EBS Volumes & Forgotten Snapshots:** EBS `gp3` volumes continue billing `USD 0.08 / GiB-month` even when an EC2 instance is `stopped` or when temporary restore volumes are left `available` (hence immediate deletion of `vol-0554319e14d5c42cc` in T5).
3. **Public IPv4 & Elastic IP Charges (`USD 0.005 / hr`):** AWS bills `USD 0.005 / hr` (`USD 3.65 / month`) for *every* allocated public IPv4 address (whether in-use on EC2 or an idle unassociated Elastic IP). Stopping EC2 releases its dynamic public IPv4, whereas an unassociated Elastic IP keeps billing 24/7.
4. **Versioned S3 Buckets:** Running `aws s3 rm` on a versioned bucket only inserts a `DeleteMarker` while continuing to bill for all historical `VersionId` objects until explicit version deletion or an S3 Lifecycle expiration rule is applied.

### 6.2 Tested Cleanup & Decommissioning Plan
After final course demonstration and grading, execute this exact sequence to bring recurring AWS charges to **`USD 0.00`**:
1. **Verify zero leftover restore volumes:** `aws ec2 describe-volumes --region us-east-1` (already tested in T5 after deleting `vol-0554319e14d5c42cc`).
2. **Purge all S3 object `Versions` and `DeleteMarkers`, then delete `examvault-archive-645450316037`:** Remove every `VersionId` via `aws s3api list-object-versions` + `delete-objects`, then run `aws s3api delete-bucket --bucket examvault-archive-645450316037`.
3. **Delete EBS Snapshot:** `aws ec2 delete-snapshot --region us-east-1 --snapshot-id snap-01d39f072f7f4410b`.
4. **Terminate EC2 & Delete Persistent EBS Volume:** `aws ec2 terminate-instances --instance-ids i-07b1500b8edda7c5a`, wait for termination (auto-deletes 16 GiB root volume `vol-01c5468d9d71c3f9d`), then run `aws ec2 delete-volume --volume-id vol-093777f2fb4f5b5a4`.
5. **Remove VPC Networking & Audit Zero Elastic IPs/NAT Gateways:** Confirm `describe-addresses` and `describe-nat-gateways` return empty lists, then delete `sg-03874531fd5e462fe`, subnets, route tables, detach/delete `igw-0bbae0c9dc76ecb65`, and delete `vpc-07d687d25097d9170`.

### 6.3 Conclusion, Lessons Learned & Future Improvements
Deploying ExamVault end-to-end on AWS demonstrated that disciplined IaaS engineering—multi-stage slim containers (`87.0%` smaller images), non-root runtime isolation, single-worker memory caps (`182.1 MiB` active RAM), segmented Docker bridge networks paired with VPC Security Groups, UUID-mounted EBS persistence, and role-authenticated versioned S3 backups—can deliver resilient, auditable cloud infrastructure on a `USD 13.34 / month` budget. Key operational lessons included accounting for Ubuntu 26.04's RAM-backed `/tmp` `tmpfs` on `1 GiB` instances, handling duplicate `ext4` UUIDs with `-o ro,noload` during online EBS snapshot restores, and matching HTTP verbs (`GET` vs. `HEAD`) to SigV4 presigned S3 URLs. Future iterations will add HTTPS/TLS via Let's Encrypt or an ACM-backed ALB with a custom domain, implement an `S3StorageBackend` class in `document-service` for direct versioned PDF offloading, and add S3 Lifecycle policies to transition older logical backups to S3 Glacier Instant Retrieval.

---

## Appendices

### Appendix A: Individual Contribution Log (CSE363 6-Role Structure)

> *Note to Team Lead: Fill in each teammate's name, AIU Student ID, and GitHub username/commit hash below prior to PDF submission.*

| CSE363 Project Role | Assigned Teammate & Student ID | Primary Technical Responsibilities & Deliverables | Key Repository Files / Evidence Owned | GitHub Username / Reference Commits |
| :--- | :--- | :--- | :--- | :--- |
| **1. Cloud Architect & VPC Network Lead** | `[FILL TEAMMATE NAME]`<br/>ID: `[FILL STUDENT ID]` | Designed 2-subnet VPC (`10.0.0.0/16`), public/private route tables, `examvault-ec2-sg` least-privilege rules, two-layer network isolation, and Mermaid architecture diagram. | `docs/architecture_diagram.mmd`, `docs/examvault_architecture.png`, `evidence/logs/06_t6_network_security.txt` (`aws_01`–`aws_03`, `aws_11`) | `[FILL GITHUB HANDLE / COMMIT HASH]` |
| **2. Compute & Storage Lead (EC2 & EBS)** | `[FILL TEAMMATE NAME]`<br/>ID: `[FILL STUDENT ID]` | Provisioned `examvault-ec2` (`t3.micro` + 2 GiB swap), formatted & `/etc/fstab`-mounted `vol-093777f2fb4f5b5a4` (`nofail`), executed T3 persistence and T5 EBS snapshot `ro,noload` restore + temp volume cleanup. | `compose.aws.yaml`, `evidence/logs/01_ebs_mount_and_docker_env.txt`, `04_t3_ebs_persistence.txt`, `09_t5_ebs_snapshot_restore.txt` (`aws_04`–`aws_06`, `aws_09`, `aws_14`) | `[FILL GITHUB HANDLE / COMMIT HASH]` |
| **3. Containerization & Microservices Lead (Docker)** | `[FILL TEAMMATE NAME]`<br/>ID: `[FILL STUDENT ID]` | Built multi-stage `python:3.12-slim` and `nginx:1.27-alpine` Dockerfiles, `.dockerignore` files, non-root `appuser` setup, segmented `compose.yaml` with healthchecks & `mem_limit` caps, and R6 size/RAM measurements. | `compose.yaml`, `*/Dockerfile`, `*/.dockerignore`, `evidence/logs/02_t2_containers_healthy.txt`, `03_r6_docker_measurements.txt` (`aws_07`) | `[FILL GITHUB HANDLE / COMMIT HASH]` |
| **4. Object Storage, Security & IAM Lead (S3 & IAM)** | `[FILL TEAMMATE NAME]`<br/>ID: `[FILL STUDENT ID]` | Configured private versioned S3 bucket `examvault-archive-645450316037` with Block Public Access, ran T4 prior-version recovery & presigned URL verification, and verified `LabInstanceProfile` (`LabRole`) & IAM `AccessDenied` boundary (T6). | `db/init.sql`, `.gitignore`, `.env.example`, `evidence/logs/07_t6_iam_tests.txt`, `08_t4_s3_versioning_presigned.txt` (`aws_12`, `aws_13`) | `[FILL GITHUB HANDLE / COMMIT HASH]` |
| **5. Automation, Operations & Reliability Lead (AWS CLI)** | `[FILL TEAMMATE NAME]`<br/>ID: `[FILL STUDENT ID]` | Authored reusable `scripts/aws_ops_check.sh` and `scripts/backup_to_s3.sh` (`set -euo pipefail`, zero embedded keys), verified T7 multi-service CLI checks, and executed T8 failure diagnosis & recovery. | `scripts/aws_ops_check.sh`, `scripts/backup_to_s3.sh`, `evidence/logs/05_t8_failure_recovery.txt`, `10_t7_cli_script.txt` (`aws_10`, `aws_15`) | `[FILL GITHUB HANDLE / COMMIT HASH]` |
| **6. QA Verification, Cost Analysis & Documentation Lead** | `[FILL TEAMMATE NAME]`<br/>ID: `[FILL STUDENT ID]` | Executed T1 live browser submission/moderation/download test, compiled structured T1–T8 test log, authored Trade-Off Decision Records 1–3, `us-east-1` cost model, cleanup checklist, `README.md`, and final report assembly. | `README.md`, `docs/ExamVault_Technical_Report.md`, `docs/test_evidence_log.md`, `docs/samples/CSE363_Sample_Midterm_2026.pdf` (`aws_08`) | `[FILL GITHUB HANDLE / COMMIT HASH]` |

---

### Appendix B: Key Deployment & Verification Commands

```bash
# 1. Baseline EBS mount, swap, and Docker verification on EC2
lsblk && df -h / /mnt/examvault-pgdata && tail -n 3 /etc/fstab && free -h
docker --version && docker compose version

# 2. Launch 5-service production stack with EBS bind mounts
cd ~/examvault
docker compose -f compose.yaml -f compose.aws.yaml up --build -d
docker compose ps
docker stats --no-stream

# 3. External Security Group boundary checks (from external Windows PowerShell)
Test-NetConnection 44.193.199.209 -Port 80     # TcpTestSucceeded : True
Test-NetConnection 44.193.199.209 -Port 5432   # TcpTestSucceeded : False
Test-NetConnection 44.193.199.209 -Port 8002   # TcpTestSucceeded : False

# 4. IAM Instance Profile verification & pre-approved negative test
aws sts get-caller-identity
aws iam create-user --user-name examvault-denied-test || true   # AccessDenied

# 5. Automated PostgreSQL + Catalog S3 versioned backup & 4-service operational audit
./scripts/backup_to_s3.sh --presign --redact-presign
./scripts/aws_ops_check.sh

# 6. Read-only EBS snapshot restore verification pattern
sudo mkdir -p /mnt/restore-test
sudo mount -o ro,noload /dev/nvme2n1 /mnt/restore-test
sudo ls -la /mnt/restore-test/pgdata /mnt/restore-test/objects/exams
sudo umount /mnt/restore-test && sudo rmdir /mnt/restore-test
```

---

### Appendix C: Evidence & Figure Index

| Figure / Evidence ID | File Path / Location | Description |
| :--- | :--- | :--- |
| **Architecture Figure** | `docs/examvault_architecture.png` (`docs/architecture_diagram.mmd`) | End-to-end AWS VPC, EC2, Docker bridge segmentation, EBS, Snapshot, S3, and IAM diagram |
| **`aws_01`** | `evidence/screenshots/aws_01_vpc_resource_map.png` | AWS Console: `examvault-vpc` (`vpc-07d687d25097d9170`) Resource Map showing public/private subnets and IGW |
| **`aws_02a`** | `evidence/screenshots/aws_02a_public_route_table.png` | AWS Console: Public Route Table (`rtb-0fb0d8e250a156665`) routing `0.0.0.0/0` to `igw-0bbae0c9dc76ecb65` |
| **`aws_02b`** | `evidence/screenshots/aws_02b_private_route_table.png` | AWS Console: Private Route Table (`rtb-0c604e7e5b56ac680`) restricted to `10.0.0.0/16 -> local` only |
| **`aws_03`** | `evidence/screenshots/aws_03_security_group_inbound.png` | AWS Console: `examvault-ec2-sg` (`sg-03874531fd5e462fe`) inbound TCP `80` and `/32` TCP `22` rules |
| **`aws_04`** | `evidence/screenshots/aws_04_ec2_instance_details.png` | AWS Console: `examvault-ec2` (`i-07b1500b8edda7c5a`, `t3.micro`, `LabRole`) running `3/3 checks passed` |
| **`aws_05`** | `evidence/screenshots/aws_05_ebs_volume_attached.png` | AWS Console: `examvault-pgdata-ebs` (`vol-093777f2fb4f5b5a4`, 10 GiB `gp3`) attached (`In-use`) on `i-07b1500b8edda7c5a` |
| **`aws_06` + Log `01`** | `evidence/screenshots/aws_06_ebs_and_docker_setup.png`<br/>`evidence/logs/01_ebs_mount_and_docker_env.txt` | Native PowerShell SSH: EC2 `lsblk`, `/mnt/examvault-pgdata` `df -h`, `/etc/fstab` UUID `nofail`, `2.0 GiB` swap, Docker versions |
| **`aws_07` + Log `02` & `03`** | `evidence/screenshots/aws_07_t2_containers_healthy.png`<br/>`evidence/logs/02_t2_containers_healthy.txt`, `03_r6_docker_measurements.txt` | **T2 & R6:** Native PowerShell SSH: All 5 containers `(healthy)`, single port `80`, RAM footprint, `1.7 GB -> 221 MB` build comparison |
| **`aws_08`** | `evidence/screenshots/aws_08_t1_live_app_published.png` | **T1:** Live Google Chrome tab on `http://44.193.199.209` (persisted from `http://44.203.235.247`) displaying `1 verified exam` (`CSE363` Midterm) |
| **`aws_09` + Log `04`** | `evidence/screenshots/aws_09_t3_ebs_persistence.png`<br/>`evidence/logs/04_t3_ebs_persistence.txt` | **T3:** Full `docker compose down && up -d` persistence proof across `/mnt/examvault-pgdata` and catalog API |
| **`aws_10` + Log `05`** | `evidence/screenshots/aws_10_t8_failure_recovery.png`<br/>`evidence/logs/05_t8_failure_recovery.txt` | **T8:** Simulated `catalog-service` stop (`Exited (0)` -> `502 Bad Gateway` + Nginx log) and healthy recovery (`200 OK`) |
| **`aws_11` + Log `06`** | `evidence/screenshots/aws_11_t6_network_security.png`<br/>`evidence/logs/06_t6_network_security.txt` | **T6 (Part 1):** External Windows PowerShell `Test-NetConnection` (`80: True`, `5432: False`, `8002: False`) |
| **`aws_12` + Log `07`** | `evidence/screenshots/aws_12_t6_iam_tests.png`<br/>`evidence/logs/07_t6_iam_tests.txt` | **T6 (Part 2) / R3:** AWS CLI v2 `sts get-caller-identity` (`LabRole`), `ec2:DescribeInstances`, and `iam:CreateUser` `AccessDenied` |
| **`aws_13` + Log `08`** | `evidence/screenshots/aws_13_t4_s3_versioning_presigned.png`<br/>`evidence/logs/08_t4_s3_versioning_presigned.txt` | **T4 / R5:** Private S3 bucket `examvault-archive-645450316037` BPA, Versioning, v1 restore, `403` direct vs `200 OK` presigned |
| **`aws_14` + Log `09`** | `evidence/screenshots/aws_14_t5_ebs_snapshot_restore.png`<br/>`evidence/logs/09_t5_ebs_snapshot_restore.txt` | **T5 / R4:** Snapshot `snap-01d39f072f7f4410b`, temp volume `vol-0554319e14d5c42cc` `ro,noload` check, and immediate deletion |
| **`aws_15` + Log `10`** | `evidence/screenshots/aws_15_t7_cli_script.png`<br/>`evidence/logs/10_t7_cli_script.txt` | **T7 / R7:** Execution of `scripts/backup_to_s3.sh` and `scripts/aws_ops_check.sh` (`EXIT_CODE=0`) |

---

### Appendix D: References

1. Amazon Web Services, *Amazon VPC User Guide — Subnets, Route Tables, Internet Gateways, and Security Groups*: `https://docs.aws.amazon.com/vpc/latest/userguide/what-is-amazon-vpc.html`
2. Amazon Web Services, *Amazon EC2 User Guide — IAM Roles for Amazon EC2 & Instance Metadata Service Version 2 (IMDSv2)*: `https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/iam-roles-for-amazon-ec2.html`
3. Amazon Web Services, *Amazon EBS User Guide — General Purpose SSD (`gp3`) Volumes & Amazon EBS Snapshots*: `https://docs.aws.amazon.com/ebs/latest/userguide/ebs-creating-snapshot.html`
4. Amazon Web Services, *Amazon S3 User Guide — Blocking Public Access, Using Versioning, and Sharing Objects with Presigned URLs*: `https://docs.aws.amazon.com/AmazonS3/latest/userguide/ShareObjectPreSignedURL.html`
5. Amazon Web Services, *AWS Shared Responsibility Model*: `https://aws.amazon.com/compliance/shared-responsibility-model/`
6. Amazon Web Services, *AWS Pricing — Amazon EC2, Amazon EBS, Amazon S3, and Amazon VPC (`us-east-1`)*: `https://aws.amazon.com/pricing/`
7. Docker Inc., *Multi-Stage Builds & Compose File Reference (`mem_limit`, `healthcheck`, `networks`)*: `https://docs.docker.com/build/building/multi-stage/` and `https://docs.docker.com/reference/compose-file/`
8. PostgreSQL Global Development Group, *PostgreSQL 16 Documentation — Client Authentication, Roles, and Schema Privileges*: `https://www.postgresql.org/docs/16/ddl-schemas.html`

---

### Appendix E: AI-Assistance Declaration (CSE363 Section 11)

In accordance with the CSE363 Cloud Computing academic-integrity policy at Alamein International University, the team declares that an AI engineering assistant was used during project development and verification for: (1) drafting multi-stage Dockerfiles, segmented `compose.yaml` / `compose.aws.yaml` configurations, and Bash CLI operational scripts (`scripts/aws_ops_check.sh`, `scripts/backup_to_s3.sh`); (2) automating terminal log capture and formatting structured documentation templates; and (3) reviewing AWS `us-east-1` unit pricing calculations and secret-redaction checks. All AWS resources (`examvault-vpc`, `examvault-ec2`, `examvault-pgdata-ebs`, `snap-01d39f072f7f4410b`, and `examvault-archive-645450316037`) were provisioned and verified against our live AWS Academy Learner Lab account (`645450316037`), every measurement and test outcome (T1–T8) reported in this document comes directly from real executions on our cloud environment without fabricated data, and all team members have reviewed and take full academic responsibility for the final architecture, code, security posture, and report.
