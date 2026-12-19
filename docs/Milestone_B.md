# ExamVault — Milestone B Technical Checkpoint (Containerization & AWS Foundation)

**Course:** CSE363 Cloud Computing — Alamein International University (AIU)  
**Milestone:** Milestone B — Technical Checkpoint (Week 13)  
**Repository:** https://github.com/boudy2005/examvault  
- **AWS Environment:** Account `645450316037` | Region `us-east-1` (`us-east-1a`) | VPC `examvault-vpc` (`vpc-07d687d25097d9170`) | Host `examvault-ec2` (`i-07b1500b8edda7c5a`, `ami-0bea84de378110048`)

> **Scope Note:** This document organizes and indexes the **existing Milestone B deliverables already present in this repository** (local/cloud multi-container Docker setup, `.dockerignore`, `.env.example`, Docker Compose networking/healthchecks, AWS VPC/EC2/SG foundation, persistent EBS + host setup, vertical-slice proof, and existing evidence screenshots). For final Milestone C deliverables (S3 versioning/presigned URLs, EBS snapshot restore, AWS CLI scripts, research decision records, and cost analysis), see [`docs/ExamVault_Technical_Report.md`](ExamVault_Technical_Report.md) and [`docs/test_evidence_log.md`](test_evidence_log.md).

---

## 1. Containerization & Docker Optimizations

All five services use pinned base image tags (zero `:latest` tags in Dockerfiles or Compose files).

### 1.1 Existing Dockerfiles & Implemented Optimizations

| Service | Dockerfile & Lines | Base Image (Pinned) | Optimizations Actually Implemented on Disk |
| :--- | :--- | :--- | :--- |
| **`frontend`** | [`frontend/Dockerfile`](../frontend/Dockerfile) (`L1–L8`) | `nginx:1.27-alpine` (`L1`) | Minimal Alpine Nginx runtime; copies [`frontend/nginx.conf`](../frontend/nginx.conf) to `/etc/nginx/conf.d/default.conf` (`L3`) and static SPA assets (`index.html`, `styles.css`, `app.js`) to `/usr/share/nginx/html/` (`L4`); exposes port `80` (`L6`). |
| **`submission-review-service`** | [`submission-review-service/Dockerfile`](../submission-review-service/Dockerfile) (`L1–L31`) | `python:3.12-slim` (`L1`, `L12`) | Multi-stage build (`AS builder` `L1` -> runtime stage `L12`); `PYTHONDONTWRITEBYTECODE=1` & `PYTHONUNBUFFERED=1` (`L3–L4`, `L14–L15`); dependency layer caching via `COPY requirements.txt .` (`L8`), `pip install --no-cache-dir --prefix=/install` (`L9`), and `COPY --from=builder /install /usr/local` (`L19`) before `COPY --chown=appuser:appuser *.py ./` (`L25`); non-root `appuser` (`useradd --create-home --shell /usr/sbin/nologin appuser`, `USER appuser`, `L21–L27`); single-worker Uvicorn `--workers 1` on port `8001` (`L29`, `L31`). |
| **`catalog-service`** | [`catalog-service/Dockerfile`](../catalog-service/Dockerfile) (`L1–L31`) | `python:3.12-slim` (`L1`, `L12`) | Identical multi-stage `python:3.12-slim` build, `--no-cache-dir`, dependency layer caching, non-root `appuser` (`L21–L27`), and single-worker Uvicorn `--workers 1` on port `8002` (`L29`, `L31`). |
| **`document-service`** | [`document-service/Dockerfile`](../document-service/Dockerfile) (`L1–L31`) | `python:3.12-slim` (`L1`, `L12`) | Identical multi-stage `python:3.12-slim` build, `--no-cache-dir`, dependency layer caching, pre-creates and owns `/app/data/objects` as `appuser:appuser` (`L21–L23`) before switching to `USER appuser` (`L27`), and runs single-worker Uvicorn `--workers 1` on port `8003` (`L29`, `L31`). |
| **`postgres`** | [`compose.yaml`](../compose.yaml) (`L3`) | `postgres:16-alpine` (`L3`) | Lightweight Alpine PostgreSQL 16 image initialized via read-only bind mount of [`db/init.sql`](../db/init.sql) (`compose.yaml` `L18`). |

### 1.2 Recorded Before/After Measurements on Disk

