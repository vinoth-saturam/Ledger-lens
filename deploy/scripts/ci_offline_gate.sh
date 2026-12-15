#!/usr/bin/env bash
# The handbook's gate, offline (no model key), on a fresh seed:
#   make data  ->  make eval (five PASS lines)  ->  make demo (nothing in the outbox)
#   ->  make eval with no _key/ (results.json still written, scoring skipped)
# Used by bitbucket-pipelines.yml and .github/workflows; run it locally the same way:
#   bash deploy/scripts/ci_offline_gate.sh            (SEED=1001 by default)
# It writes only to a temporary folder and never touches research/scorecard.md.
set -euo pipefail
cd "$(dirname "$0")/../.."
seed="${SEED:-1001}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
export MODEL_PROVIDER=

outbox_files() { if [ -d outbox ]; then find outbox -type f | wc -l; else echo 0; fi; }

echo "== make data (seed $seed)"
uv run python data/generate.py --seed "$seed" --out "$work/data" >/dev/null

echo "== make eval"
uv run python -m research.eval --data-dir "$work/data" \
    --results-out "$work/results.json" --out "$work/scorecard.md" | tail -3
pass="$(grep -c '| PASS |' "$work/scorecard.md" || true)"
fail="$(grep -c '| FAIL |' "$work/scorecard.md" || true)"
echo "pass-test lines: $pass PASS, $fail FAIL"
[ "$pass" = "5" ] && [ "$fail" = "0" ] || { echo "FAIL: expected five PASS lines and no FAIL"; exit 1; }

echo "== make demo (a dry run: nothing may reach the outbox)"
before="$(outbox_files)"
uv run python -m usecase.run usecase/usecase.yaml --dry-run --data-dir "$work/data" | tee "$work/demo.log" | tail -3
grep -q "Run ok" "$work/demo.log" || { echo "FAIL: the demo run did not finish ok"; exit 1; }
[ "$(outbox_files)" = "$before" ] || { echo "FAIL: the dry run wrote to the outbox"; exit 1; }

echo "== make eval without _key/ (how the judges run it)"
rm -rf "$work/data/_key"
uv run python -m research.eval --data-dir "$work/data" \
    --results-out "$work/results_nokey.json" --out "$work/scorecard_nokey.md" >/dev/null
python3 - "$work/results_nokey.json" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
n = len(r["records"]["deductions"])
assert r["complete"] is True, "results.json is not complete"
assert n > 0, "no deductions in results.json"
print(f"results.json written without _key/: {n} deductions, complete")
PY
echo "All offline gate checks passed."
