#!/usr/bin/env bash
# Removes everything Terraform created. The resource group and the resources that were already
# there (Log Analytics, Application Insights, the Foundry account) are left alone.
set -euo pipefail
tf="$(cd "$(dirname "$0")/../terraform" && pwd)"
cd "$tf"
terraform plan -destroy -input=false
read -r -p "Destroy all of the above (database data is lost)? Type 'destroy': " answer
[ "$answer" = "destroy" ] || { echo "Stopped."; exit 0; }
terraform destroy -input=false -auto-approve