Measured data recorded in [`evidence/logs/03_r6_docker_measurements.txt`](../evidence/logs/03_r6_docker_measurements.txt) (`L87–L122`) and [`evidence/logs/02_t2_containers_healthy.txt`](../evidence/logs/02_t2_containers_healthy.txt) (`L10–L16`):

- **Before/After Image-Size Comparison (`catalog-service`, [`03_r6_docker_measurements.txt`](../evidence/logs/03_r6_docker_measurements.txt) `L92–L106`):**
  - Unoptimized single-stage `python:3.12` (`examvault-catalog-service:unoptimized-full`): **`1.7GB`** (`docker images`, `L101`) / **`442,207,070` bytes** (`docker image inspect`, `L106`).
  - Optimized multi-stage `python:3.12-slim` (`examvault-catalog-service:latest`): **`221MB`** (`docker images`, `L102`, **87.0% disk reduction**) / **`53,893,147` bytes** (`docker image inspect`, `L105`, **87.8% content reduction**).
  - *Baseline scope note:* No separate pre-optimization before/after baseline is recorded in the repo individually for `frontend`, `submission-review-service`, or `document-service`.
- **All 5 Production Image Sizes on EC2 ([`03_r6_docker_measurements.txt`](../evidence/logs/03_r6_docker_measurements.txt) `L117–L122`):** `examvault-frontend` (`73.7MB`), `examvault-submission-review-service` (`221MB`), `examvault-catalog-service` (`221MB`), `examvault-document-service` (`202MB`), `postgres:16-alpine` (`435MB`).
- **Non-Root Runtime Verification ([`03_r6_docker_measurements.txt`](../evidence/logs/03_r6_docker_measurements.txt) `L87–L90`):** All three Python containers report `uid=1000(appuser) gid=1000(appuser) groups=1000(appuser)`.
- **Container Memory Footprint vs. `mem_limit` (`800 MiB` combined cap):**
  - Steady-state idle ([`03_r6_docker_measurements.txt`](../evidence/logs/03_r6_docker_measurements.txt) `L108–L114`): `frontend` `4.988MiB/64MiB`, `submission-review-service` `24.32MiB/160MiB`, `catalog-service` `26.45MiB/160MiB`, `postgres` `18.46MiB/256MiB`, `document-service` `18.05MiB/160MiB` (**`92.27 MiB`** total).
  - Active snapshot ([`02_t2_containers_healthy.txt`](../evidence/logs/02_t2_containers_healthy.txt) `L10–L16`): `frontend` `3.5MiB/64MiB`, `submission-review-service` `56.85MiB/160MiB`, `catalog-service` `59.13MiB/160MiB`, `postgres` `24.27MiB/256MiB`, `document-service` `38.6MiB/160MiB` (**`182.35 MiB`** total).
- **Evidence:** Running container status, ports, and `docker stats` are captured in [`evidence/screenshots/aws_07_t2_containers_healthy.png`](../evidence/screenshots/aws_07_t2_containers_healthy.png). For the `1.7GB -> 221MB` image-size comparison and `docker exec ... id` output (`03_r6_docker_measurements.txt`): **No screenshot in repo yet**.

---

## 2. `.dockerignore` & `.env.example`

### 2.1 `.dockerignore` Exclusions (All 4 Custom Build Contexts)
Identical 22-line `.dockerignore` files exist in [`frontend/.dockerignore`](../frontend/.dockerignore) (`L1–L22`), [`submission-review-service/.dockerignore`](../submission-review-service/.dockerignore) (`L1–L22`), [`catalog-service/.dockerignore`](../catalog-service/.dockerignore) (`L1–L22`), and [`document-service/.dockerignore`](../document-service/.dockerignore) (`L1–L22`), excluding:
- **Python bytecode & caches (`L1–L5`):** `__pycache__/`, `**/__pycache__/`, `*.pyc`, `*.pyo`, `*.pyd`.
- **Virtual environments (`L6–L7`):** `.venv/`, `venv/`.
- **Secrets & environment files (`L8–L9`):** `.env`, `.env.*`.
- **Git metadata (`L10–L11`):** `.git/`, `.gitignore`.
- **Local runtime object data (`L12`):** `data/`.
- **Test caches & test files (`L13–L16`):** `.pytest_cache/`, `tests/`, `test_*.py`, `*_test.py`.
- **Temporary, log, editor, OS & Dockerfile artifacts (`L17–L22`):** `*.tmp`, `*.log`, `*.swp`, `.DS_Store`, `Thumbs.db`, `Dockerfile*`.

