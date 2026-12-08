"""Hand-labelling helper: shows everything for one deduction on one screen.

It only LOOKS THINGS UP. It never decides the answer and never reads _key/.
You still write human_agreement_ids and human_contradict_visit_ids yourself.

    uv run python research/label_helper.py D0004
        the deduction, and every agreement (with amendments) that mentions one
        of its cited stores, one of their clusters, or a word from its reference

    uv run python research/label_helper.py D0004 A007
        the visits in the deduction's period month to A007's stores
        (stores listed in A007 or its amendments, and stores of a cluster it names)
"""

from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

DATA = Path("data/out")
MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]


def read_csv(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def agreement_files() -> dict[str, list[Path]]:
    """Agreement id -> [main file, amendment files...]."""
    files: dict[str, list[Path]] = {}
    for p in sorted((DATA / "agreements").glob("*.md")):
        base = re.split(r"_amend", p.stem, flags=re.I)[0]
        files.setdefault(base, []).append(p)
    for v in files.values():
        v.sort(key=lambda p: ("amend" in p.stem.lower(), p.stem))
    return files


def show_deduction(did: str) -> None:
    deductions = {r["deduction_id"]: r for r in read_csv("deductions.csv")}
    if did not in deductions:
        sys.exit(f"no deduction {did} in deductions.csv")
    d = deductions[did]
    stores = {r["store_id"]: r for r in read_csv("stores.csv")}
    retailers = {r["retailer_id"]: r["name"] for r in read_csv("retailers.csv")}
    cited = [s for s in d["stores_cited"].split("|") if s]
    clusters = sorted(
        {stores[s]["cluster"] for s in cited if s in stores and stores[s]["cluster"]}
    )

    print("=" * 78)
    print(f"DEDUCTION {did}")
    print(f"  retailer   : {d['retailer_id']} ({retailers.get(d['retailer_id'], '?')})")
    print(
        f"  period     : {d['period_start']} to {d['period_end']}   (month {d['period_start'][:7]})"
    )
    print(f"  amount     : {d['amount']}")
    print(f"  stores     : {', '.join(cited)}")
    print(f"  clusters   : {', '.join(clusters) or '-'}")
    print(f"  reference  : {d['reference_text']}")
    print("=" * 78)

    # Code-like words only: a few letters then digits ("ybn8468", "A-045", "Agmt 17").
    # Months, years, amounts, invoices, stores, clusters and the retailer are skipped.
    skip = {m.lower()[:3] for m in MONTHS} | {
        "inv",
        "invoice",
        "amount",
        "claim",
        "clm",
        "store",
        "stores",
        "ref",
    }
    known = {norm(x) for x in [*cited, *clusters, d["retailer_id"], d["invoice_id"]]}
    tokens = set()
    for m in re.finditer(
        r"([A-Za-z]{1,8})[\s\-_/#.]*(\d{2,6})(?!\d)", d["reference_text"]
    ):
        word, num = m.group(1).lower(), m.group(2)
        tok = norm(word + num)
        if word[:3] in skip or tok in known or norm(m.group(0)) in known:
            continue
        tokens.add(tok)
        tokens.add(word + str(int(num)))  # "agmt 17" vs "A017"
    rname = retailers.get(d["retailer_id"], "@@none@@")

    hits = 0
    for aid, paths in agreement_files().items():
        texts = [(p, p.read_text(encoding="utf-8")) for p in paths]
        why = []
        all_text = "\n".join(t for _, t in texts)
        own = (
            bool(
                re.search(
                    rf"(?<![A-Za-z0-9]){re.escape(d['retailer_id'])}(?![0-9])", all_text
                )
            )
            or rname in all_text
        )
        if tokens and any(
            tok in norm(all_text)
            or tok == norm(aid)
            or tok == norm(aid[0] + str(int(aid[1:])))
            if aid[1:].isdigit()
            else tok in norm(all_text)
            for tok in tokens
        ):
            why.append("has a code or id from the reference")
        if own and any(
            re.search(rf"(?<![A-Za-z0-9]){re.escape(s)}(?![0-9])", all_text)
            for s in cited
        ):
            why.append("same retailer, mentions a cited store")
        if own and any(c in all_text for c in clusters):
            why.append("same retailer, mentions a cluster of a cited store")
        if not why:
            continue
        hits += 1
        print(f"\n--- {aid}  ({'; '.join(sorted(set(why)))})")
        for p, t in texts:
            print(f"[{p.name}]")
            for line in t.strip().splitlines():
                if line.strip():
                    print("   " + line.strip())
    if not hits:
        print(
            "\nNo agreement mentions these stores, their clusters, or a word from the reference."
        )
    print(
        "\nYou decide: which agreement(s), if any? Check retailer, ALL cited stores, the month, amendments."
    )


def show_visits(did: str, aid: str) -> None:
    d = {r["deduction_id"]: r for r in read_csv("deductions.csv")}[did]
    month = d["period_start"][:7]
    paths = agreement_files().get(aid)
    if not paths:
        sys.exit(f"no agreement files for {aid}")
    text = "\n".join(p.read_text(encoding="utf-8") for p in paths)
    stores = read_csv("stores.csv")
    ids = {
        s["store_id"]
        for s in stores
        if re.search(rf"(?<![A-Za-z0-9]){re.escape(s['store_id'])}(?![0-9])", text)
    }
    clusters = {s["cluster"] for s in stores if s["cluster"] and s["cluster"] in text}
    ids |= {s["store_id"] for s in stores if s["cluster"] in clusters}
    print("=" * 78)
    print(
        f"VISITS in {month} to stores of {aid} (from {', '.join(p.name for p in paths)})"
    )
    print(f"  stores found in the text: {', '.join(sorted(ids)) or '-'}")
    if clusters:
        print(f"  clusters named: {', '.join(sorted(clusters))}")
    print("  If an amendment changed the stores, ignore stores it removed.")
    print("=" * 78)
    rows = [
        v
        for v in read_csv("visits.csv")
        if v["store_id"] in ids and v["date"].startswith(month)
    ]
    print(
        f"{'visit':8} {'store':6} {'date':10} {'display':8} {'price':6} {'shelf%':6} {'oos':5} note"
    )
    for v in sorted(rows, key=lambda v: (v["store_id"], v["date"])):
        print(
            f"{v['visit_id']:8} {v['store_id']:6} {v['date']:10} {v['display_present'] or '-':8} "
            f"{v['promo_price_seen'] or '-':6} {v['shelf_share_pct'] or '-':6} {v['out_of_stock'] or '-':5} "
            f"{v['rep_notes']}"
        )
    if not rows:
        print("(no visits)")
    print(
        "\nYou decide: which visits have the agreement's checkbox = true (display_present for display,"
        "\npromo_price_seen for price cut) but a note saying it was NOT there?"
    )


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(sys.argv) == 2:
        show_deduction(sys.argv[1])
    elif len(sys.argv) == 3:
        show_visits(sys.argv[1], sys.argv[2])
    else:
        sys.exit(__doc__)
