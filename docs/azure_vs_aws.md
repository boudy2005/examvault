# AWS vs. Microsoft Azure Engineering Comparison — ExamVault

This document compares deploying the identical containerized ExamVault stack (5 core microservices + `mcp-service` + Caddy HTTPS) on **AWS Academy Learner Lab (`us-east-1`)** versus **Microsoft Azure (`eastus`)**. Every claim is tagged `[Measured]`, `[Estimated]`, or `[Opinion]`.

---

## 1. Cloud Primitive & Security Mapping

| Capability | AWS (`us-east-1`, Learner Lab) | Azure (`eastus`, Terraform IaC) | Practical Difference |
| :--- | :--- | :--- | :--- |
| **Virtual Network** | Amazon VPC (`10.0.0.0/16`) | Azure Virtual Network (`10.20.0.0/16`) | Equivalent logical isolation; Azure groups all lifecycle resources in a **Resource Group** (`rg-examvault-*`) for single-unit teardown. |
| **Firewall** | Security Group (`examvault-ec2-sg`, allow-only stateful) | Network Security Group (`examvault-public-nsg`, priority-ordered explicit Allow/Deny rules + implicit `DenyAllInbound`) | Azure NSGs can attach at Subnet or NIC scope and support explicit `Deny` rules with numeric priorities (`100`, `110`, `120`). |
| **Private Subnet Isolation** | Separate Private Route Table (`10.0.0.0/16 -> local` only, no IGW, no NAT Gateway) | Private Subnet with `default_outbound_access_enabled = false` | Both prevent direct internet routing at `$0/mo` without a paid NAT Gateway (`~$32.85/mo`). |
| **Compute Host** | EC2 `t3.micro` (2 vCPU burstable, 1 GiB RAM) | `Standard_B1s` (1 vCPU burstable, 1 GiB RAM) | `[Estimated]` `t3.micro` gives 2 vCPUs at the same `~$7.59/mo` on-demand price; both need a 2 GiB swapfile for Docker builds on 1 GiB RAM. |
| **Persistent Block Storage** | Dedicated `10 GiB gp3` EBS (`vol-093777f2fb4f5b5a4`) | Dedicated `8 GiB StandardSSD_LRS` Managed Disk (`LUN 0`) | Both survive container recreation and host stop/deallocate; Azure uses stable `/dev/disk/azure/scsi1/lun0` symlinks instead of Nitro NVMe enumeration. |
| **Block Snapshots** | Amazon EBS Snapshot (`snap-*`, incremental S3-backed) | Azure Managed Disk Snapshot (`az snapshot create`) | Equivalent workflow; mounting a restored clone on the same Linux VM requires `mount -o ro,noload` on both clouds to avoid duplicate ext4 UUID errors. |
| **Private Versioned Object Storage** | Amazon S3 (`examvault-archive-*`) with 4 Block Public Access flags + Versioning | Azure Blob Storage (`stexamvault*`) with `allow_nested_items_to_be_public=false`, `shared_access_key_enabled=false`, + Versioning | Azure additionally lets us disable Storage Account Shared Keys completely at the platform level, forcing Entra ID RBAC everywhere. |
| **Temporary Delegated Download** | S3 SigV4 Presigned URL (`aws s3 presign`) | User-Delegation SAS (`az storage blob generate-sas --as-user --auth-mode login`) | Both avoid static keys; S3 presign signs a single HTTP verb (`GET` fails `curl -I`), whereas Azure User-Delegation SAS binds permissions (`r`) to Entra ID identity. |
| **VM Identity & Least Privilege** | Pre-existing `LabInstanceProfile` (`LabRole`) — broad lab role; custom IAM blocked (`AccessDenied`) | **System-Assigned Managed Identity** + custom RBAC (`Storage Blob Data Contributor` on 1 storage account ONLY) | `[Measured]` Azure allows true least-privilege RBAC even on student subscriptions (`az vm list` and `Owner` escalation denied), whereas Learner Lab blocks custom IAM roles. |
| **Instance Metadata Auth** | EC2 IMDSv2 (`PUT /latest/api/token` + `X-aws-ec2-metadata-token`) | Azure IMDS (`GET ...?api-version=...` with `Metadata: true`) | Both block SSRF without custom headers; AWS IMDSv2 uses a session token, Azure IMDS uses a mandatory static header. |
| **Public IP & Automatic HTTPS** | Dynamic IPv4 (rotates after every 4-hour Learner Lab stop); needs `*.sslip.io` + re-running `set_public_domain.sh` | **Static Standard Public IP** + free built-in DNS label (`*.eastus.cloudapp.azure.com`) | `[Opinion]` Azure is dramatically cleaner for Caddy + Let's Encrypt TLS and remote MCP clients because the HTTPS URL survives VM deallocate/start cycles unchanged. |