### 2.2 `.env.example` Template Verification
- [`.env.example`](../.env.example) (`L1–L32`) contains **placeholders and non-sensitive defaults only** — zero real credentials:
  - `APP_PORT=8080` (`L2`), PostgreSQL/DB names, users, and hostnames (`postgres:5432`, `review_db`/`review_user`, `catalog_db`/`catalog_user`, `L5–L20`), internal service URLs (`http://document-service:8003`, `http://catalog-service:8002`, `L25–L26`), and `STORAGE_DIR=./data/objects` (`L32`).
  - All sensitive variables use explicit `CHANGE_ME_*` placeholders: `POSTGRES_PASSWORD` (`L6`), `REVIEW_DB_PASSWORD` (`L14`), `CATALOG_DB_PASSWORD` (`L21`), `INTERNAL_API_TOKEN` (`L24`), and `REVIEWER_PASSCODE` (`L29`).
- [`.gitignore`](../.gitignore) (`L1–L4`) ensures `.env` and `.env.*` remain untracked while keeping `.env.example` committed.
- **Evidence:** Verified directly in the tracked repo files above. **No screenshot in repo yet**.

---

## 3. Multi-Service Docker Compose Setup

Core orchestration lives in [`compose.yaml`](../compose.yaml) (`L1–L136`), paired with the AWS EBS bind-mount override [`compose.aws.yaml`](../compose.aws.yaml) (`L1–L10`), reverse-proxy rules in [`frontend/nginx.conf`](../frontend/nginx.conf) (`L1–L42`), and database role/schema isolation in [`db/init.sql`](../db/init.sql) (`L1–L138`).

### 3.1 Custom Bridge Networks, Routing, Unpublished Ports & Healthchecks

| Compose Feature | Exact Repo File & Lines | Implemented Configuration on Disk |
| :--- | :--- | :--- |
| **Custom Bridge Networks** | [`compose.yaml`](../compose.yaml) (`L128–L132`) | Two isolated bridge networks: `frontend-net` (`L129–L130`) and `backend-net` (`L131–L132`). |
| **Network Segmentation** | [`compose.yaml`](../compose.yaml) (`L19–L20`, `L38–L39`, `L65–L67`, `L97–L99`, `L119–L120`) | `frontend` attaches to `frontend-net` **only** (`L119–L120`); `catalog-service` (`L65–L67`) and `submission-review-service` (`L97–L99`) bridge `frontend-net` + `backend-net`; `document-service` (`L38–L39`) and `postgres` (`L19–L20`) attach to `backend-net` **only**. |
| **Internal Service Routing & `/internal/*` Guard** | [`frontend/nginx.conf`](../frontend/nginx.conf) (`L5–L41`)<br/>[`compose.yaml`](../compose.yaml) (`L53–L59`, `L81–L89`) | Nginx uses Docker DNS `resolver 127.0.0.11 valid=10s ipv6=off` (`L6`), enforces `client_max_body_size 20M` (`L5`), blocks `/internal/` with `403` (`L12–L14`), proxies `/api/submissions` -> `http://submission-review-service:8001` (`L17–L25`), proxies `/api/catalog` -> `http://catalog-service:8002` (`L28–L36`), and serves SPA fallback (`L39–L41`). Backend env vars wire `postgres:5432`, `http://document-service:8003`, and `http://catalog-service:8002`. |
| **Published vs. Unpublished Ports** | [`compose.yaml`](../compose.yaml) (`L112–L113`) | **Only `frontend`** defines a `ports:` block (`"${APP_PORT:-8080}:80"`, `L112–L113`). `postgres` (`L2–L26`), `document-service` (`L28–L45`), `catalog-service` (`L47–L73`), and `submission-review-service` (`L75–L105`) publish **no host ports** (`5432`, `8003`, `8002`, `8001` are internal-only). |
| **Container Healthchecks** | [`compose.yaml`](../compose.yaml) (`L21–L26`, `L40–L45`, `L68–L73`, `L100–L105`, `L121–L126`) | `postgres`: TCP `pg_isready -h 127.0.0.1` (`L21–L26`); `document-service`: Python `urllib` -> `:8003/health` (`L40–L45`); `catalog-service`: Python `urllib` -> `:8002/api/catalog/health` (`L68–L73`); `submission-review-service`: Python `urllib` -> `:8001/api/submissions/health` (`L100–L105`); `frontend`: `wget -q --spider http://127.0.0.1/` (`L121–L126`). |
| **Health-Gated Startup, Restarts & Memory Caps** | [`compose.yaml`](../compose.yaml) (`L4–L5`, `L31–L32`, `L50–L51`, `L60–L64`, `L78–L79`, `L90–L96`, `L110–L111`, `L114–L118`) | `restart: unless-stopped` on all 5 services; `depends_on` with `condition: service_healthy` chains (`postgres` + `document-service` -> `catalog-service` -> `submission-review-service` -> `frontend`); `mem_limit` caps: `postgres` `256m`, `document-service` `160m`, `catalog-service` `160m`, `submission-review-service` `160m`, `frontend` `64m` (`800m` total). |
| **PostgreSQL Role/DB Isolation** | [`db/init.sql`](../db/init.sql) (`L39–L45`, `L115–L138`) | Mounted at `/docker-entrypoint-initdb.d/01-init.sql:ro` (`compose.yaml` `L18`, `compose.aws.yaml` `L6`); isolates `review_user`/`review_db` and `catalog_user`/`catalog_db` via `REVOKE ALL ... FROM PUBLIC`. |

