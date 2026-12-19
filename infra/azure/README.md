# ExamVault Azure Infrastructure (Terraform)

Provisions the Azure second-cloud deployment for ExamVault with strict architectural parity against our AWS deployment:

- Resource Group (`rg-examvault-<suffix>`)
- Virtual Network (`10.20.0.0/16`) with Public Subnet (`10.20.1.0/24`) and Private Subnet (`10.20.2.0/24`, `default_outbound_access_enabled = false`)
- Network Security Group allowing `TCP 80`, `TCP 443`, and operator `/32` `TCP 22` only
- Static Standard Public IP with free stable DNS label (`*.cloudapp.azure.com`)
- Ubuntu 24.04 LTS VM (`Standard_B1s`) with System-Assigned Managed Identity and zero-secret `cloud-init`
- 8 GiB `StandardSSD_LRS` persistent Managed Data Disk (LUN 0 -> `/mnt/examvault-pgdata`)
- Private, versioned Azure Storage Account (`allow_nested_items_to_be_public = false`, `shared_access_key_enabled = false`) + `examvault-backups` container + scoped `Storage Blob Data Contributor` RBAC assignments

## Quick Commands

```bash
az login
az account list -o table

cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars (subscription_id, ssh_public_key_path, my_ip_cidr)

terraform init
terraform plan -out tfplan
terraform apply tfplan
```

> **Azure for Students note:** If `Standard_B1s` or `eastus` hits a regional quota or `RequestDisallowedByAzure` policy, switch `location` (e.g. `eastus2`, `centralus`, `westus2`, `westeurope`) or `vm_size` (`Standard_B1ms` / `Standard_B2ats_v2`) in `terraform.tfvars`.

## Teardown (Zero Recurring Cost)

```bash
terraform destroy
az group list -o table
```
