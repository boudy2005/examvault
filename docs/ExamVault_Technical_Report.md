# ExamVault — Containerized Cloud Application on AWS

**University:** Alamein International University — Faculty of Computer Science & Engineering  
**Course:** CSE363 — Cloud Computing (Fall 2026) — Milestone C Final Technical Report  
**Repository:** https://github.com/boudy2005/examvault  
**Live AWS Environment:** Account `645450316037` | Region `us-east-1` (`us-east-1a`) | Host `i-07b1500b8edda7c5a` (`ami-0bea84de378110048`) | Dynamic IPv4 `44.203.235.247` -> `44.193.199.209` -> `34.239.251.251` -> `44.198.190.109` (`2026-12-19`)  
**Submission Date:** December 17, 2026

## Team Members

| # | Full Name | AIU Student ID | Lead Role |
| :-: | :--- | :--- | :--- |
| 1 | Abdelrahman Mahmoud Hassan | 23102366 | Solution Architect / Researcher |
| 2 | Ahmed Elgohary | 23101549 | AWS Compute & Networking |
| 3 | Emad Zaki | 23101580 | Identity & Storage |
| 4 | Abdelrahman Mahmoud Gamal | 23101578 | Docker & Deployment |
| 5 | Abdelrahman Emadeldin | 23101893 | Automation & Cost |
| 6 | Khaled Mohamed Hamdy | 23101890 | Testing & Documentation |

---

## Section 1: Introduction

### 1.1 Problem Statement & Target Users
University students preparing for exams often depend on unverified past papers scattered across messaging chats and personal cloud folders. This informal model introduces mislabeled course metadata, broken links when answer keys are revised, and fragile single-container hosting that loses uploads on restart.

ExamVault addresses these gaps for two user groups at Alamein International University (AIU):
- **AIU Students:** Search and filter verified past exams by course code, semester, exam type, or keyword; inspect full revision histories; download verified PDFs; and submit candidate exam PDFs for moderation.
- **Course Reviewers (Faculty & TAs):** Unlock a passcode-protected Reviewer Queue (`X-Reviewer-Passcode`), inspect PDF uploads inline, standardize course metadata, publish or reject submissions, and append corrected PDF revisions (`v2`, `v3`, ...) while preserving immutable object keys.

### 1.2 Scope & Core Workflows
ExamVault implements a cost-disciplined **AWS IaaS** deployment (`Amazon VPC`, `EC2`, `EBS`, `S3`, `IAM`) running five memory-capped Docker containers on a single `t3.micro` instance. Multi-region active-active failover, managed Kubernetes (EKS), and paid NAT Gateways are intentionally out of scope.

Two end-to-end workflows drive the platform:
1. **Submission, Moderation & Immutable Revisioning:** Students upload a validated PDF (`<= 20 MB`, `.pdf` extension, `%PDF-` magic header) via `POST /api/submissions`. `submission-review-service` writes `v1` to `document-service` (`exams/<uuid>.pdf`) and creates a `Pending` row in `review_db`. Upon approval (`PATCH /api/submissions/{id}`), it transactionally syncs the verified exam into `catalog-service` over an internal token-protected route (`PUT /internal/exams/{id}`, `X-Internal-Token`). Later corrections (`POST /api/submissions/{id}/revisions`) append new versions under the same immutable `object_key`.
2. **Verified Catalog Search & Versioned Streaming:** Students query `GET /api/catalog/exams`, inspect revision metadata (`GET /api/catalog/exams/{id}/versions`), and stream any version (`GET /api/catalog/exams/{id}/download`) with sanitized `Content-Disposition` filenames.

---

## Section 2: Architecture

### 2.1 Cloud & Container Architecture Diagram

![ExamVault Cloud & Segmented Microservices Architecture](examvault_architecture.png)

*(Mermaid source: [`docs/architecture_diagram.mmd`](architecture_diagram.mmd))*

### 2.2 End-to-End Request, Data & Backup Flows
- **Ingress & Reverse Proxy:** External browsers reach `examvault-ec2` (active post-restart IP `44.193.199.209`; initial deployment IP `44.203.235.247`) over `TCP 80` via Internet Gateway `igw-0bbae0c9dc76ecb65`, permitted by `examvault-ec2-sg` (`sg-03874531fd5e462fe`). Only `frontend` (`nginx:1.27-alpine`) binds host port `80`; it serves static SPA files, blocks `/internal/*` (`403 Forbidden`), and proxies `/api/submissions*` (`:8001`) and `/api/catalog*` (`:8002`) across `frontend-net`.
- **Internal Service & Database Isolation:** `submission-review-service` and `catalog-service` span `frontend-net` and `backend-net`. On `backend-net`, each service authenticates to `postgres:5432` with its own isolated role and database (`review_user -> review_db`, `catalog_user -> catalog_db`, enforced via `REVOKE ALL` in `db/init.sql`) and streams PDFs through `document-service:8003`.
- **Persistence & Off-Instance Backups:** Active PostgreSQL files (`pgdata/`) and versioned PDFs (`objects/`) persist on dedicated 10 GiB `gp3` EBS volume `vol-093777f2fb4f5b5a4` (`/mnt/examvault-pgdata`). Point-in-time block recovery uses EBS Snapshot `snap-01d39f072f7f4410b` (attach -> mount -> inspect -> delete temp volume, matching Lab 3), while off-instance logical backups and catalog exports are uploaded over HTTPS via the AWS CLI (using `LabInstanceProfile` temporary STS credentials) to private versioned S3 bucket `examvault-archive-645450316037` (matching Lab 4).