### 3.2 Exact On-Disk Location of `/mnt/examvault-pgdata` Mounts
- **Base [`compose.yaml`](../compose.yaml) (`L17`, `L37`, `L134–L136`):** Uses portable Docker **named volumes** (`postgres_data:/var/lib/postgresql/data` at `L17` and `document_data:/app/data/objects` at `L37`) for local Docker development. Base `compose.yaml` in this repository does **not** mount `/mnt/examvault-pgdata`.
- **AWS override [`compose.aws.yaml`](../compose.aws.yaml) (`L1–L10`):** Contains the tracked `/mnt/examvault-pgdata` EBS bind mounts:
  - `L5`: `/mnt/examvault-pgdata/pgdata:/var/lib/postgresql/data` (for `postgres`)
  - `L10`: `/mnt/examvault-pgdata/objects:/app/data/objects` (for `document-service`)
  - Invoked via `docker compose -f compose.yaml -f compose.aws.yaml up --build -d` (`compose.aws.yaml` `L1`, [`README.md`](../README.md) `L157`).
- **EC2 host transcript note:** [`evidence/logs/01_ebs_mount_and_docker_env.txt`](../evidence/logs/01_ebs_mount_and_docker_env.txt) (`L34–L36`) and [`evidence/screenshots/aws_06_ebs_and_docker_setup.png`](../evidence/screenshots/aws_06_ebs_and_docker_setup.png) show `grep -n '/mnt/examvault-pgdata' compose.yaml` matching lines `18` and `39` on the EC2 host copy (`~/examvault/compose.yaml`), reflecting the initial EC2 deployment before the AWS bind mounts were separated cleanly into [`compose.aws.yaml`](../compose.aws.yaml) in Git.

---

## 4. AWS Network & Compute Foundation

All network and compute resources below are documented from committed AWS Console screenshots (`aws_01`–`aws_04`), [`docs/architecture_diagram.mmd`](architecture_diagram.mmd), [`evidence/logs/01_ebs_mount_and_docker_env.txt`](../evidence/logs/01_ebs_mount_and_docker_env.txt), and [`evidence/logs/06_t6_network_security.txt`](../evidence/logs/06_t6_network_security.txt):

