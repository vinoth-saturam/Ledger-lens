#!/usr/bin/env bash
# Checks the deployment files without Azure access and without creating anything.
#   bash deploy/scripts/ci_deploy_files.sh
# Used by bitbucket-pipelines.yml and .github/workflows. Installs Terraform and shellcheck
# when they are missing (a CI image has neither).
set -euo pipefail
cd "$(dirname "$0")/../.."
tf_version="${TF_VERSION:-1.9.8}"

if ! command -v terraform >/dev/null; then
    echo "Installing Terraform $tf_version ..."
    python3 - "$tf_version" <<'PY'
import io, os, sys, urllib.request, zipfile
v = sys.argv[1]
url = f"https://releases.hashicorp.com/terraform/{v}/terraform_{v}_linux_amd64.zip"
data = urllib.request.urlopen(url, timeout=120).read()
zipfile.ZipFile(io.BytesIO(data)).extract("terraform", "/usr/local/bin")
os.chmod("/usr/local/bin/terraform", 0o755)
PY
fi

shellcheck_run() {
    if command -v shellcheck >/dev/null; then shellcheck "$@"
    elif command -v uvx >/dev/null; then uvx --from shellcheck-py shellcheck "$@"
    else pip install --quiet shellcheck-py && shellcheck "$@"; fi
}

echo "== Terraform format and validate"
terraform -chdir=deploy/terraform fmt -check -recursive
terraform -chdir=deploy/terraform init -backend=false -input=false >/dev/null
terraform -chdir=deploy/terraform validate

echo "== terraform.tfvars.example matches variables.tf"
python3 - <<'PY'
import re
tf = "deploy/terraform/"
declared = {}
for m in re.finditer(r'variable "(\w+)" \{(.*?)\n\}\n', open(tf + "variables.tf").read(), re.S):
    declared[m.group(1)] = "default" in m.group(2)
active, every = set(), set()
for line in open(tf + "terraform.tfvars.example"):
    m = re.match(r"^\s*(#\s*)?(\w+)\s*=", line)
    if m:
        every.add(m.group(2))
        if not m.group(1):
            active.add(m.group(2))
required = {k for k, has_default in declared.items() if not has_default}
problems = []
if every - set(declared):
    problems.append(f"example sets variables that do not exist: {sorted(every - set(declared))}")
if required - active:
    problems.append(f"required variables missing (uncommented) from the example: {sorted(required - active)}")
if problems:
    raise SystemExit("FAIL: " + "; ".join(problems))
print(f"ok: {len(declared)} variables, {len(required)} required, all in the example")
PY

echo "== .env.example holds no credentials"
python3 - <<'PY'
import re
bad = []
for n, line in enumerate(open(".env.example"), 1):
    m = re.match(r"^#?\s*([A-Z][A-Z0-9_]*)=(.*)$", line.rstrip("\n"))
    if not m:
        continue
    key, value = m.groups()
    if re.search(r"(KEY|PASSWORD|SECRET|TOKEN)$", key) and value.strip():
        bad.append(f"line {n}: {key} has a value")
    url = re.match(r"^\w+://[^:/@\s]+:([^@\s]+)@", value)
    if url and url.group(1) not in ("<password>", "password"):
        bad.append(f"line {n}: {key} has a password inside its URL")
if bad:
    raise SystemExit("FAIL: " + "; ".join(bad))
print("ok: no key, password, token or URL password has a value")
PY

echo "== Shell scripts"
for f in deploy/scripts/*.sh deploy/docker/entrypoint.sh; do bash -n "$f"; done
shellcheck_run deploy/scripts/*.sh deploy/docker/entrypoint.sh

echo "== Python helpers parse"
python3 - <<'PY'
import ast
for f in ("deploy/scripts/smoke_test.py", "deploy/docker/bootstrap_admin.py"):
    ast.parse(open(f).read(), f)
PY

echo "== .dockerignore is an allowlist (first rule is *)"
first="$(grep -vE '^[[:space:]]*(#|$)' .dockerignore | head -1)"
[ "$first" = "*" ] || { echo "FAIL: the first rule of .dockerignore must be '*', got '$first'"; exit 1; }

echo "== No state files, variable files, secrets or answer keys are tracked"
bad="$(git ls-files | grep -E '\.tfstate|\.tfvars$|(^|/)\.env$|(^|/)_key/|answer_key\.json$' || true)"
if [ -n "$bad" ]; then echo "FAIL: tracked files that must stay local:"; echo "$bad"; exit 1; fi
echo "All deployment file checks passed."
