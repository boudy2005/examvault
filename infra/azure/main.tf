# =============================================================================
# ExamVault — Azure Second Cloud Infrastructure (CSE363 Multi-Cloud Bonus)
#
# Architectural parity with AWS deployment:
#   AWS VPC / Subnets         <-> Azure VNet / Public + Isolated Private Subnets
#   AWS Security Group        <-> Azure Network Security Group (80, 443, /32 22)
#   AWS EC2 t3.micro          <-> Azure Standard_B1s VM (Ubuntu 24.04 LTS)
#   AWS EBS gp3               <-> Azure StandardSSD_LRS Managed Data Disk (LUN 0)
#   AWS S3 (BPA + Versioning) <-> Azure Blob Storage (No Public Access + Versioning)
#   AWS LabRole (IMDSv2)      <-> System-Assigned Managed Identity (Least-Privilege RBAC)
# =============================================================================

locals {
  common_tags = {
    Project     = "ExamVault"
    Course      = "CSE363"
    Environment = "azure-second-cloud"
    ManagedBy   = "Terraform"
  }
  clean_prefix = replace(lower(var.prefix), "/[^a-z0-9]/", "")
}

data "azurerm_client_config" "current" {}

resource "random_string" "suffix" {
  length  = 6
  lower   = true
  numeric = true
  upper   = false
  special = false
}

# -----------------------------------------------------------------------------
# 1. Resource Group (Logical isolation boundary for one-command teardown)
# -----------------------------------------------------------------------------
resource "azurerm_resource_group" "main" {
  name     = "rg-${var.prefix}-${random_string.suffix.result}"
  location = var.location
  tags     = local.common_tags
}

# -----------------------------------------------------------------------------
# 2. Virtual Network & Public / Private Subnets (AWS VPC + Subnets equivalent)
# -----------------------------------------------------------------------------
resource "azurerm_virtual_network" "main" {
  name                = "${var.prefix}-vnet"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  address_space       = [var.vnet_cidr]
  tags                = local.common_tags
}

resource "azurerm_subnet" "public" {
  name                 = "${var.prefix}-public-subnet"
  resource_group_name  = azurerm_resource_group.main.name
  virtual_network_name = azurerm_virtual_network.main.name
  address_prefixes     = [var.public_subnet_cidr]
}

# Azure equivalent of the AWS reserved Private Subnet (no IGW, no NAT Gateway):
# default_outbound_access_enabled = false disables implicit internet SNAT.
resource "azurerm_subnet" "private" {
  name                            = "${var.prefix}-private-subnet"
  resource_group_name             = azurerm_resource_group.main.name
  virtual_network_name            = azurerm_virtual_network.main.name
  address_prefixes                = [var.private_subnet_cidr]
  default_outbound_access_enabled = false
}

# -----------------------------------------------------------------------------
# 3. Network Security Group (AWS Security Group equivalent)
#    Allows TCP 80 (HTTP/ACME), TCP 443 (HTTPS + MCP), and restricted TCP 22.
#    Ports 5432 and 8001-8004 are blocked by Azure's implicit DenyAllInbound rule.
# -----------------------------------------------------------------------------
resource "azurerm_network_security_group" "public" {
  name                = "${var.prefix}-public-nsg"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.common_tags

  security_rule {
    name                       = "Allow-HTTP"
    priority                   = 100
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_range     = "80"
    source_address_prefix      = "*"
    destination_address_prefix = "*"
  }

  security_rule {
    name                       = "Allow-HTTPS"
    priority                   = 110
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_range     = "443"
    source_address_prefix      = "*"
    destination_address_prefix = "*"
  }

  security_rule {
    name                       = "Allow-SSH-Operator"
    priority                   = 120
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_range     = "22"
    source_address_prefix      = var.my_ip_cidr
    destination_address_prefix = "*"
  }
}

resource "azurerm_subnet_network_security_group_association" "public" {
  subnet_id                 = azurerm_subnet.public.id
  network_security_group_id = azurerm_network_security_group.public.id
}

# -----------------------------------------------------------------------------
# 4. Static Public IP with Free Azure DNS Label (*.cloudapp.azure.com) & NIC
#    Unlike Learner Lab's rotating IPv4, Azure provides a stable free FQDN
#    so Caddy obtains and renews a Let's Encrypt TLS certificate automatically.
# -----------------------------------------------------------------------------
resource "azurerm_public_ip" "vm" {
  name                = "${var.prefix}-pip"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  allocation_method   = "Static"
  sku                 = "Standard"
  domain_name_label   = "${local.clean_prefix}-${random_string.suffix.result}"
  tags                = local.common_tags
}

