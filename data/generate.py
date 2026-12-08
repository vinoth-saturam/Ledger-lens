"""Statement 3 (CPG) data generator. Layout: data/SCHEMA.md. Helpers: data/gen/.

    make data SEED=42 OUT=data/out    runs: python data/generate.py --seed 42 --out data/out

Writes the six CSVs, agreements/*.md, meta.json and _key/answer_key.json. The same seed
gives the same files; no model is called. Every build attempt is verified against the
schema by gen/checks.py (which re-derives every finding from the written files); an
attempt that cannot meet it is dropped and the next one runs, up to MAX_ATTEMPTS.
"""

# ruff: noqa: E402
from __future__ import annotations

import argparse
import csv
import json
import random
import re
import shutil
import sys
import time
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gen import checks
from gen.agreements import GenError, build_agreements
from gen.common import (
    AS_OF,
    AUTO_FILE_LIMIT,
    RETAILERS,
    load_templates,
)
from gen.common import (
    month_index as month_idx,
)
from gen.deductions import (
    Planner,
    assign_ids_dates_invoices,
    assign_naming,
    reference_text,
)
from gen.masters import build_masters
from gen.oracle import ParseError, load_world
from gen.render import render_agreement, render_amendment
from gen.sales import build_sales
from gen.visits import noise_row, render_row

MAX_ATTEMPTS = 40


