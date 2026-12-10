#!/usr/bin/env bash
# One command: checks, plan, apply (builds the image in ACR), then a smoke test.
#   bash deploy/scripts/deploy.sh            plan and ask before applying
#   bash deploy/scripts/deploy.sh --yes      apply without asking
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
tf="$here/../terraform"
sub="${ARM_SUBSCRIPTION_ID:-c13edc96-9b36-40ad-b0f3-6111336ca4bd}"

command -v az >/dev/null || { echo "Install the Azure CLI first."; exit 1; }
command -v terraform >/dev/null || { echo "Install Terraform (>= 1.6) first."; exit 1; }
az account show >/dev/null 2>&1 || { echo "Run: az login"; exit 1; }
az account set --subscription "$sub"
[ -f "$tf/terraform.tfvars" ] || { echo "Create $tf/terraform.tfvars from terraform.tfvars.example (admin_email is required)."; exit 1; }

cd "$tf"
terraform init -input=false
terraform validate
terraform plan -input=false -out=tfplan

if [ "${1:-}" != "--yes" ]; then
    read -r -p "Apply this plan? [y/N] " answer
    [ "$answer" = "y" ] || { echo "Stopped. Nothing was changed."; exit 0; }
fi

terraform apply -input=false tfplan
rm -f tfplan
bash "$here/smoke_test.sh"