### 2.3 AWS Service Justification & Shared Responsibility
- **AWS Service Roles:** `VPC` provides public/private subnet and route-table boundaries; `EC2` (`t3.micro`) gives full Docker/Linux control within a Free-Tier footprint; `EBS` (`gp3`) delivers POSIX `ext4` block storage and snapshots; `S3` delivers 11-nines multi-AZ versioned archival storage and presigned sharing; `IAM` (`LabInstanceProfile`) eliminates static credentials on EC2 via IMDSv2.
- **Shared Responsibility Model:** AWS secures physical facilities, Nitro hypervisors, AZ-level EBS replication, multi-AZ S3 durability, and IAM/STS control planes (*Security of the Cloud*). Our team secures `examvault-ec2-sg` rules, non-root `appuser` containers, Nginx `/internal/*` blocking, constant-time `hmac.compare_digest` auth checks, S3 Block Public Access, EBS snapshot testing, and `.gitignore`/secret redaction (*Security in the Cloud*).

### 2.4 Two-Layer Network Isolation
1. **Cloud Perimeter (VPC + Security Group):** `examvault-vpc` (`10.0.0.0/16`) separates public subnet `10.0.1.0/24` (`rtb-0fb0d8e250a156665 -> IGW`) from reserved private subnet `10.0.2.0/24` (`rtb-0c604e7e5b56ac680 -> local` only, no IGW/NAT). `examvault-ec2-sg` permits only `TCP 80` (`0.0.0.0/0`) and admin `TCP 22` (`/32`), dropping external probes to `5432` and `8001`–`8003` (verified in Test **T6**).
2. **Host Container Tier (Docker Compose Bridges):** `frontend` attaches **only** to `frontend-net`, while `postgres` and `document-service` attach **only** to `backend-net`. Docker DNS (`127.0.0.11`) and bridge isolation prevent `frontend` from resolving or reaching `postgres` or `document-service`, containing web-tier compromise.

---

## Section 3: Implementation

### 3.1 VPC, Networking & EC2 Host (`aws_01`–`aws_04`, `aws_06`)
- **Network Topology:** `examvault-vpc` (`vpc-07d687d25097d9170`, `10.0.0.0/16`) hosts public subnet `subnet-04f3c7ccfe4b3cfd2` (`10.0.1.0/24`, `rtb-0fb0d8e250a156665`) and local-only private subnet `subnet-0d89d190af72dbdd7` (`10.0.2.0/24`, `rtb-0c604e7e5b56ac680`), protected by `examvault-ec2-sg` (`sg-03874531fd5e462fe`) — *Evidence:* `evidence/screenshots/aws_01_vpc_resource_map.png`, `aws_02a_public_route_table.png`, `aws_02b_private_route_table.png`, `aws_03_security_group_inbound.png`.
- **Compute Host:** `examvault-ec2` (`i-07b1500b8edda7c5a`, `t3.micro`, Ubuntu 26.04.1 LTS, AMI `ami-0bea84de378110048`, `908 MiB` kernel RAM + `2.0 GiB` `/swapfile` OOM cushion, 16 GiB `gp3` root `vol-01c5468d9d71c3f9d`, Private IP `10.0.1.143`, Public IPv4 rotated `44.203.235.247` -> `44.193.199.209` -> `34.239.251.251` -> `44.198.190.109`) runs native Ubuntu `docker.io` (`29.1.3`) + `docker-compose-v2` (`2.40.3`) (not upstream `docker-ce`/`docker-compose-plugin`) — *Evidence:* `aws_04_ec2_instance_details.png`, `aws_06_ebs_and_docker_setup.png`.

### 3.2 IAM Access Control & Permission Matrix (`aws_12`)
Like **Lab 1**, IAM separates **Users** (human identities) from **Roles** (assumable identities) using explicit `Allow`/`Deny` policies. AWS Academy Learner Lab blocks creating IAM users/roles/policies, so per CSE363 Section 11, ExamVault attaches **`LabInstanceProfile` (`LabRole`)** to EC2 instead of storing static keys on disk, and proves an `Allow` (`ec2:DescribeInstances`) and `Deny` (`aws iam create-user` -> `AccessDenied`).

| Principal / Resource | Authentication | Allowed Actions Used | Denied / Restricted Actions | Verification Evidence |
| :--- | :--- | :--- | :--- | :--- |
| **Team Operators** (Federated Lab User) | AWS SSO session + `labsuser.pem` (gitignored) | Manage VPC, SG, EC2, EBS, S3; SSH `TCP 22` from `/32` IP | Creating IAM users/roles/policies; unapproved paid services | `aws_01`–`aws_06` |
| **EC2 Workload** (`assumed-role/LabRole/i-07b1500b8edda7c5a`) | `LabInstanceProfile` via IMDSv2 (auto-rotated STS) | `sts:GetCallerIdentity`; EC2/EBS describe & snapshot APIs; S3 bucket & object versioning APIs | **`iam:CreateUser`** (`AccessDenied` verified), IAM escalation | `aws_12_t6_iam_tests.png`, `07_t6_iam_tests.txt` |
| **Amazon S3 Bucket** (`examvault-archive-645450316037`) | Block Public Access (all 4 `On`) + Console Presign | Presigned URL holder: temporary `GET` (`15 min`) | All anonymous direct Object URLs (`AccessDenied` / `403`) | `aws_13a`–`aws_13e`, `08_t4_s3_versioning_presigned.txt` |

*Production Note:* Outside Learner Lab, `LabRole` would be replaced by a dedicated role scoped strictly to `s3:PutObject`/`GetObject*`/`ListBucketVersions` on `arn:aws:s3:::examvault-archive-645450316037/*` and `ec2:CreateSnapshot` on `vol-093777f2fb4f5b5a4`.

