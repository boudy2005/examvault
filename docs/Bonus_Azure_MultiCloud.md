# ExamVault Bonus 2 — Azure Second-Cloud Deployment

This bonus deploys the exact same containerized ExamVault stack (plus Caddy HTTPS and `mcp-service`) onto **Microsoft Azure (`eastus`)** using Terraform Infrastructure-as-Code, System-Assigned Managed Identity, and private versioned Azure Blob Storage, enabling a direct engineering comparison with AWS (`docs/azure_vs_aws.md`).

---

## 1. Azure Cloud Architecture

```mermaid
flowchart TB
    User["Students, Reviewers & AI Clients<br/>HTTPS :443 (*.cloudapp.azure.com)"]
    Admin["Operator Workstation<br/>SSH :22 (/32 IP) & Azure CLI"]

    subgraph RG["Azure Resource Group: rg-examvault-<suffix> (eastus)"]
        subgraph VNet["Virtual Network: examvault-vnet (10.20.0.0/16)"]
            subgraph PubSub["Public Subnet (10.20.1.0/24) + NSG (80, 443, /32 22 ONLY)"]
                PIP["Static Standard Public IP<br/>Free FQDN: examvault-<suffix>.eastus.cloudapp.azure.com"]
                subgraph VM["Azure VM: examvault-vm (Standard_B1s, Ubuntu 24.04 LTS, 2 GiB Swap)"]
                    Caddy["caddy (80/443 Auto TLS)"]
                    Nginx["frontend (nginx, frontend-net)"]
                    MCP["mcp-service (:8004, frontend-net ONLY)"]
                    Apps["submission-review (:8001) + catalog (:8002)"]
                    Data["postgres (:5432) + document-service (:8003)<br/>backend-net ONLY"]
                end
            end
            subgraph PrivSub["Private Subnet (10.20.2.0/24)"]
                NoOut["default_outbound_access_enabled = false<br/>Reserved Isolated Tier ($0 Idle Cost)"]
            end
        end

        Disk["Persistent Managed Data Disk<br/>8 GiB StandardSSD_LRS (LUN 0)<br/>ext4 mounted at /mnt/examvault-pgdata"]
        MI["System-Assigned Managed Identity<br/>RBAC: Storage Blob Data Contributor<br/>(Scoped ONLY to Storage Account)"]
        Blob["Private Versioned Blob Storage<br/>stexamvault<suffix> / examvault-backups<br/>Public Access: OFF | Shared Keys: OFF | Versioning: ON"]
    end

    User --> PIP --> Caddy --> Nginx
    Admin -->|"SSH :22"| PIP
    Nginx --> MCP
    Nginx --> Apps
    MCP --> Apps
    Apps --> Data
    Data ==> Disk
    VM -.-> MI
    VM -->|"az login --identity<br/>backup_to_azure_blob.sh"| Blob
```

*(Full combined Mermaid source: [`docs/bonus_architecture.mmd`](bonus_architecture.mmd))*

---

## 2. Provisioning with Terraform (`infra/azure/`)

### Prerequisites
- Azure CLI (`winget install -e --id Microsoft.AzureCLI`) signed in via `az login`
- Terraform `>= 1.5.0`
- An SSH keypair (`ssh-keygen -t ed25519 -f "$HOME\.ssh\examvault_azure" -N '""'`)

### Step 1 — Configure & Apply Terraform
```powershell
az login
az account list -o table
cd infra\azure
copy terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars: set subscription_id, ssh_public_key_path, and my_ip_cidr
# (Find public IP: (Invoke-RestMethod https://checkip.amazonaws.com).Trim() + "/32")

terraform init
terraform plan -out tfplan
terraform apply tfplan
```

> **Azure for Students note:** Some student subscriptions restrict specific regions or SKUs (`RequestDisallowedByAzure` / `SkuNotAvailable`). If `eastus` or `Standard_B1s` is blocked, update `location` (e.g. `eastus2`, `centralus`, `westus2`, `westeurope`) or `vm_size` (`Standard_B1ms`, `Standard_B2ats_v2`) in `terraform.tfvars` and re-plan.

### Step 2 — Ship Code & Start the 7-Container HTTPS + MCP Stack
Wait until `cloud-init` completes (`/var/log/examvault-cloud-init.done` exists on the VM):

