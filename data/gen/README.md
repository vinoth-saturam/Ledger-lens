# data/gen/

Helpers for `data/generate.py`. Not blocks: plain modules the generator imports. Never call a model here, and never import from `blocks/`.

| File | Task | What it does |
|---|---|---|
| `masters.py` | D1 | retailers, stores with clusters (unique across retailers), products |
| `agreements.py` | D2 | agreement terms and amendments as structured records; no two agreements cover the same store in the same month |
| `render.py` | D3 | agreement and amendment text from `data/templates/`; re-parse check that each file states its terms |
| `deductions.py` | D4 | 600 deductions, exact planted groups and tags, messy references (at least 30% with no promo code) |
| `visits.py` | D5 | at least 3,000 visits with controlled compliance, contradicting notes, missing visits |
| `sales.py` | D6 | weekly sales per store and product, with lift for compliant promotions |
| `oracle.py` | D7 | independent re-derivation of every finding from the generated files; must equal the answer key |
| `checks.py` | D7 | sizes, exact planted counts, non-planted rows need no action, documents differ by seed, runtime under 10 minutes |

See `docs/BUILD_PLAN.md` §8 and `data/SCHEMA.md`.
