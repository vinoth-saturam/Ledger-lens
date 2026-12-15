#!/usr/bin/env bash
# Go back to an image that is already in the registry. Nothing is rebuilt.
#   bash deploy/scripts/rollback.sh                 list the images, newest first
#   bash deploy/scripts/rollback.sh <tag>           deploy that image (asks first)
#   bash deploy/scripts/rollback.sh <tag> --yes     deploy without asking
# <tag> is either the source-hash tag (e.g. ac1802655fab) or git-<commit> (e.g. git-5965a68ab123).
# The next normal deploy.sh moves forward again to the current source.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
tf="$here/../terraform"
sub="${ARM_SUBSCRIPTION_ID:-c13edc96-9b36-40ad-b0f3-6111336ca4bd}"

az account show >/dev/null 2>&1 || { echo "Run: az login"; exit 1; }
az account set --subscription "$sub"
# Terraform reads var.subscription_id, not ARM_SUBSCRIPTION_ID: keep both on the same one.
export TF_VAR_subscription_id="$sub"
registry="$(terraform -chdir="$tf" output -raw registry_name)"
live="$(terraform -chdir="$tf" output -raw image | sed 's/.*://')"

if [ $# -eq 0 ]; then
    echo "Images in $registry (live now: $live)"
    az acr repository show-tags --name "$registry" --repository shelfguard \
        --orderby time_desc --detail \
        --query "[].{tag:name, pushed:createdTime}" -o table
    echo
    echo "Roll back with: bash deploy/scripts/rollback.sh <tag>"
    exit 0
fi

tag="$1"
az acr repository show-tags --name "$registry" --repository shelfguard -o tsv | grep -qx "$tag" \
    || { echo "No image tagged '$tag' in $registry. Run without arguments to list them."; exit 1; }
[ "$tag" != "$live" ] || { echo "'$tag' is already live."; exit 0; }

echo "Live: $live  ->  Roll back to: $tag"
if [ "${2:-}" != "--yes" ]; then
    read -r -p "Deploy this image? [y/N] " answer
    [ "$answer" = "y" ] || { echo "Stopped. Nothing was changed."; exit 0; }
fi

cd "$tf"
# The live commit label should say what is running, not the checkout we are standing in.
export TF_VAR_git_sha="rollback-$tag" TF_VAR_git_dirty=false
terraform apply -input=false -auto-approve -var "image_tag_override=$tag"
bash "$here/smoke_test.sh"
echo "Rolled back to $tag. Run deploy.sh later to deploy the current source again."