| Layer | Resource Name & ID | Configuration Recorded in Repo / Screenshots | Existing Evidence |
| :--- | :--- | :--- | :--- |
| **VPC** | `examvault-vpc` (`vpc-07d687d25097d9170`) | Account `645450316037`, Region `us-east-1`, IPv4 CIDR `10.0.0.0/16`, DNS hostnames & DNS resolution Enabled, Main route table `rtb-07abcd2220eaeb695`, Main NACL `acl-0f5a41b2151721b4b`, Default VPC: `No`. | [`aws_01_vpc_resource_map.png`](../evidence/screenshots/aws_01_vpc_resource_map.png) |
| **Public Subnet** | `examvault-subnet-public1-us-east-1a` (`subnet-04f3c7ccfe4b3cfd2`) | AZ `us-east-1a`, CIDR `10.0.1.0/24`; hosts `examvault-ec2`; associated with `examvault-rtb-public`. | [`aws_01_vpc_resource_map.png`](../evidence/screenshots/aws_01_vpc_resource_map.png), [`aws_02a_public_route_table.png`](../evidence/screenshots/aws_02a_public_route_table.png) |
| **Private Subnet** | `examvault-subnet-private1-us-east-1a` (`subnet-0d89d190af72dbdd7`) | AZ `us-east-1a`, CIDR `10.0.2.0/24`; reserved internal-tier subnet with no internet route and no NAT Gateway. | [`aws_01_vpc_resource_map.png`](../evidence/screenshots/aws_01_vpc_resource_map.png), [`aws_02b_private_route_table.png`](../evidence/screenshots/aws_02b_private_route_table.png) |
| **Internet Gateway** | `examvault-igw` (`igw-0bbae0c9dc76ecb65`) | Attached to `examvault-vpc`; routes internet traffic to 1 public subnet and 0 private subnets. | [`aws_01_vpc_resource_map.png`](../evidence/screenshots/aws_01_vpc_resource_map.png), [`aws_02a_public_route_table.png`](../evidence/screenshots/aws_02a_public_route_table.png) |
| **Public Route Table** | `examvault-rtb-public` (`rtb-0fb0d8e250a156665`) | Routes: `10.0.0.0/16 -> local` (Active) and `0.0.0.0/0 -> igw-0bbae0c9dc76ecb65` (Active); associated with `subnet-04f3c7ccfe4b3cfd2`. | [`aws_02a_public_route_table.png`](../evidence/screenshots/aws_02a_public_route_table.png) |
| **Private Route Table** | `examvault-rtb-private1-us-east-1a` (`rtb-0c604e7e5b56ac680`) | Route: `10.0.0.0/16 -> local` (Active) **only** — no `0.0.0.0/0` IGW or NAT route. | [`aws_02b_private_route_table.png`](../evidence/screenshots/aws_02b_private_route_table.png) |
| **Security Group** | `examvault-ec2-sg` (`sg-03874531fd5e462fe`) | VPC `vpc-07d687d25097d9170`; **2 inbound rules**: `sgr-04c3f988213a25608` (IPv4 HTTP `TCP 80`, `0.0.0.0/0`) and `sgr-0849fcb22728a258d` (IPv4 SSH `TCP 22`, `<OPERATOR_IP>/32`); 1 outbound rule; internal ports `5432` & `8001`–`8003` have no inbound rules. External PowerShell `Test-NetConnection` confirms `:80 -> True`, `:5432 -> False`, `:8002 -> False`. | [`aws_03_security_group_inbound.png`](../evidence/screenshots/aws_03_security_group_inbound.png), [`aws_11_t6_network_security.png`](../evidence/screenshots/aws_11_t6_network_security.png), [`06_t6_network_security.txt`](../evidence/logs/06_t6_network_security.txt) |
| **EC2 Instance** | `examvault-ec2` (`i-07b1500b8edda7c5a`) | `t3.micro` (`us-east-1a`), `Running` (`3/3 checks passed`), Ubuntu `26.04.1 LTS` (`ami-0bea84de378110048`, `Linux/7.0.0-1021-aws`, native Ubuntu `docker.io` `29.1.3` + `docker-compose-v2` `2.40.3` — not upstream `docker-ce`/`docker-compose-plugin`, Git `2.53.0`); Private IP `10.0.1.143` (`ip-10-0-1-143.ec2.internal`); Dynamic Public IPv4 rotation: `44.203.235.247` (`aws_04`, initial launch) -> `44.193.199.209` (`aws_06`, `aws_08`, `aws_11`, 2026-12-17 restart) -> `34.239.251.251` (`aws_15`, 2026-12-19 restart) -> `44.198.190.109` (`aws_14c`, 2026-12-19 restart); Elastic IP: none; IAM Role: `LabRole` (`LabInstanceProfile`); `IMDSv2: Required`. | [`aws_04_ec2_instance_details.png`](../evidence/screenshots/aws_04_ec2_instance_details.png), [`aws_06_ebs_and_docker_setup.png`](../evidence/screenshots/aws_06_ebs_and_docker_setup.png), [`01_ebs_mount_and_docker_env.txt`](../evidence/logs/01_ebs_mount_and_docker_env.txt) |

---

## 5. Persistent EBS Storage & Host Setup