### 3.3 Storage Architecture: Container Layer vs. Docker Volumes vs. EBS & S3 (`aws_05`, `aws_09`, `aws_13a`–`e`, `aws_14a`–`d`)

| Storage Tier | Lifecycle & Scope | Role in ExamVault | Recovery & Durability |
| :--- | :--- | :--- | :--- |
| **1. Container Writable Layer (Ephemeral)** | Bound to a single container instance; destroyed on `docker compose down` / rebuild | Holds only transient runtime temp files; **never** stores DB or PDF state | None (data lost on container removal) |
| **2. Docker Named / Bind Volumes** | Stored on host filesystem; survives `docker compose down && up -d` | Portable named volumes (`postgres_data`, `document_data`) in local `compose.yaml`; host bind mounts in `compose.aws.yaml` | Host-local only unless backed by external block storage |
| **3. Amazon EBS (`vol-093777f2fb4f5b5a4`)** | Network-attached `10 GiB gp3` block device independent of containers, root OS disk, and EC2 stop/start | Mounted at `/mnt/examvault-pgdata` (`ext4` UUID `a8240718-...`, `defaults,nofail`) holding live `pgdata/` & `objects/` | Point-in-time EBS Snapshot `snap-01d39f072f7f4410b` (Lab 3 flow: snapshot -> temp volume -> mount -> verify) |

Screenshot `aws_06` grepped `/mnt/examvault-pgdata` in EC2's earlier `compose.yaml` before those two EBS bind mounts were split into `compose.aws.yaml` in Git. A small systemd drop-in (`wait-ebs.conf`) tells Docker to wait for `/mnt/examvault-pgdata` on EC2 restarts. Following **Lab 4**, off-instance backups live in private versioned S3 bucket `examvault-archive-645450316037` (Block Public Access all `true`, `Versioning: Enabled`, `AES256` SSE); Test **T4** verified two `VersionId`s (`FEY.gnJrwst9cp78CknOJ39Vh9Vxf6ur` and `QlRn_1eeLDBmF3jHQk2Bn2Lf..Ym1k86`), prior-version recovery, direct `403 Forbidden`, and 900s presigned `GET` `200 OK`.

### 3.4 Docker Optimizations & Live EC2 Measurements (`aws_07`, `03_r6_docker_measurements.txt`)
All custom services use pinned tags (`nginx:1.27-alpine`, `python:3.12-slim`, `postgres:16-alpine`), `.dockerignore` files, multi-stage `--no-cache-dir --prefix=/install` builds, non-root `uid=1000(appuser)` execution, healthcheck-gated `depends_on`, and single-worker `mem_limit` caps (`800 MiB` total):

| Metric (Measured Live on `examvault-ec2`) | Unoptimized (`python:3.12`, Single-Stage, Root) | Optimized (`python:3.12-slim`, Multi-Stage, `appuser`) | Improvement |
| :--- | :---: | :---: | :---: |
| **`catalog-service` Disk Size (`docker images`)** | `1.7 GB` | **`221 MB`** | **87.0% smaller (`7.69x`)** |
| **`catalog-service` Content (`docker image inspect`)** | `442,207,070 B` (`442.2 MB`) | **`53,893,147 B` (`53.9 MB`)** | **87.8% smaller** |
| **Runtime Privilege (`docker exec ... id`)** | `uid=0(root)` | **`uid=1000(appuser)`** | Non-root isolation |
| **5-Container Total RAM (`docker stats`)** | Unbounded | **`92.3 MiB` idle / `182.35 MiB` active** | `<= 20.1%` of `908 MiB` host |

### 3.5 AWS CLI Automation vs. AWS Console (`aws_15`, `10_t7_cli_script.txt`)
A single simplified 42-line script, `scripts/aws_ops_check.sh`, runs `set -euo pipefail` with simple environment-variable defaults (`AWS_REGION`, `INSTANCE_ID`, `VOLUME_ID`, `BUCKET`) and zero embedded keys to verify all 4 services in one pass: STS (`LabRole`), EC2 (`running`), EBS (volume + snapshot), and S3 (Block Public Access, Versioning, and object versions) (`EXIT_CODE=0`).
- **Advantage over Console:** Deterministic, scriptable multi-service verification and repeatable backups in <6 seconds with zero manual UI drift.
- **Limitation vs. Console:** Steeper JMESPath/signing semantics (e.g., `aws s3 presign` signs `GET`, so `curl -I` `HEAD` returns `403`) and no spatial visual overview comparable to the VPC Resource Map (`aws_01`).

---

## Section 4: Independent Research & Engineering Trade-Offs

### Decision Record 1 — Storage Placement: Hybrid EBS + Versioned S3 vs. EBS-Only or S3-Only

