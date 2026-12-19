variable "subscription_id" {
  description = "Azure Subscription ID (find via: az account show --query id -o tsv)."
  type        = string
}

variable "location" {
  description = "Azure region (default eastus for direct comparison with AWS us-east-1)."
  type        = string
  default     = "eastus"
}

variable "prefix" {
  description = "Lowercase alphanumeric resource prefix."
  type        = string
  default     = "examvault"
}

variable "vm_size" {
  description = "Azure VM size (Standard_B1s = 1 vCPU / 1 GiB RAM, closest match to AWS t3.micro)."
  type        = string
  default     = "Standard_B1s"
}

variable "admin_username" {
  description = "Linux SSH admin username on the Azure VM."
  type        = string
  default     = "azureuser"
}

variable "ssh_public_key_path" {
  description = "Path to SSH public key file (e.g., ~/.ssh/examvault_azure.pub)."
  type        = string
}

variable "my_ip_cidr" {
  description = "Operator public IPv4 CIDR allowed for SSH TCP 22 (e.g., 203.0.113.10/32)."
  type        = string
}

variable "data_disk_size_gb" {
  description = "Persistent Standard SSD managed data disk size in GiB mounted at /mnt/examvault-pgdata."
  type        = number
  default     = 8
}

variable "vnet_cidr" {
  description = "CIDR block for the ExamVault Azure VNet."
  type        = string
  default     = "10.20.0.0/16"
}

variable "public_subnet_cidr" {
  description = "CIDR block for the public subnet hosting the ExamVault VM."
  type        = string
  default     = "10.20.1.0/24"
}

variable "private_subnet_cidr" {
  description = "CIDR block for the reserved isolated private subnet (default outbound access disabled)."
  type        = string
  default     = "10.20.2.0/24"
}