Recorded verbatim in [`evidence/logs/01_ebs_mount_and_docker_env.txt`](../evidence/logs/01_ebs_mount_and_docker_env.txt) (`L2–L36`), [`evidence/logs/04_t3_ebs_persistence.txt`](../evidence/logs/04_t3_ebs_persistence.txt) (`L10–L22`), [`README.md`](../README.md) (`L131–L146`, `L195`), and [`docs/ExamVault_Technical_Report.md`](ExamVault_Technical_Report.md) (`L67`, `L86–L88`, `L217–L219`):

- **16 GiB Root EBS vs. 10 GiB Persistent Data EBS:**
  - **Root volume (`vol-01c5468d9d71c3f9d`):** `16 GiB gp3` (`3000 IOPS`, `125 MB/s`, `/dev/nvme0n1`; `14.9G` root `/` partition using `5.9G` / `41%` in `df -h`).
  - **Dedicated data volume (`examvault-pgdata-ebs`, `vol-093777f2fb4f5b5a4`):** `10 GiB gp3` (`3000 IOPS`, `125 MB/s`, AZ `us-east-1a`, State `In-use`, Status check `Okay`, attached to `i-07b1500b8edda7c5a` at `/dev/sdf` -> `/dev/nvme1n1`), formatted `ext4` and mounted at `/mnt/examvault-pgdata` (`9.8G` size, `73M` / `1%` used) holding:
    - `/mnt/examvault-pgdata/pgdata` (`PG_VERSION`, `base`, `global`, `pg_commit_ts`, `pg_dynshmem` — [`04_t3_ebs_persistence.txt`](../evidence/logs/04_t3_ebs_persistence.txt) `L10–L18`)
    - `/mnt/examvault-pgdata/objects` (`exams/` — [`04_t3_ebs_persistence.txt`](../evidence/logs/04_t3_ebs_persistence.txt) `L19–L22`)
- **Persistent `/etc/fstab` Mount (`UUID` + `nofail`, [`01_ebs_mount_and_docker_env.txt`](../evidence/logs/01_ebs_mount_and_docker_env.txt) `L19–L22`):**
  ```text
  UUID=a8240718-2fe5-448e-a51e-71ae86b68918 /mnt/examvault-pgdata ext4 defaults,nofail 0 2
  /swapfile none swap sw 0 0
  ```
- **`2.0 GiB` Swapfile ([`01_ebs_mount_and_docker_env.txt`](../evidence/logs/01_ebs_mount_and_docker_env.txt) `L24–L27`):** `free -h` confirms `Mem: 908Mi` (`356Mi` available) and `Swap: 2.0Gi` (`25Mi` used, `2.0Gi` free) backed by `/swapfile` in `/etc/fstab`.
- **`systemd` Boot-Order Dependency (`wait-ebs.conf`):** Documented in [`README.md`](../README.md) (`L142–L145`, `L195`) and [`docs/ExamVault_Technical_Report.md`](ExamVault_Technical_Report.md) (`L88`, `L217–L219`) — `/etc/systemd/system/docker.service.d/wait-ebs.conf` defines `[Unit]` / `RequiresMountsFor=/mnt/examvault-pgdata` (reloaded with `sudo systemctl daemon-reload`) so `docker.service` waits for `/mnt/examvault-pgdata` on EC2 restarts. **No screenshot in repo yet** showing the contents of `wait-ebs.conf` directly.

---

## 6. Vertical Slice Proof, Remaining Restrictions & Technical Risks

Per CSE363 Milestone B requirements (working multi-container vertical slice + remaining access restrictions and technical risks):

- **End-to-End Vertical Slice Verified on Disk:**
  - Synthetic test PDF: [`docs/samples/CSE363_Sample_Midterm_2026.pdf`](samples/CSE363_Sample_Midterm_2026.pdf).
  - Live EC2 vertical slice (upload -> passcode-gated moderation -> published catalog retrieval -> persistence across `docker compose down && up -d` and EC2 restart): [`evidence/screenshots/aws_08_t1_live_app_published.png`](../evidence/screenshots/aws_08_t1_live_app_published.png), [`evidence/screenshots/aws_09_t3_ebs_persistence.png`](../evidence/screenshots/aws_09_t3_ebs_persistence.png), and [`evidence/logs/04_t3_ebs_persistence.txt`](../evidence/logs/04_t3_ebs_persistence.txt) (`L24–L25` returning `{"items":[{"submission_id":1,"course_code":"CSE363",...}],"total":1}`).
  - *Local-only note:* **No screenshot in repo yet** for a separate `http://localhost:8080` local Docker Desktop browser run (all committed UI/API vertical-slice captures are from the deployed EC2 stack).