def write_csv(path: Path, header: list[str], rows: list[list[object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def build(seed: int, attempt: int, out: Path) -> list[str]:
    rng = random.Random(seed * 1000 + attempt)
    if out.exists():
        shutil.rmtree(out)
    (out / "agreements").mkdir(parents=True)
    (out / "_key").mkdir()
    masters = build_masters(rng)
    agreements = build_agreements(rng, masters)
    by_id = {a.aid: a for a in agreements}
    planner = Planner(rng, masters, agreements)
    specs = planner.plan()
    assign_naming(rng, specs)
    assign_ids_dates_invoices(rng, specs)
    used_codes = {a.code for a in agreements}
    for s in specs:
        s.text = reference_text(rng, s, by_id, masters, used_codes, len(agreements))

    # --- static tables
    write_csv(
        out / "retailers.csv", ["retailer_id", "name"], [list(r) for r in RETAILERS]
    )
    write_csv(
        out / "stores.csv",
        ["store_id", "retailer_id", "region", "cluster"],
        [[s.store_id, s.retailer_id, s.region, s.cluster] for s in masters.stores],
    )
    write_csv(
        out / "products.csv",
        ["product_id", "brand", "category", "list_price"],
        [
            [p.product_id, p.brand, p.category, f"{p.list_price:.2f}"]
            for p in masters.products
        ],
    )

    # --- agreements
    for a in agreements:
        (out / "agreements" / f"{a.aid}.md").write_text(
            render_agreement(rng, a), encoding="utf-8", newline="\n"
        )
        for n in range(1, len(a.amendments) + 1):
            (out / "agreements" / f"{a.aid}_amend_{n}.md").write_text(
                render_amendment(rng, a, n), encoding="utf-8", newline="\n"
            )

    # --- deductions
    ded_rows = []
    for s in specs:
        ps = month_start(s.month)
        ded_rows.append(
            [
                s.deduction_id,
                s.retailer,
                s.invoice_id,
                s.date.isoformat(),  # type: ignore[union-attr]
                ps.isoformat(),
                month_end_of(s.month).isoformat(),
                f"{s.amount:.2f}",
                "|".join(s.cited),
                s.text,
            ]
        )
    ded_rows.sort(key=lambda r: r[0])
    write_csv(
        out / "deductions.csv",
        [
            "deduction_id",
            "retailer_id",
            "invoice_id",
            "date",
            "period_start",
            "period_end",
            "amount",
            "stores_cited",
            "reference_text",
        ],
        ded_rows,
    )

    # --- visits
    pools = {
        k: [str(x) for x in v]
        for k, v in load_templates("notes").items()
        if isinstance(v, list)
    }
    rows = []
    protected: set[tuple[str, int]] = set()
    for (aid, _mo), vs in sorted(planner.visits.items()):
        for v in vs:
            rows.append(render_row(rng, pools, by_id[aid], v))
    for aid, mo in planner.used:
        for st in by_id[aid].eff.stores:
            protected.add((st, mo))
    all_stores = [s.store_id for s in masters.stores]
    noise = 0
    tries = 0
    while noise < 900 and tries < 20000:
        tries += 1
        st, mo = rng.choice(all_stores), rng.randrange(12)
        if (st, mo) in protected:
            continue
        protected.add((st, mo))
        for _ in range(rng.choices([1, 2, 3, 4], [30, 35, 22, 13])[0]):
            rows.append(noise_row(rng, pools, st, mo))
        noise += 1
    rng.shuffle(rows)
    rows.sort(key=lambda r: (r.date, r.store_id))
    ids = list(range(1, len(rows) + 1))
    rng.shuffle(ids)
    vis_rows = [
        [
            f"V{i:05d}",
            r.store_id,
            r.date.isoformat(),
            r.display_present,
            r.shelf_share_pct,
            r.promo_price_seen,
            r.out_of_stock,
            r.rep_notes,
        ]
        for i, r in zip(ids, rows, strict=True)
    ]
    vis_rows.sort(key=lambda r: str(r[0]))
    write_csv(
        out / "visits.csv",
        [
            "visit_id",
            "store_id",
            "date",
            "display_present",
            "shelf_share_pct",
            "promo_price_seen",
            "out_of_stock",
            "rep_notes",
        ],
        vis_rows,
    )
    (out / "meta.json").write_text(
        json.dumps(
            {
                "statement": 3,
                "seed": seed,
                "as_of_date": AS_OF.isoformat(),
                "params": {"auto_file_limit_inr": AUTO_FILE_LIMIT},
            }
        )
        + "\n",
        encoding="utf-8",
    )

    # --- parse back what was written, then sales (they depend on who complies)
    try:
        world = load_world(out)
    except ParseError as exc:
        return [f"agreement text does not state its terms: {exc}"]
    build_sales(rng, masters, agreements, world, out)

    # --- answer key from the plan
    rows_by_sm: dict[tuple[str, int], list] = {}  # type: ignore[type-arg]
    for r in rows:
        rows_by_sm.setdefault((r.store_id, month_idx(r.date)), []).append(r)
    pools_lower = {k: [x.lower() for x in v] for k, v in pools.items()}
    records = []
    for s in sorted(specs, key=lambda x: x.deduction_id):
        fee_sum = sum(by_id[a].eff.fee for a in s.aids)
        if s.finding == "invalid":
            disputable = s.amount
        elif s.finding == "partial":
            disputable = s.amount - fee_sum
        else:
            disputable = Decimal("0.00")
        records.append(
            {
                "deduction_id": s.deduction_id,
                "agreement_ids": sorted(s.aids),
                "finding": s.finding,
                "reason": s.reason,
                "disputable_amount": f"@@{disputable:.2f}@@",
                "tags": planned_tags(s, specs, by_id, rows_by_sm, pools_lower),
            }
        )
    key = {"statement": 3, "seed": seed, "records": {"deductions": records}}
    text = json.dumps(key, indent=1)
    text = re.sub(r'"@@(-?\d+\.\d\d)@@"', r"\1", text)
    (out / "_key" / "answer_key.json").write_text(text + "\n", encoding="utf-8")
    return checks.run_all(out, agreements, specs, masters)


def month_start(i: int):  # type: ignore[no-untyped-def]
    from gen.common import month_date

    return month_date(i)


def month_end_of(i: int):  # type: ignore[no-untyped-def]
    from gen.common import month_end

    return month_end(i)


def planned_tags(s, specs, by_id, rows_by_sm, pools) -> list[str]:  # type: ignore[no-untyped-def]
    tags = []
    if s.reason == "duplicate":
        tags.append("duplicate")
    if len(s.aids) == 2:
        tags.append("two_promotions")
    if any(by_id[a].amendments for a in s.aids):
        tags.append("amended")
    missing = contradict = False
    for aid in s.aids:
        a = by_id[aid]
        n = len(a.eff.stores)
        visited = 0
        for st in a.eff.stores:
            rows = rows_by_sm.get((st, s.month), [])
            visited += bool(rows)
            if a.mechanic == "display":
                key, cell = "override_display", "display_present"
            elif a.mechanic == "price_cut":
                key, cell = "override_price", "promo_price_seen"
            else:
                continue
            for r in rows:
                if getattr(r, cell) == "true" and any(
                    p in r.rep_notes.lower() for p in pools[key]
                ):
                    contradict = True
        if (n - visited) * 4 >= n:
            missing = True
    if missing:
        tags.append("missing_visits")
    if contradict:
        tags.append("notes_contradict")
    return sorted(tags)


def generate(seed: int, out: Path) -> None:
    started = time.time()
    problems: list[str] = []
    for attempt in range(MAX_ATTEMPTS):
        try:
            problems = build(seed, attempt, out)
        except GenError as exc:
            problems = [f"build: {exc}"]
        if not problems:
            print(
                f"seed {seed}: attempt {attempt + 1} passed the schema checks in {time.time() - started:.1f}s",
                file=sys.stderr,
            )
            return
        print(
            f"seed {seed}: attempt {attempt + 1} dropped: {problems[0]}",
            file=sys.stderr,
        )
    raise SystemExit(
        "could not build data that meets data/SCHEMA.md:\n" + "\n".join(problems[:20])
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=Path(__file__).parent / "out")
    args = parser.parse_args()
    generate(args.seed, args.out)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