- **Decision question:** How should ExamVault place PostgreSQL data (`review_db`, `catalog_db`), active versioned PDFs, and disaster-recovery backups across Amazon EBS (`gp3`) and Amazon S3?
- **Alternatives:** (1) *EBS-Only* (all live data and backups on `vol-093777f2fb4f5b5a4`); (2) *S3-Only* (FUSE/Mountpoint-backed S3 for DB and PDFs); (3) *Hybrid Tiered (Selected)* (dedicated `gp3` EBS + Snapshots for live PostgreSQL/PDFs, plus private versioned S3 for logical dumps and exports).
- **Criteria:** POSIX transactional semantics (`fsync`, atomic renames), multi-AZ backup durability, granular version recovery, `us-east-1` cost, and `t3.micro` compatibility.
- **Sources:** AWS EBS `gp3` Guide (`https://docs.aws.amazon.com/ebs/latest/userguide/ebs-volume-types.html`); AWS S3 Versioning Guide (`https://docs.aws.amazon.com/AmazonS3/latest/userguide/Versioning.html`); AWS `us-east-1` Pricing (`https://aws.amazon.com/s3/pricing/`, `https://aws.amazon.com/ebs/pricing/`).
- **Evidence:**
  - `[Measured]` `vol-093777f2fb4f5b5a4` (`10 GiB gp3`, `73 MiB` used) preserved `review_db`, `catalog_db`, and `exams/3f49805b87154bf4aff94b875c5a3267.pdf` (`1,505 B`) across container recreation (T3), EC2 stop/start (`44.203.235.247 -> 44.193.199.209`), and snapshot restore `snap-01d39f072f7f4410b` (T5).
  - `[Measured]` `examvault-archive-645450316037` preserved distinct S3 `VersionId`s (`457 B` v1, `548 B` v2, `1,463 B` `.sql.gz`), blocked anonymous access (`403`), and served 900s presigned `GET` (`200 OK`) (T4, T7).
  - `[Estimated]` `gp3` EBS costs `USD 0.08/GiB-mo` (single-AZ), whereas S3 Standard costs `USD 0.023/GiB-mo` (`>= 3` AZs, ~71% cheaper per GiB) but lacks in-place byte-range locking required by PostgreSQL WAL files.
  - `[Opinion]` Abstracting `document-service/storage.py` behind `StorageBackend` preserves clean POSIX simplicity now while allowing an `S3StorageBackend` swap later.
- **Choice and justification:** **Hybrid Tiered Placement** satisfies PostgreSQL's strict POSIX block requirements on EBS while eliminating single-AZ backup risk via multi-AZ versioned S3 archives and zero-trust presigned URLs.
- **Limitations:** Active PDF uploads between backup intervals have a non-zero RPO and remain bounded by the 10 GiB EBS volume until resized or offloaded to native S3.

### Decision Record 2 — Compute & Network: Single Public-Subnet EC2 + Reserved Private Subnet vs. NAT-Backed Two-Tier or Fargate

- **Decision question:** How should ExamVault structure compute and VPC routing to maximize network isolation within student/Learner Lab budget and IAM constraints?
- **Alternatives:** (1) *Two-Tier EC2 + Managed NAT Gateway* (public web EC2 + private-subnet DB EC2); (2) *Amazon ECS on AWS Fargate + ALB*; (3) *Single `t3.micro` in Public Subnet + Strict SG + Dual Docker Bridges + Reserved No-NAT Private Subnet (Selected)*.
- **Criteria:** Monthly `us-east-1` cost, external attack-surface minimization, Learner Lab IAM compatibility, and operational simplicity.
- **Sources:** AWS VPC NAT Gateway Pricing (`https://aws.amazon.com/vpc/pricing/`); AWS EC2 & Fargate Pricing (`https://aws.amazon.com/ec2/pricing/on-demand/`, `https://aws.amazon.com/fargate/pricing/`); Docker Bridge Networking (`https://docs.docker.com/engine/network/drivers/bridge/`).
- **Evidence:**
  - `[Measured]` External PowerShell probes (`06_t6_network_security.txt`) passed `44.193.199.209:80` (`True`) and blocked `:5432` and `:8002` (`False`); inside EC2, `frontend` cannot resolve `postgres` or `document-service`, and `/internal/*` returns `403`.
  - `[Measured]` All 5 containers fit comfortably on one `t3.micro` (`92.3 MiB` idle / `182.35 MiB` active RAM out of `908 MiB`).
  - `[Estimated]` One `t3.micro` costs `USD 7.59/mo`, whereas adding a Managed NAT Gateway (`USD 0.045/hr ≈ USD 32.85/mo` + data) + second EC2 exceeds `USD 48/mo` (>5x cost), and ALB + Fargate exceeds `USD 35–50/mo` while hitting Learner Lab IAM role-creation restrictions.
  - `[Opinion]` Keeping `10.0.2.0/24` (`rtb-0c604e7e5b56ac680`, local-only, `USD 0.00/mo`) maintains clean subnet architecture for future RDS expansion without idle NAT spend.
- **Choice and justification:** **Single `t3.micro` + Two-Layer Isolation** delivers verified perimeter and container-bridge isolation while saving `~USD 32.85/mo` in idle NAT fees and working cleanly under `LabRole`.
- **Limitations:** Single host/AZ failure domain (downtime during host stop/start) and no ALB-managed TLS termination.

### Decision Record 3 — Container Architecture: Multi-Stage Slim Microservices vs. Full-Image Monolith