---

## 2. Cost & Operational Metrics (`us-east-1` vs. `eastus`)

| Metric | AWS (`us-east-1`) | Azure (`eastus`) | Evidence Type |
| :--- | :---: | :---: | :--- |
| **Compute (`730 h/mo`)** | `USD 7.59` (`t3.micro`) | `USD 7.59` (`Standard_B1s`) | `[Estimated]` |
| **Public IPv4 (`730 h/mo`)** | `USD 3.65` (dynamic while running) | `USD 3.65` (static Standard IP) | `[Estimated]` |
| **Root + Data Disks** | `USD 2.08` (`16 + 10 GiB gp3`) | `USD 3.00` (`30 + 8 GiB StandardSSD_LRS`) | `[Estimated]` |
| **Object Backup Storage** | `< USD 0.01` (S3 Standard) | `< USD 0.02` (Blob LRS) | `[Estimated]` |
| **Estimated Monthly Total** | **`~USD 13.34 / mo`** | **`~USD 14.26 / mo`** | `[Estimated]` |
| **Container RAM (Idle / Active)** | `92.3 MiB / 182.1 MiB` (5 core containers) | Pending live Azure capture (`evidence/bonus_azure/logs/measurements.txt`) | `[Measured]` (AWS) |
| **Provisioning Time** | Manual Console (~15–20 min) | Automated Terraform + `cloud-init` (target ~4–6 min) | `[Opinion]` / `[Estimated]` |
| **Median `/api/catalog/health` RTT** | From AWS logs / capture on live EC2 | Pending live Azure capture (20-run median `curl`) | Pending live run |

---

## 3. Operational Friction: What Was Easier vs. Harder

### Easier on Azure
- **Real least-privilege identity:** Terraform provisions a System-Assigned Managed Identity scoped exclusively to one Blob Storage account (`Storage Blob Data Contributor`) and disables shared account keys completely — impossible under AWS Academy Learner Lab's `iam:CreateRole` block.
- **Stable HTTPS URL for MCP:** Azure's built-in `domain_name_label` (`*.cloudapp.azure.com`) gives Caddy a free, stable, PSL-friendly domain for automatic Let's Encrypt TLS without `sslip.io` rate-limit risk or 4-hour IP rotation.
- **Guaranteed clean teardown:** Grouping every resource inside a single Resource Group makes `terraform destroy` and orphan verification trivial.

### Easier on AWS
- **Better CPU headroom at the same `$7.59/mo` price:** `t3.micro` provides 2 vCPUs vs. `Standard_B1s`'s 1 vCPU, making multi-container Docker builds noticeably faster.
- **Smaller Ubuntu root disk default:** AWS Ubuntu images run comfortably on an 8–16 GiB `gp3` root volume (`$0.64–$1.28/mo`), whereas standard Azure Ubuntu marketplace images require a 30 GiB OS disk (`$2.40/mo`).
- **Predictable student sandbox access:** AWS Academy Learner Lab works consistently in `us-east-1`, whereas Azure for Students subscriptions occasionally impose regional/SKU allow-list policies (`RequestDisallowedByAzure`).

---

## 4. Recommendation for ExamVault

- `[Opinion]` **For the course MVP under Learner Lab:** **AWS `t3.micro`** is slightly cheaper (`~$13.34/mo` vs `~$14.26/mo`) and builds Docker images faster thanks to 2 vCPUs.
- `[Opinion]` **For hosting a public HTTPS MCP server (Bonus 1) and production least-privilege security:** **Azure** wins cleanly because its static IP + free `*.cloudapp.azure.com` FQDN eliminates 4-hour Learner Lab URL breakage for AI clients (Gemini CLI), and its Managed Identity + disabled shared keys deliver verifiable least-privilege storage access out of the box.
- **Multi-Cloud Benefit:** Keeping `compose.yaml` cloud-agnostic and mounting persistent storage at the identical `/mnt/examvault-pgdata` path on both clouds proves genuine workload portability with only a 10-line override (`compose.aws.yaml` vs `compose.azure.yaml`).