```bash
# On workstation (packages current git HEAD cleanly without secrets)
git archive --format=tar.gz -o examvault-bonus.tar.gz HEAD
scp -i ~/.ssh/examvault_azure examvault-bonus.tar.gz azureuser@<VM_FQDN>:~/

# On Azure VM via SSH
ssh -i ~/.ssh/examvault_azure azureuser@<VM_FQDN>
until [ -f /var/log/examvault-cloud-init.done ]; do sleep 3; done
mkdir -p ~/examvault && tar -xzf ~/examvault-bonus.tar.gz -C ~/examvault
cd ~/examvault
cp .env.example .env && chmod 600 .env
# Edit .env with strong random passwords, INTERNAL_API_TOKEN, REVIEWER_PASSCODE, and MCP_TOKENS (>=24 chars each)
./scripts/set_public_domain.sh --domain <VM_FQDN>
docker compose -f compose.yaml -f compose.azure.yaml -f compose.https.yaml up -d --build
docker compose ps
```

### Step 3 — Run Azure Backups & Security Audits
```bash
# On Azure VM (uses System-Assigned Managed Identity — zero storage keys)
chmod +x scripts/*.sh
./scripts/backup_to_azure_blob.sh --account <STORAGE_ACCOUNT> --sas --redact-sas
./scripts/azure_identity_deny_test.sh --account <STORAGE_ACCOUNT>

# On operator workstation (Git Bash, after `az login`)
./scripts/azure_ops_check.sh --resource-group <RG_NAME> --storage-account <STORAGE_ACCOUNT>
```

---

## 3. Verification Summary (Z1–Z8 + M7)

Full command log and evidence slots live in [`docs/azure_test_evidence.md`](azure_test_evidence.md):

- **Z1:** Terraform `plan`/`apply` + Azure Portal resource group verification.
- **Z2:** All 7 containers `(healthy)`, live browser E2E at `https://<fqdn>`, valid Let's Encrypt cert, HTTP->HTTPS `308` redirect.
- **Z3:** Data + static FQDN persistence across `docker compose down && up` AND `az vm deallocate` -> `az vm start`.
- **Z4:** Private versioned Blob Storage: anonymous URL blocked, 2+ versions across separate dumps + `objects.tar.gz`, prior version recovery, User-Delegation SAS `200 OK`.
- **Z5:** Managed Disk snapshot -> temp disk restore -> LUN 1 `-o ro,noload` verification -> immediate temp disk cleanup.
- **Z6:** External `Test-NetConnection` (`443`/`80` True; `5432`/`8001`/`8002`/`8004` False) + effective routes + Private Subnet `defaultOutboundAccess=false`.
- **Z7:** `azure_identity_deny_test.sh` proves scoped Blob write passes while `az vm list`, `az storage account list`, and `Owner` role escalation fail (`AuthorizationFailed`).
- **Z8:** Outage simulation (`catalog-service` `502` -> recovery `200 OK`) and `caddy` restart preserving cached TLS certificate.
- **M7:** `scripts/mcp_smoke_test.py --url https://<fqdn>/mcp` + live Gemini CLI session against Azure HTTPS.

---

## 4. Estimated Cost (`eastus`, On-Demand, USD) & Zero-Cost Teardown

| Azure Resource | Spec | Monthly Estimate (`730 h`) | 7-Day Demo (`168 h`) |
| :--- | :--- | :---: | :---: |
| Linux VM (`examvault-vm`) | `Standard_B1s` (1 vCPU, 1 GiB) | `~$7.59` | `~$1.75` |
| Static Standard Public IP + DNS Label | 1 IPv4 + `*.cloudapp.azure.com` | `~$3.65` | `~$0.84` |
| OS Managed Disk | 30 GiB `StandardSSD_LRS` (`E4`) | `~$2.40` | `~$0.55` |
| Data Managed Disk (`/mnt/examvault-pgdata`) | 8 GiB `StandardSSD_LRS` (`E2`) | `~$0.60` | `~$0.14` |
| Blob Storage (`Standard LRS`, versioned) | `< 50 MiB` + `< 200` ops | `< $0.02` | `< $0.01` |
| VNet, Subnets, NSG, Managed Identity | 0 NAT Gateway, 0 Bastion | `$0.00` | `$0.00` |
| **Estimated Total** | **Full Azure Stack** | **`~$14.26 / mo`** | **`~$3.29 / wk`** |

**Pause Compute Between Demos (keeps data & static FQDN):**
```bash
az vm deallocate -g <RG_NAME> -n examvault-vm
```

**Full Zero-Cost Cleanup After Grading:**
```bash
terraform -chdir=infra/azure destroy
az group list -o table
```