- **Decision question:** Should ExamVault deploy five segmented microservices using multi-stage `python:3.12-slim` / `alpine` images or a single monolithic container on a standard `python:3.12` base?
- **Alternatives:** (1) *Single Monolithic Container (`FROM python:3.12`, root)*; (2) *5 Microservices on Standard `python:3.12`*; (3) *5 Segmented Microservices on Multi-Stage `python:3.12-slim` & `alpine`, Non-Root `appuser`, Single-Worker `mem_limit` Caps (Selected)*.
- **Criteria:** Root-disk footprint (`16 GiB`), `t3.micro` RAM ceiling, fault isolation, and least-privilege OS/DB boundaries.
- **Sources:** Docker Multi-Stage Builds (`https://docs.docker.com/build/building/multi-stage/`); Docker Compose Reference (`https://docs.docker.com/reference/compose-file/`); OWASP Docker Security Cheat Sheet (`https://cheatsheetseries.owasp.org/cheatsheets/Docker_Security_Cheat_Sheet.html`).
- **Evidence:**
  - `[Measured]` On EC2 (`03_r6_docker_measurements.txt`), `catalog-service` dropped from `1.7 GB` (`442.2 MB` content) on single-stage `python:3.12` to `221 MB` (`53.9 MB` content) on multi-stage `python:3.12-slim` (**87.0% disk reduction**), keeping all 5 production images at `1.15 GB` total instead of `>5.1 GB`.
  - `[Measured]` Stopping `catalog-service` in T8 (`05_t8_failure_recovery.txt`) isolated the `502 Bad Gateway` to `/api/catalog/*` while `frontend`, `postgres`, `document-service`, and `submission-review-service` stayed `(healthy)` and recovered within 15 seconds of `docker start`.
  - `[Estimated]` Multi-worker Uvicorn (`--workers 4`) across 3 Python services would add `~350–450 MiB` RSS and risk swap thrashing on `908 MiB` RAM; `--workers 1` keeps RAM under `183 MiB`.
  - `[Opinion]` Separate services and DB roles (`review_user` vs. `catalog_user`) enforce clean bounded contexts with minimal operational overhead.
- **Choice and justification:** **Multi-Stage Slim Microservices** cut Python image disk usage by 87%, enforce non-root `uid=1000` execution, and provide verifiable fault containment.
- **Limitations:** Inter-service HTTP calls add bridge serialization latency and require explicit rollback handling in `submission-review-service` if catalog sync fails.

---

## Section 5: Verification, Testing & Recovery

### 5.1 Verification Summary (T1–T8)
All eight tests passed on live AWS infrastructure on `2026-12-17` (full matrix in [`docs/test_evidence_log.md`](test_evidence_log.md)):
- **T1 (`aws_08`):** Uploaded `CSE363_Sample_Midterm_2026.pdf` (`1,505 B`), unlocked Reviewer Queue (`<configured in .env>`), published submission `#1`, verified `1 verified exam` + download, and confirmed persistence in Chrome on `http://44.193.199.209` after EC2 restart.
- **T2 (`aws_07`):** All 5 containers `(healthy)`, only `frontend` publishing `:80`, `182.35 MiB` active / `92.3 MiB` idle RAM.
- **T3 (`aws_09`):** Full `docker compose down && up -d` retained `/mnt/examvault-pgdata/pgdata`, `objects/`, and `CSE363` in `/api/catalog/exams`.
- **T4 (`aws_13a`–`e`):** Lab 4 S3 Console workflow — Block Public Access = `On`, Versioning = `Enabled`, **Show versions** (`v1`/`v2` `VersionId`s), direct Object URL `AccessDenied`, and 15-min Console **Share with a presigned URL** loading catalog JSON cleanly (zero tokens committed).
- **T5 (`aws_14a`–`d`):** Lab 3 EC2 Console + terminal workflow — restored `snap-01d39f072f7f4410b` to `vol-09df5464b0d35a083` (`Restored Volume`), attached `/dev/sdg`, verified `pgdata/PG_VERSION` and `objects/exams` (`-o ro,noload`), unmounted, and detached/deleted `vol-09df5464b0d35a083`.
- **T6 (`aws_11`, `aws_12`):** External PowerShell `Test-NetConnection` passed `:80` (`True`) and blocked `:5432` and `:8002` (`False`); EC2 `LabRole` passed `ec2:DescribeInstances` and returned `AccessDenied` on `iam:CreateUser`.
- **T7 (`aws_15`):** Simplified 42-line `scripts/aws_ops_check.sh` passed across STS, EC2, EBS, and S3 (`EXIT_CODE=0`, refreshed `2026-12-19` on `34.239.251.251`).
- **T8 (`aws_10`):** Backend outage simulated, diagnosed, and recovered cleanly.

### 5.2 Failure Recovery (T8), Snapshot Restore (T5) & Lab Limitations
In **T8**, stopping `examvault-catalog-service-1` produced `Exited (0)` in `docker compose ps -a` and `HTTP/1.1 502 Bad Gateway` once Nginx's `10s` Docker DNS cache expired (`catalog-service could not be resolved`); `docker start` restored `(healthy)` and `200 OK` within 15 seconds. In **T5**, we followed Lab 3's Console + SSH flow (**Snapshots → Create volume from snapshot → Volumes → Attach volume `/dev/sdg` → SSH mount/verify/unmount → Detach & Delete temp volume**), adding `-o ro,noload` only because Ubuntu Nitro saw a duplicate `ext4` UUID on the same host, then deleted `vol-09df5464b0d35a083` (Console & `describe-volumes` confirmed only the 2 live `in-use` volumes remain).

**Honest AWS Academy Learner Lab Limitations:** (1) Custom IAM role/user creation is blocked (`AccessDenied`), requiring `LabRole`; (2) 4-hour lab session resets rotate the dynamic Public IPv4 (`44.203.235.247 -> 44.193.199.209 -> 34.239.251.251 -> 44.198.190.109`) and AWS Console's "open address" link defaults to closed `https://` (`443`) rather than `http://` (`80`); (3) no Route 53 domain or ACM certificate is available for bare EC2 IPs.

---

## Section 6: Cost Analysis, Cleanup Plan & Conclusion

### 6.1 Estimated Cost Breakdown (`us-east-1`, On-Demand, No Free-Tier Discounts)

