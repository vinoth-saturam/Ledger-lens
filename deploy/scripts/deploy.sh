#!/usr/bin/env bash
# One command: checks, plan, apply (builds the image in ACR), then a smoke test.
#   bash deploy/scripts/deploy.sh                  plan and ask before applying
#   bash deploy/scripts/deploy.sh --yes            apply without asking
#   bash deploy/scripts/deploy.sh --require-clean  refuse to deploy uncommitted changes
#   bash deploy/scripts/deploy.sh --verify         after the smoke test, also run a dry-run test run
# Flags can be combined. The image is stamped with the git commit it is built from.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
tf="$here/../terraform"
repo="$(cd "$here/../.." && pwd)"
sub="${ARM_SUBSCRIPTION_ID:-c13edc96-9b36-40ad-b0f3-6111336ca4bd}"

yes=false; require_clean=false; verify=false
for arg in "$@"; do
    case "$arg" in
        --yes) yes=true ;;
        --require-clean) require_clean=true ;;
        --verify) verify=true ;;
        *) echo "Unknown option: $arg"; exit 1 ;;
    esac
done

command -v az >/dev/null || { echo "Install the Azure CLI first."; exit 1; }
command -v terraform >/dev/null || { echo "Install Terraform (>= 1.6) first."; exit 1; }
command -v git >/dev/null || { echo "Install git first."; exit 1; }
az account show >/dev/null 2>&1 || { echo "Run: az login"; exit 1; }
az account set --subscription "$sub"
# Terraform reads var.subscription_id, not ARM_SUBSCRIPTION_ID: keep both on the same one.
export TF_VAR_subscription_id="$sub"
[ -f "$tf/terraform.tfvars" ] || { echo "Create $tf/terraform.tfvars from terraform.tfvars.example (admin_email is required)."; exit 1; }

# Which commit is going out?
sha="$(git -C "$repo" rev-parse --short=12 HEAD)"
branch="$(git -C "$repo" rev-parse --abbrev-ref HEAD)"
dirty=false
[ -n "$(git -C "$repo" status --porcelain --untracked-files=no)" ] && dirty=true
echo "Deploying commit $sha on branch $branch (uncommitted changes: $dirty)"
if $dirty; then
    if $require_clean; then
        echo "Refusing: the working tree has uncommitted changes (--require-clean)."
        git -C "$repo" status --short --untracked-files=no | head -10
        exit 1
    fi
    echo "WARNING: the image will be marked ${sha}-dirty. It does not match any commit."
fi
final="$(git -C "$repo" rev-parse --short=12 'final^{commit}' 2>/dev/null || true)"
if [ -n "$final" ] && [ "$final" != "$sha" ]; then
    echo "Note: HEAD is not the 'final' tag ($final)."
fi
export TF_VAR_git_sha="$sha"
export TF_VAR_git_dirty="$dirty"

cd "$tf"
terraform init -input=false
terraform validate
terraform plan -input=false -out=tfplan

if ! $yes; then
    read -r -p "Apply this plan? [y/N] " answer
    [ "$answer" = "y" ] || { echo "Stopped. Nothing was changed."; rm -f tfplan; exit 0; }
fi

terraform apply -input=false tfplan
rm -f tfplan
if $verify; then
    bash "$here/smoke_test.sh" --run
else
    bash "$here/smoke_test.sh"
fi