- **Access Restrictions & Technical Risks Recorded in Repo:**
  1. **AWS Academy Learner Lab IAM restriction:** Creating IAM users/roles/policies is denied (`iam:CreateUser -> AccessDenied` in [`evidence/logs/07_t6_iam_tests.txt`](../evidence/logs/07_t6_iam_tests.txt) `L20–L22`), requiring `LabInstanceProfile` (`LabRole`).
  2. **Dynamic EC2 Public IPv4 & HTTP-only port `80`:** Learner Lab 4-hour stops rotate the public IPv4 (`44.203.235.247` -> `44.193.199.209` -> `34.239.251.251` -> `44.198.190.109`, [`README.md`](../README.md) `L194`), and no Route 53 domain / ACM TLS certificate is available on a bare IP.
  3. **Operator `/32` SSH rule maintenance:** `examvault-ec2-sg` restricts `TCP 22` to a single `/32` IP (`aws_03_security_group_inbound.png`), requiring an SG update whenever the operator's ISP IP changes.
  4. **Single-EC2 / Single-AZ failure domain (`us-east-1a`):** Documented in [`docs/ExamVault_Technical_Report.md`](ExamVault_Technical_Report.md) (`L135`).
  5. **Ubuntu 26.04 `/tmp` `tmpfs` limit (~454 MiB on `t3.micro`):** Large installers must extract under `/var/tmp` ([`README.md`](../README.md) `L202–L203`).

---

## 7. Milestone B Evidence Index (Existing Repo Screenshots & Logs)