| AWS Service & Resource | Specification | `us-east-1` Rate | Full Month (`730 h`) | 7-Day Demo (`168 h`) | Cost Control |
| :--- | :--- | :--- | :---: | :---: | :--- |
| **EC2 (`examvault-ec2`)** | `1 x t3.micro` Linux | `USD 0.0104 / hr` | `USD 7.59` | `USD 1.75` | Minimal burstable host |
| **Public IPv4 Address** | `1 x` dynamic IPv4 (`44.198.190.109` active; prev `34.239.251.251`) | `USD 0.0050 / hr` | `USD 3.65` | `USD 0.84` | Released when EC2 stops |
| **EBS Root Volume** | `16 GiB gp3` (`vol-01c5468d9d71c3f9d`) | `USD 0.0800 / GiB-mo` | `USD 1.28` | `USD 0.29` | `DeleteOnTermination=true` |
| **EBS Data Volume** | `10 GiB gp3` (`vol-093777f2fb4f5b5a4`) | `USD 0.0800 / GiB-mo` | `USD 0.80` | `USD 0.18` | Right-sized persistent disk |
| **EBS Snapshot** | `snap-01d39f072f7f4410b` (`~0.1 GiB` used) | `USD 0.0500 / GiB-mo` | `USD 0.01` *(max `0.50`)* | `< USD 0.01` | Incremental block billing |
| **EBS Temp Restore Vol** | `vol-09df5464b0d35a083` (`< 5 min`, Lab 3 Console test) | `USD 0.0800 / GiB-mo` | `USD 0.00` *(deleted)* | `< USD 0.01` | **Deleted immediately (T5)** |
| **S3 (`examvault-archive-...`)** | `< 10 MiB` Standard + `< 100` calls | `USD 0.023 / GiB-mo` | `< USD 0.01` | `< USD 0.01` | Versioned logical backups |
| **VPC, Subnets, RTBs, IGW, SG** | `examvault-vpc` (**0 NAT GW**, **0 EIP**) | `USD 0.00` | `USD 0.00` | `USD 0.00` | Saves `USD 32.85/mo` vs NAT |
| **Estimated Total** | **Full Live ExamVault Stack** | — | **`~USD 13.34 / mo`** | **`~USD 3.07 / wk`** | Within Learner Lab credits |

**Hidden-Charge Warnings:** (1) **Managed NAT Gateways** add `USD 0.045/hr` (`USD 32.85/mo` + per-GB fees); (2) **Unattached EBS volumes** bill `USD 0.08/GiB-mo` even when EC2 is stopped; (3) **Unassociated Elastic IPs** bill `USD 0.005/hr` (`USD 3.65/mo`) 24/7; (4) **Versioned S3 buckets** keep billing historical `VersionId`s after `aws s3 rm` unless versions/delete-markers are purged or expired by lifecycle rules.

### 6.2 Tested Cleanup Checklist & Conclusion
After final grading, bring recurring charges to **`USD 0.00`** in five steps: (1) confirm zero unattached EBS volumes via `aws ec2 describe-volumes` (verified in T5); (2) delete all S3 `Versions` and `DeleteMarkers` in `examvault-archive-645450316037`, then `delete-bucket`; (3) delete snapshot `snap-01d39f072f7f4410b`; (4) terminate `i-07b1500b8edda7c5a` (auto-deletes root volume) and delete `vol-093777f2fb4f5b5a4`; (5) verify zero Elastic IPs (`describe-addresses`) and zero NAT Gateways (`describe-nat-gateways`), then remove `sg-03874531fd5e462fe`, subnets, route tables, `igw-0bbae0c9dc76ecb65`, and `vpc-07d687d25097d9170`.

**Conclusion & Lessons Learned:** ExamVault proves that disciplined AWS IaaS engineering—multi-stage slim containers (`87.0%` smaller), non-root execution, `182.35 MiB` active RAM footprint, two-layer VPC/Docker isolation, UUID-mounted EBS with a `wait-ebs.conf` reboot guard, and role-authenticated versioned S3 backups—delivers production-grade reliability at `~USD 13.34/month`. Key operational lessons included avoiding Ubuntu 26.04's RAM-backed `/tmp` `tmpfs` for large installers, using `-o ro,noload` when mounting a cloned snapshot on the same host, and matching HTTP `GET` to SigV4 presigned S3 URLs. Future work includes HTTPS via ACM + ALB with a custom domain, a native `S3StorageBackend` driver, and S3 Glacier lifecycle policies.

---

## Appendices

### Appendix A: Individual Contribution Log