resource "azurerm_network_interface" "vm" {
  name                = "${var.prefix}-nic"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.common_tags

  ip_configuration {
    name                          = "primary"
    subnet_id                     = azurerm_subnet.public.id
    private_ip_address_allocation = "Dynamic"
    public_ip_address_id          = azurerm_public_ip.vm.id
  }
}

# -----------------------------------------------------------------------------
# 5. Compute VM (AWS EC2 t3.micro equivalent) + System-Assigned Managed Identity
# -----------------------------------------------------------------------------
resource "azurerm_linux_virtual_machine" "app" {
  name                            = "${var.prefix}-vm"
  location                        = azurerm_resource_group.main.location
  resource_group_name             = azurerm_resource_group.main.name
  size                            = var.vm_size
  admin_username                  = var.admin_username
  disable_password_authentication = true
  network_interface_ids           = [azurerm_network_interface.vm.id]
  tags                            = local.common_tags

  admin_ssh_key {
    username   = var.admin_username
    public_key = file(pathexpand(var.ssh_public_key_path))
  }

  os_disk {
    name                 = "${var.prefix}-osdisk"
    caching              = "ReadWrite"
    storage_account_type = "StandardSSD_LRS"
    disk_size_gb         = 30
  }

  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = "latest"
  }

  identity {
    type = "SystemAssigned"
  }

  boot_diagnostics {}

  # Zero secrets in custom_data (VM metadata is readable locally on the host).
  custom_data = base64encode(
    templatefile("${path.module}/cloud-init.yaml.tftpl", {
      admin_username = var.admin_username
    })
  )
}

# -----------------------------------------------------------------------------
# 6. Dedicated Persistent Managed Data Disk (AWS EBS gp3 equivalent)
#    Attached at LUN 0 and mounted at /mnt/examvault-pgdata by cloud-init.
# -----------------------------------------------------------------------------
resource "azurerm_managed_disk" "data" {
  name                 = "${var.prefix}-pgdata-disk"
  location             = azurerm_resource_group.main.location
  resource_group_name  = azurerm_resource_group.main.name
  storage_account_type = "StandardSSD_LRS"
  create_option        = "Empty"
  disk_size_gb         = var.data_disk_size_gb
  tags                 = local.common_tags
}

resource "azurerm_virtual_machine_data_disk_attachment" "data" {
  managed_disk_id    = azurerm_managed_disk.data.id
  virtual_machine_id = azurerm_linux_virtual_machine.app.id
  lun                = 0
  caching            = "None"
}

# -----------------------------------------------------------------------------
# 7. Private Versioned Azure Blob Storage (AWS S3 BPA + Versioning equivalent)
#    Public blob access and shared account keys are both strictly disabled;
#    access is granted exclusively via Entra ID RBAC (Managed Identity).
# -----------------------------------------------------------------------------
resource "azurerm_storage_account" "backups" {
  name                            = substr("st${local.clean_prefix}${random_string.suffix.result}", 0, 24)
  resource_group_name             = azurerm_resource_group.main.name
  location                        = azurerm_resource_group.main.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  account_kind                    = "StorageV2"
  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = false
  tags                            = local.common_tags

  blob_properties {
    versioning_enabled = true
    delete_retention_policy {
      days = 7
    }
  }
}

# Uses storage_account_id (ARM control plane) so creation succeeds with shared keys disabled.
resource "azurerm_storage_container" "backups" {
  name                  = "examvault-backups"
  storage_account_id    = azurerm_storage_account.backups.id
  container_access_type = "private"
}

# -----------------------------------------------------------------------------
# 8. Scoped Least-Privilege RBAC (Superior to Learner Lab's broad LabRole)
#    Grants ONLY Storage Blob Data Contributor on this single storage account.
# -----------------------------------------------------------------------------
resource "azurerm_role_assignment" "vm_blob_contributor" {
  scope                = azurerm_storage_account.backups.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_linux_virtual_machine.app.identity[0].principal_id
}

resource "azurerm_role_assignment" "operator_blob_contributor" {
  scope                = azurerm_storage_account.backups.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = data.azurerm_client_config.current.object_id
}