| Milestone B Item | Existing Repo File(s) & Lines | Existing Raw Log | Existing Screenshot in Repo |
| :--- | :--- | :--- | :--- |
| **4 Custom Dockerfiles & Optimizations** | [`frontend/Dockerfile`](../frontend/Dockerfile) (`L1–L8`), [`submission-review-service/Dockerfile`](../submission-review-service/Dockerfile) (`L1–L31`), [`catalog-service/Dockerfile`](../catalog-service/Dockerfile) (`L1–L31`), [`document-service/Dockerfile`](../document-service/Dockerfile) (`L1–L31`) | [`02_t2_containers_healthy.txt`](../evidence/logs/02_t2_containers_healthy.txt), [`03_r6_docker_measurements.txt`](../evidence/logs/03_r6_docker_measurements.txt) | [`aws_07_t2_containers_healthy.png`](../evidence/screenshots/aws_07_t2_containers_healthy.png) *(for image-size diff & `id`: No screenshot in repo yet)* |
| **`.dockerignore` & `.env.example`** | `*/.dockerignore` (`L1–L22` each), [`.env.example`](../.env.example) (`L1–L32`), [`.gitignore`](../.gitignore) (`L1–L4`) | *None (tracked files)* | No screenshot in repo yet |
| **Compose Stack, Networks, Routing & Healthchecks** | [`compose.yaml`](../compose.yaml) (`L1–L136`), [`compose.aws.yaml`](../compose.aws.yaml) (`L1–L10`), [`frontend/nginx.conf`](../frontend/nginx.conf) (`L1–L42`), [`db/init.sql`](../db/init.sql) (`L1–L138`) | [`02_t2_containers_healthy.txt`](../evidence/logs/02_t2_containers_healthy.txt), [`04_t3_ebs_persistence.txt`](../evidence/logs/04_t3_ebs_persistence.txt) | [`aws_07_t2_containers_healthy.png`](../evidence/screenshots/aws_07_t2_containers_healthy.png), [`aws_09_t3_ebs_persistence.png`](../evidence/screenshots/aws_09_t3_ebs_persistence.png) |
| **VPC, Subnets & Internet Gateway** | [`docs/architecture_diagram.mmd`](architecture_diagram.mmd) (`L7–L35`) | *None (AWS Console)* | [`aws_01_vpc_resource_map.png`](../evidence/screenshots/aws_01_vpc_resource_map.png) |
| **Public & Private Route Tables** | [`docs/architecture_diagram.mmd`](architecture_diagram.mmd) (`L14`, `L32`) | *None (AWS Console)* | [`aws_02a_public_route_table.png`](../evidence/screenshots/aws_02a_public_route_table.png), [`aws_02b_private_route_table.png`](../evidence/screenshots/aws_02b_private_route_table.png) |
| **Security Group & Network Boundary** | [`docs/architecture_diagram.mmd`](architecture_diagram.mmd) (`L15`) | [`06_t6_network_security.txt`](../evidence/logs/06_t6_network_security.txt) | [`aws_03_security_group_inbound.png`](../evidence/screenshots/aws_03_security_group_inbound.png), [`aws_11_t6_network_security.png`](../evidence/screenshots/aws_11_t6_network_security.png) |
| **EC2 Instance (`examvault-ec2`, `t3.micro`)** | [`docs/architecture_diagram.mmd`](architecture_diagram.mmd) (`L16`) | [`01_ebs_mount_and_docker_env.txt`](../evidence/logs/01_ebs_mount_and_docker_env.txt) | [`aws_04_ec2_instance_details.png`](../evidence/screenshots/aws_04_ec2_instance_details.png), [`aws_06_ebs_and_docker_setup.png`](../evidence/screenshots/aws_06_ebs_and_docker_setup.png) |
| **Persistent EBS (`10 GiB gp3`), `/etc/fstab` & `2.0 GiB` Swap** | [`compose.aws.yaml`](../compose.aws.yaml) (`L5`, `L10`), [`README.md`](../README.md) (`L131–L146`) | [`01_ebs_mount_and_docker_env.txt`](../evidence/logs/01_ebs_mount_and_docker_env.txt), [`04_t3_ebs_persistence.txt`](../evidence/logs/04_t3_ebs_persistence.txt) | [`aws_05_ebs_volume_attached.png`](../evidence/screenshots/aws_05_ebs_volume_attached.png), [`aws_06_ebs_and_docker_setup.png`](../evidence/screenshots/aws_06_ebs_and_docker_setup.png), [`aws_09_t3_ebs_persistence.png`](../evidence/screenshots/aws_09_t3_ebs_persistence.png) |
| **`systemd` EBS Mount Dependency (`wait-ebs.conf`)** | [`README.md`](../README.md) (`L142–L145`, `L195`), [`docs/ExamVault_Technical_Report.md`](ExamVault_Technical_Report.md) (`L88`, `L217–L219`) | *Documented in README/Report* | No screenshot in repo yet |
| **Vertical Slice (Published Exam Retrieval)** | [`docs/samples/CSE363_Sample_Midterm_2026.pdf`](samples/CSE363_Sample_Midterm_2026.pdf) | [`04_t3_ebs_persistence.txt`](../evidence/logs/04_t3_ebs_persistence.txt) (`L24–L25`) | [`aws_08_t1_live_app_published.png`](../evidence/screenshots/aws_08_t1_live_app_published.png) *(local `localhost:8080` run: No screenshot in repo yet)* |

### Embedded Existing Milestone B Visual Evidence

![VPC Resource Map — examvault-vpc](../evidence/screenshots/aws_01_vpc_resource_map.png)

![Public Route Table — examvault-rtb-public](../evidence/screenshots/aws_02a_public_route_table.png)

![Private Route Table — examvault-rtb-private1-us-east-1a](../evidence/screenshots/aws_02b_private_route_table.png)

![Security Group Inbound Rules — examvault-ec2-sg](../evidence/screenshots/aws_03_security_group_inbound.png)

![EC2 Instance Details — examvault-ec2](../evidence/screenshots/aws_04_ec2_instance_details.png)

![Attached EBS Data Volume — examvault-pgdata-ebs](../evidence/screenshots/aws_05_ebs_volume_attached.png)

![Host EBS Mount, fstab UUID, Swap & Docker Environment](../evidence/screenshots/aws_06_ebs_and_docker_setup.png)

![All 5 Compose Containers Healthy & RAM Stats](../evidence/screenshots/aws_07_t2_containers_healthy.png)

![Live Vertical Slice — Published Exam in Student Archive](../evidence/screenshots/aws_08_t1_live_app_published.png)

![EBS Persistence Across docker compose down && up -d](../evidence/screenshots/aws_09_t3_ebs_persistence.png)

![External Network Boundary Test — Port 80 Allowed, 5432 & 8002 Blocked](../evidence/screenshots/aws_11_t6_network_security.png)