| Student Name & AIU ID | Lead Area | Primary Tasks Completed | Date | GitHub Handle / Commit / Evidence |
| :--- | :--- | :--- | :---: | :--- |
| **Abdelrahman Mahmoud Hassan** (23102366) | Solution Architect / Researcher | Designed 2-layer VPC/Docker architecture, Mermaid diagram (`docs/examvault_architecture.png`), Shared Responsibility analysis, and Decision Records 1–3. | 2026-12-17 | Commits `950a4d2`, `b9691e1`, `b48cbe3`; `docs/architecture_diagram.mmd`, `docs/examvault_architecture.png` |
| **Ahmed Elgohary** (23101549) | AWS Compute & Networking | Provisioned `examvault-vpc`, public/private subnets & route tables, `examvault-ec2-sg`, `examvault-ec2` (`t3.micro` + swap), and external T6 port checks. | 2026-12-17 | Commits `950a4d2`, `b9691e1`; `aws_01`–`aws_04`, `aws_11`, `evidence/logs/06_t6_network_security.txt` |
| **Emad Zaki** (23101580) | Identity & Storage | Mounted `vol-093777f2fb4f5b5a4` (`ext4` UUID + `wait-ebs.conf`), verified `LabRole` & `AccessDenied` (T6), Lab 4 S3 Console BPA/versions/presign (T4), EBS persistence (T3), and Lab 3 Console snapshot restore (T5). | 2026-12-19 | Commits `950a4d2`, `b9691e1`, `1c7a534`; `db/init.sql`, `aws_05`, `aws_09`, `aws_12`, `aws_13a`–`e`, `aws_14a`–`d`, `evidence/logs/04`, `07`, `08`, `09` |
| **Abdelrahman Mahmoud Gamal** (23101578) | Docker & Deployment | Built multi-stage `python:3.12-slim` & `nginx:1.27-alpine` Dockerfiles, `.dockerignore`, segmented `compose.yaml`/`compose.aws.yaml`, non-root `appuser`, and R6 image/RAM measurements. | 2026-12-17 | `boudy2005` — commits `7938a05`, `950a4d2`; `compose.yaml`, `compose.aws.yaml`, `*/Dockerfile`, `aws_06`, `aws_07`, `evidence/logs/01`–`03` |
| **Abdelrahman Emadeldin** (23101893) | Automation & Cost | Authored simplified 42-line `scripts/aws_ops_check.sh` (T7), executed T8 outage diagnosis/recovery, and built `us-east-1` cost model & cleanup plan. | 2026-12-19 | Commits `950a4d2`, `b9691e1`; `scripts/aws_ops_check.sh`, `aws_10`, `aws_15`, `evidence/logs/05`, `10` |
| **Khaled Mohamed Hamdy** (23101890) | Testing & Documentation | Executed live T1 browser workflow & post-reboot persistence check, compiled `docs/test_evidence_log.md`, `README.md`, sample PDF, and final Milestone C report packaging. | 2026-12-17 | Commits `950a4d2`, `b9691e1`, `b48cbe3`; `README.md`, `docs/test_evidence_log.md`, `docs/ExamVault_Technical_Report.md`, `aws_08` |

---

### Appendix B: Key Deployment & Verification Commands

```bash
# 1. Baseline EBS mount, swap, systemd boot ordering, and Docker check on EC2
lsblk && df -h / /mnt/examvault-pgdata && tail -n 3 /etc/fstab && free -h
printf "[Unit]\nRequiresMountsFor=/mnt/examvault-pgdata\n" | sudo tee /etc/systemd/system/docker.service.d/wait-ebs.conf
sudo systemctl daemon-reload

# 2. Launch 5-service production stack with EBS bind mounts
cd ~/examvault && docker compose -f compose.yaml -f compose.aws.yaml up --build -d
docker compose ps && docker stats --no-stream

# 3. External Security Group boundary checks (local Windows PowerShell)
Test-NetConnection 44.193.199.209 -Port 80     # TcpTestSucceeded : True
Test-NetConnection 44.193.199.209 -Port 5432   # TcpTestSucceeded : False
Test-NetConnection 44.193.199.209 -Port 8002   # TcpTestSucceeded : False

# 4. IAM role identity & pre-approved negative test
aws sts get-caller-identity
aws iam create-user --user-name examvault-denied-test || true   # AccessDenied

# 5. Reusable 4-service AWS operational audit
./scripts/aws_ops_check.sh && echo "EXIT_CODE=$?"

# 6. Read-only EBS snapshot restore verification pattern
sudo mkdir -p /mnt/restore-test && sudo mount -o ro,noload /dev/nvme2n1 /mnt/restore-test
sudo ls -la /mnt/restore-test/pgdata /mnt/restore-test/objects
sudo umount /mnt/restore-test && sudo rmdir /mnt/restore-test
```

---

### Appendix C: Evidence & Figure Index

| Evidence ID | Repository Path | Description |
| :--- | :--- | :--- |
| **Diagram** | `docs/examvault_architecture.png` (`docs/architecture_diagram.mmd`) | End-to-end AWS VPC, EC2, Docker bridge segmentation, EBS, Snapshot, S3 & IAM diagram |
| **`aws_01`** | `evidence/screenshots/aws_01_vpc_resource_map.png` | AWS Console: `examvault-vpc` (`vpc-07d687d25097d9170`) Resource Map |
| **`aws_02a`** | `evidence/screenshots/aws_02a_public_route_table.png` | AWS Console: Public Route Table (`rtb-0fb0d8e250a156665` -> `igw-0bbae0c9dc76ecb65`) |
| **`aws_02b`** | `evidence/screenshots/aws_02b_private_route_table.png` | AWS Console: Private Route Table (`rtb-0c604e7e5b56ac680`, `10.0.0.0/16 -> local` only) |
| **`aws_03`** | `evidence/screenshots/aws_03_security_group_inbound.png` | AWS Console: `examvault-ec2-sg` (`sg-03874531fd5e462fe`) TCP `80` & `/32` TCP `22` rules |
| **`aws_04`** | `evidence/screenshots/aws_04_ec2_instance_details.png` | AWS Console: `examvault-ec2` (`i-07b1500b8edda7c5a`, `t3.micro`, `LabRole`, `3/3 checks`) |
| **`aws_05`** | `evidence/screenshots/aws_05_ebs_volume_attached.png` | AWS Console: `examvault-pgdata-ebs` (`vol-093777f2fb4f5b5a4`, `10 GiB gp3`, `In-use`) |
| **`aws_06` + `01`** | `evidence/screenshots/aws_06_ebs_and_docker_setup.png` · `evidence/logs/01_ebs_mount_and_docker_env.txt` | Native PowerShell SSH: `lsblk`, `/mnt/examvault-pgdata`, `/etc/fstab` UUID `nofail`, swap, Docker |
| **`aws_07` + `02`/`03`** | `evidence/screenshots/aws_07_t2_containers_healthy.png` · `evidence/logs/02_t2_containers_healthy.txt`, `03_r6_docker_measurements.txt` | **T2 & R6:** Native PowerShell SSH: all 5 `(healthy)`, `:80` only, RAM stats, `1.7 GB -> 221 MB` |
| **`aws_08`** | `evidence/screenshots/aws_08_t1_live_app_published.png` | **T1:** Real Google Chrome window on `http://44.193.199.209` showing `1 verified exam` (`CSE363`) |
| **`aws_09` + `04`** | `evidence/screenshots/aws_09_t3_ebs_persistence.png` · `evidence/logs/04_t3_ebs_persistence.txt` | **T3:** Native PowerShell SSH: `docker compose down && up -d` persistence proof |
| **`aws_10` + `05`** | `evidence/screenshots/aws_10_t8_failure_recovery.png` · `evidence/logs/05_t8_failure_recovery.txt` | **T8:** Native PowerShell SSH: `Exited (0)` -> `502 Bad Gateway` -> `docker start` -> `200 OK` |
| **`aws_11` + `06`** | `evidence/screenshots/aws_11_t6_network_security.png` · `evidence/logs/06_t6_network_security.txt` | **T6 (Part 1):** Native Windows PowerShell `Test-NetConnection` (`80: True`, `5432/8002: False`) |
| **`aws_12` + `07`** | `evidence/screenshots/aws_12_t6_iam_tests.png` · `evidence/logs/07_t6_iam_tests.txt` | **T6 (Part 2) / R3:** Native PowerShell SSH: `LabRole` STS identity & `iam:CreateUser` `AccessDenied` |
| **`aws_13a`–`e` + `08`** | `evidence/screenshots/aws_13a_s3_permissions_bpa.png`, `aws_13b_s3_show_versions.png`, `aws_13c_s3_direct_access_denied.png`, `aws_13d_s3_presigned_created.png`, `aws_13e_s3_presigned_loaded.png` · `evidence/logs/08_t4_s3_versioning_presigned.txt` | **T4 / R5 (Lab 4 Console):** S3 BPA `On`, Versioning `Enabled`, **Show versions**, direct `AccessDenied`, and 15-min Console **Share with a presigned URL** |
| **`aws_14a`–`d` + `09`** | `evidence/screenshots/aws_14a_ebs_create_volume_from_snapshot.png`, `aws_14b_ebs_restored_volume_attached.png`, `aws_14c_ebs_restore_mount_terminal.png`, `aws_14d_ebs_cleanup_verified.png` · `evidence/logs/09_t5_ebs_snapshot_restore.txt` | **T5 / R4 (Lab 3 Console + SSH):** `snap-01d39f072f7f4410b` -> `vol-09df5464b0d35a083` (`/dev/sdg`), `ro,noload` SSH verify, detach & delete (2 live volumes left) |
| **`aws_15` + `10`** | `evidence/screenshots/aws_15_t7_cli_script.png` · `evidence/logs/10_t7_cli_script.txt` | **T7 / R7:** Native PowerShell SSH: simplified 42-line `aws_ops_check.sh` (`EXIT_CODE=0`, `2026-12-19`) |

---

### Appendix D: References

1. AWS, *Amazon VPC User Guide — Subnets, Route Tables, Internet Gateways, and Security Groups*: `https://docs.aws.amazon.com/vpc/latest/userguide/what-is-amazon-vpc.html`
2. AWS, *Amazon EC2 User Guide — IAM Roles for Amazon EC2 & IMDSv2*: `https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/iam-roles-for-amazon-ec2.html`
3. AWS, *Amazon EBS User Guide — `gp3` Volumes & EBS Snapshots*: `https://docs.aws.amazon.com/ebs/latest/userguide/ebs-creating-snapshot.html`
4. AWS, *Amazon S3 User Guide — Block Public Access, Versioning & Presigned URLs*: `https://docs.aws.amazon.com/AmazonS3/latest/userguide/ShareObjectPreSignedURL.html`
5. AWS, *Shared Responsibility Model & `us-east-1` Pricing*: `https://aws.amazon.com/compliance/shared-responsibility-model/` and `https://aws.amazon.com/pricing/`
6. Docker Inc., *Multi-Stage Builds & Compose File Reference*: `https://docs.docker.com/build/building/multi-stage/` and `https://docs.docker.com/reference/compose-file/`
7. OWASP, *Docker Security Cheat Sheet*: `https://cheatsheetseries.owasp.org/cheatsheets/Docker_Security_Cheat_Sheet.html`
8. PostgreSQL Global Development Group, *PostgreSQL 16 Schemas & Privileges*: `https://www.postgresql.org/docs/16/ddl-schemas.html`

---

### Appendix E: AI-Assistance Declaration (CSE363 Section 11)

In accordance with the CSE363 Cloud Computing academic-integrity policy at Alamein International University, the team declares that an AI engineering assistant was used for: (1) drafting multi-stage Dockerfiles, segmented `compose.yaml`/`compose.aws.yaml`, and the reusable Bash CLI script (`scripts/aws_ops_check.sh`); (2) automating verification log capture and documentation formatting; and (3) auditing `us-east-1` pricing math and secret-redaction checks. All AWS resources (`examvault-vpc`, `examvault-ec2`, `examvault-pgdata-ebs`, `snap-01d39f072f7f4410b`, and `examvault-archive-645450316037`) were provisioned and verified on our live AWS Academy Learner Lab account (`645450316037`), every reported measurement and T1–T8 test result reflects real executions with zero fabricated data, and all six team members have reviewed and take full academic responsibility for the final submission.
