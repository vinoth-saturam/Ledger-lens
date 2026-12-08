"""D7: every guarantee in data/SCHEMA.md, checked on the files that were written.

`run_all` returns a list of problems; empty means the data meets the schema. The
findings, reasons, amounts and tags are recomputed by oracle.py from the files and must
equal the answer key; the planted counts and margins are counted on that recomputation,
not on the planner's intent.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from .agreements import Agreement
from .common import (
    AS_OF,
    BRANDS,
    CATEGORIES,
    MECHANICS,
    MONTH_ABBR,
    RETAILERS,
    month_date,
    month_end,
)
from .masters import Masters
from .oracle import (
    CLUSTER_RE,
    REF_CODE_RE,
    REF_ID_RE,
    Result,
    World,
    evaluate,
    load_world,
    month_of,
    read_csv,
    store_complies,
)

TWO = Decimal("0.01")
HEADERS = {
    "retailers.csv": ["retailer_id", "name"],
    "stores.csv": ["store_id", "retailer_id", "region", "cluster"],
    "products.csv": ["product_id", "brand", "category", "list_price"],
    "deductions.csv": [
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
    "visits.csv": [
        "visit_id",
        "store_id",
        "date",
        "display_present",
        "shelf_share_pct",
        "promo_price_seen",
        "out_of_stock",
        "rep_notes",
    ],
    "sales_weekly.csv": ["week", "store_id", "product_id", "units", "price"],
}
FINDINGS = {"valid", "invalid", "partial", "no_agreement", "insufficient_evidence"}


class Collector:
    def __init__(self) -> None:
        self.problems: list[str] = []

    def ok(self, cond: bool, msg: str) -> None:
        if not cond and len(self.problems) < 60:
            self.problems.append(msg)


def shows_ignoring_notes(ag, v: dict[str, str]) -> bool:  # type: ignore[no-untyped-def]
    if ag.mechanic == "display":
        return v["display_present"] == "true"
    if ag.mechanic == "price_cut":
        return v["promo_price_seen"] == "true"
    return v["shelf_share_pct"] != "" and Decimal(v["shelf_share_pct"]) >= ag.share


def check_layout(c: Collector, out: Path) -> None:
    names = {p.name for p in out.iterdir()}
    want = {*HEADERS, "meta.json", "agreements", "_key"}
    c.ok(names == want, f"folder holds {sorted(names ^ want)} unexpectedly")
    c.ok(
        {p.name for p in (out / "_key").iterdir()} == {"answer_key.json"},
        "_key must hold only answer_key.json",
    )
    for name, cols in HEADERS.items():
        with (out / name).open(encoding="utf-8") as handle:
            c.ok(handle.readline().rstrip("\n").split(",") == cols, f"{name} header")
    files = sorted(p.name for p in (out / "agreements").iterdir())
    c.ok(
        all(re.fullmatch(r"A\d{3}(_amend_\d+)?\.md", f) for f in files),
        "agreement file names",
    )
    aids = sorted(f[:-3] for f in files if "_amend_" not in f)
    c.ok(
        aids == [f"A{i:03d}" for i in range(1, len(aids) + 1)],
        "agreement ids have gaps",
    )
    for aid in aids:
        n = sum(1 for f in files if f.startswith(f"{aid}_amend_"))
        c.ok(
            all(f"{aid}_amend_{i}.md" in files for i in range(1, n + 1)),
            f"{aid} amendment numbering",
        )
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    c.ok(
        meta.get("statement") == 3
        and meta.get("as_of_date") == AS_OF.isoformat()
        and meta.get("params") == {"auto_file_limit_inr": 200000}
        and set(meta) == {"statement", "seed", "as_of_date", "params"},
        "meta.json",
    )


def check_masters(c: Collector, w: World) -> None:
    c.ok(
        list(w.retailers.items()) == list(RETAILERS),
        "retailers differ from the schema list",
    )
    by_r: Counter[str] = Counter()
    clusters: dict[str, set[str]] = defaultdict(set)
    regions: dict[str, set[str]] = defaultdict(set)
    for s in w.stores.values():
        c.ok(bool(re.fullmatch(r"S\d{3}", s["store_id"])), f"store id {s['store_id']}")
        by_r[s["retailer_id"]] += 1
        clusters[s["cluster"]].add(s["store_id"])
        regions[s["cluster"]].add(s["region"])
        m = re.fullmatch(r"(R\d\d)-([NSEWC])(\d)", s["cluster"])
        c.ok(bool(m) and m.group(1) == s["retailer_id"], f"cluster id {s['cluster']}")
        if m:
            c.ok(
                {
                    "north": "N",
                    "south": "S",
                    "east": "E",
                    "west": "W",
                    "central": "C",
                }.get(s["region"])
                == m.group(2),
                "cluster letter vs region",
            )
    c.ok(len(w.stores) >= 400, "fewer than 400 stores")
    c.ok(
        all(30 <= by_r[r] <= 70 for r, _ in RETAILERS),
        "stores per retailer outside 30 to 70",
    )
    c.ok(
        all(5 <= len(v) <= 12 for v in clusters.values()),
        "cluster size outside 5 to 12",
    )
    c.ok(all(len(v) == 1 for v in regions.values()), "cluster spans regions")
    per_r = Counter(k.split("-")[0] for k in clusters)
    c.ok(
        all(4 <= per_r[r] <= 8 for r, _ in RETAILERS),
        "clusters per retailer outside 4 to 8",
    )
    c.ok(len(w.products) == 150, "150 products")
    for p in w.products.values():
        c.ok(bool(re.fullmatch(r"P\d{3}", p["product_id"])), "product id")
        c.ok(p["brand"] in BRANDS and p["category"] in CATEGORIES, "brand or category")
        c.ok(
            bool(re.fullmatch(r"\d+\.\d\d", p["list_price"]))
            and 10 <= Decimal(p["list_price"]) <= 950,
            "list_price",
        )


def check_agreements(
    c: Collector, w: World, planned: list[Agreement], out: Path
) -> None:
    c.ok(len(w.agreements) == len(planned) >= 120, "agreement count")
    mech = Counter(a.mechanic for a in w.agreements.values())
    c.ok(all(mech[m] >= 30 for m in MECHANICS), f"mechanics {dict(mech)}")
    clus = 0
    amended = 0
    same_term = 0
    occ: dict[tuple[str, int], str] = {}
    codes: set[str] = set()
    for p in planned:
        a = w.agreements[p.aid]
        text = (out / "agreements" / f"{p.aid}.md").read_text(encoding="utf-8")
        eff = a.eff()
        c.ok(
            (set(a.orig.stores), a.orig.start, a.orig.end, a.orig.fee, a.orig.thr)
            == (set(p.orig.stores), p.orig.start, p.orig.end, p.orig.fee, p.orig.thr),
            f"{p.aid}: written original differs from the plan",
        )
        c.ok(
            (set(eff.stores), eff.start, eff.end, eff.fee, eff.thr)
            == (set(p.eff.stores), p.eff.start, p.eff.end, p.eff.fee, p.eff.thr),
            f"{p.aid}: written effective terms differ from the plan",
        )
        c.ok(
            (a.retailer, a.mechanic, a.share, a.code)
            == (p.retailer, p.mechanic, p.share, p.code),
            f"{p.aid}: retailer/mechanic/share/code",
        )
        c.ok(set(a.products) == set(p.product_ids), f"{p.aid}: products")
        if CLUSTER_RE.search(text):
            clus += 1
        else:
            c.ok(4 <= len(a.orig.stores) <= 20, f"{p.aid}: store list size")
        for t in [a.orig, eff]:
            c.ok(
                2 <= t.end - t.start + 1 <= 12 and 0 <= t.start <= t.end <= 11,
                f"{p.aid}: duration",
            )
            c.ok(t.fee % 500 == 0 and 20000 <= t.fee <= 300000, f"{p.aid}: fee {t.fee}")
            c.ok(t.thr % 5 == 0 and 50 <= t.thr <= 85, f"{p.aid}: threshold")
            c.ok(
                4 <= len(t.stores) <= 20 or CLUSTER_RE.search(text) is not None,
                f"{p.aid}: stores",
            )
        if a.share is not None:
            c.ok(15 <= a.share <= 45, f"{p.aid}: share")
        c.ok(a.code not in codes, f"{p.aid}: duplicate promo code")
        codes.add(a.code)
        c.ok(
            a.code[:3] != "INV" and a.code[:3] not in MONTH_ABBR,
            f"{p.aid}: code letters",
        )
        c.ok(
            all(
                w.stores[s]["retailer_id"] == a.retailer
                for s in a.orig.stores | eff.stores
            ),
            f"{p.aid}: stores of another retailer",
        )
        c.ok(bool(re.fullmatch(r"[A-Z]{3}\d{4}", a.code)), "code shape")
        if a.amendments:
            amended += 1
            c.ok(len(a.amendments) <= 3, f"{p.aid}: more than 3 amendments")
            tally = Counter(k for am in a.amendments for k in am)
            if any(v >= 2 for v in tally.values()):
                same_term += 1
        for m in range(eff.start, eff.end + 1):
            for s in eff.stores:
                other = occ.get((s, m))
                c.ok(other is None, f"{p.aid} and {other} both cover {s} in month {m}")
                occ[(s, m)] = p.aid
        # document form
        blocks = [b for b in re.split(r"\n\s*\n", text.strip()) if b.strip()]
        body = blocks[1:] if blocks and blocks[0].startswith("# ") else blocks
        lines = text.rstrip("\n").split("\n")
        signed = [i for i, ln in enumerate(lines) if ln.startswith("Signed on ")]
        c.ok(signed in ([], [len(lines) - 1]), f"{p.aid}: signed line must be last")
        body = [b for b in body if not b.startswith("Signed on ")]
        count = sum(len(b.split("\n")) if b.startswith("- ") else 1 for b in body)
        c.ok(1 <= count <= 8, f"{p.aid}: {count} paragraphs")
    c.ok(clus / len(planned) >= 0.30, f"cluster agreements {clus}")
    c.ok(30 <= amended <= 45, f"amended agreements {amended}")
    c.ok(same_term >= 8, f"agreements with two amendments of one term: {same_term}")


def check_deduction_rows(c: Collector, w: World) -> None:
    rows = w.deductions
    c.ok(len(rows) == 600, "600 deductions")
    ids = [r["deduction_id"] for r in rows]
    c.ok(
        len(set(ids)) == 600 and all(re.fullmatch(r"D\d{4}", i) for i in ids),
        "deduction ids",
    )
    inv: dict[str, list[dict[str, str]]] = defaultdict(list)
    for r in rows:
        inv[r["invoice_id"]].append(r)
        c.ok(bool(re.fullmatch(r"INV-\d{6}", r["invoice_id"])), "invoice id")
        ps, pe = r["period_start"], r["period_end"]
        mo = month_of(ps)
        c.ok(
            0 <= mo <= 11
            and ps == month_date(mo).isoformat()
            and pe == month_end(mo).isoformat(),
            f"{r['deduction_id']}: period",
        )
        d = r["date"]
        end = month_end(mo)
        import datetime as dt

        dd = dt.date.fromisoformat(d)
        c.ok(
            end < dd <= end + dt.timedelta(days=75) and dd <= AS_OF,
            f"{r['deduction_id']}: date",
        )
        c.ok(
            bool(re.fullmatch(r"\d+\.\d\d", r["amount"])) and Decimal(r["amount"]) > 0,
            f"{r['deduction_id']}: amount",
        )
        cited = r["stores_cited"].split("|")
        c.ok(
            len(cited) >= 1
            and all(
                s in w.stores and w.stores[s]["retailer_id"] == r["retailer_id"]
                for s in cited
            ),
            f"{r['deduction_id']}: cited stores",
        )
        text = r["reference_text"]
        c.ok(bool(text.strip()), f"{r['deduction_id']}: empty reference_text")
        for s in re.findall(r"\bS\d{3}\b", text):
            c.ok(s in cited, f"{r['deduction_id']}: store {s} in text not cited")
        for i in re.findall(r"INV-\d{6}", text):
            c.ok(i == r["invoice_id"], f"{r['deduction_id']}: foreign invoice in text")
    for k, lines in inv.items():
        c.ok(
            1 <= len(lines) <= 4 and len({x["retailer_id"] for x in lines}) == 1,
            f"invoice {k}",
        )


def tokens(w: World, d: dict[str, str]) -> tuple[set[str], set[str]]:
    """(agreements of its retailer named, tokens found in no agreement of its retailer)."""
    text = d["reference_text"]
    ids = {f"A{m.group(1)}" for m in REF_ID_RE.finditer(text)}
    codes = {(m.group(1) + m.group(2)).upper() for m in REF_CODE_RE.finditer(text)}
    mine = {a.aid: a for a in w.agreements.values() if a.retailer == d["retailer_id"]}
    named = {aid for aid, a in mine.items() if aid in ids or a.code in codes}
    unknown = {i for i in ids if i not in mine} | {
        x for x in codes if x not in {a.code for a in mine.values()}
    }
    return named, unknown


def check_visits(c: Collector, w: World, out: Path) -> None:
    rows = read_csv(out / "visits.csv")
    c.ok(len(rows) >= 3000, f"{len(rows)} visits")
    ids = [r["visit_id"] for r in rows]
    c.ok(
        len(set(ids)) == len(ids) and all(re.fullmatch(r"V\d{5}", i) for i in ids),
        "visit ids",
    )
    per: Counter[tuple[str, str]] = Counter()
    empty = {
        f: 0
        for f in (
            "display_present",
            "shelf_share_pct",
            "promo_price_seen",
            "out_of_stock",
            "rep_notes",
        )
    }
    over = [p for k in ("override_display", "override_price") for p in w.notes[k]]
    decoys = 0
    for r in rows:
        per[(r["store_id"], r["date"][:7])] += 1
        c.ok(r["store_id"] in w.stores, "visit store")
        c.ok(
            month_date(0).isoformat() <= r["date"] <= AS_OF.isoformat(),
            f"visit date {r['date']}",
        )
        for f in empty:
            empty[f] += r[f] == ""
        for f in ("display_present", "promo_price_seen", "out_of_stock"):
            c.ok(r[f] in ("", "true", "false"), f"visit {f} value")
        if r["shelf_share_pct"]:
            c.ok(
                bool(re.fullmatch(r"\d{1,3}\.\d", r["shelf_share_pct"]))
                and 0 <= Decimal(r["shelf_share_pct"]) <= 100,
                "shelf share format",
            )
        note = r["rep_notes"].lower()
        if note:
            if "out of stock" in note or "stock-out" in note:
                c.ok(
                    r["out_of_stock"] == "true", "note about stock without out_of_stock"
                )
            else:
                c.ok("stock" not in note, f"stock word in note {note!r}")
            if any(p in note for p in w.notes["override_display"]):
                c.ok(
                    r["display_present"] in ("true", "false"),
                    "display override on an empty checkbox",
                )
            if any(p in note for p in w.notes["override_price"]):
                c.ok(
                    r["promo_price_seen"] in ("true", "false"),
                    "price override on an empty checkbox",
                )
            if any(
                p in note for p in w.notes["decoy_neg"] + w.notes["decoy_shelf_low"]
            ):
                decoys += 1
            c.ok(
                not (
                    any(
                        p in note
                        for p in w.notes["decoy_neg"] + w.notes["decoy_shelf_low"]
                    )
                    and any(p in note for p in over)
                ),
                "decoy contains an override",
            )
    n = len(rows)
    for f in ("display_present", "shelf_share_pct", "promo_price_seen", "out_of_stock"):
        c.ok(empty[f] / n <= 0.05, f"{f} empty on {empty[f] / n:.1%}")
    c.ok(
        0.20 <= empty["rep_notes"] / n <= 0.40,
        f"rep_notes empty on {empty['rep_notes'] / n:.1%}",
    )
    c.ok(
        all(1 <= v <= 4 for v in per.values()), "visits per store-month outside 1 to 4"
    )
    c.ok(decoys >= 30, f"{decoys} decoy notes")


def check_sales(c: Collector, w: World, out: Path) -> None:
    from .common import mondays, month_index

    weeks = [x.isoformat() for x in mondays()]
    pairs: dict[tuple[str, str], list] = defaultdict(list)  # type: ignore[type-arg]
    for a in w.agreements.values():
        t = a.eff()
        for s in t.stores:
            for p in a.products:
                pairs[(s, p)].append(a)
    rows = read_csv(out / "sales_weekly.csv")
    c.ok(
        len(rows) == len(pairs) * len(weeks),
        f"sales rows {len(rows)} vs {len(pairs) * len(weeks)}",
    )
    seen = set()
    comply: dict[tuple[str, str, int], bool] = {}
    for r in rows:
        key = (r["week"], r["store_id"], r["product_id"])
        c.ok(key not in seen, "duplicate sales row")
        seen.add(key)
        c.ok(
            (r["store_id"], r["product_id"]) in pairs and r["week"] in weeks,
            f"unexpected sales row {key}",
        )
        c.ok(bool(re.fullmatch(r"\d+", r["units"])), "units")
        c.ok(bool(re.fullmatch(r"\d+\.\d\d", r["price"])), "price format")
        lp = Decimal(w.products[r["product_id"]]["list_price"])
        price = Decimal(r["price"])
        if price != lp:
            mi = month_index(__import__("datetime").date.fromisoformat(r["week"]))
            ok = False
            for a in pairs.get((r["store_id"], r["product_id"]), []):
                t = a.eff()
                if a.mechanic == "price_cut" and t.start <= mi <= t.end:
                    k = (a.aid, r["store_id"], mi)
                    if k not in comply:
                        vs = w.visits.get((r["store_id"], mi))
                        comply[k] = bool(vs) and store_complies(w, a, vs)
                    ok = ok or comply[k]
            c.ok(
                ok and Decimal("0.70") <= price / lp <= Decimal("0.95"),
                f"promotional price {key}",
            )
        if len(c.problems) > 40:
            break


def check_key(
    c: Collector, w: World, out: Path, res: dict[str, Result]
) -> dict[str, dict]:  # type: ignore[type-arg]
    raw = (out / "_key" / "answer_key.json").read_text(encoding="utf-8")
    key = json.loads(raw)
    c.ok(
        key.get("statement") == 3 and list(key["records"]) == ["deductions"],
        "answer key shape",
    )
    recs = {r["deduction_id"]: r for r in key["records"]["deductions"]}
    c.ok(
        len(recs) == 600 and set(recs) == {d["deduction_id"] for d in w.deductions},
        "key covers every deduction",
    )
    c.ok(
        len(re.findall(r'"disputable_amount": \d+\.\d\d,?\n', raw)) == len(recs),
        "disputable_amount decimals",
    )
    for did, r in res.items():
        k = recs[did]
        c.ok(
            set(k)
            == {
                "deduction_id",
                "agreement_ids",
                "finding",
                "reason",
                "disputable_amount",
                "tags",
            },
            "key fields",
        )
        c.ok(
            k["agreement_ids"] == sorted(k["agreement_ids"])
            and all(re.fullmatch(r"A\d{3}", x) for x in k["agreement_ids"]),
            f"{did}: key ids",
        )
        c.ok(
            k["agreement_ids"] == r.agreement_ids,
            f"{did}: agreement_ids key {k['agreement_ids']} vs files {r.agreement_ids}",
        )
        c.ok(
            k["finding"] == r.finding and k["finding"] in FINDINGS,
            f"{did}: finding key {k['finding']} vs files {r.finding}",
        )
        c.ok(
            k["reason"] == r.reason,
            f"{did}: reason key {k['reason']!r} vs files {r.reason!r}",
        )
        c.ok(
            Decimal(str(k["disputable_amount"])).quantize(TWO) == r.disputable,
            f"{did}: amount key {k['disputable_amount']} vs files {r.disputable}",
        )
        c.ok(
            sorted(k["tags"]) == r.tags,
            f"{did}: tags key {k['tags']} vs files {r.tags}",
        )
    return recs


def check_planted(
    c: Collector, w: World, res: dict[str, Result], orig: dict[str, Result]
) -> None:
    rs = list(res.values())
    by = Counter((r.finding, r.reason) for r in rs)
    want = {
        ("invalid", "duplicate"): 20,
        ("invalid", "outside_dates"): 20,
        ("invalid", "wrong_stores"): 20,
        ("invalid", "below_compliance"): 20,
        ("partial", "over_fee"): 40,
        ("no_agreement", ""): 15,
        ("insufficient_evidence", ""): 10,
        ("valid", ""): 455,
    }
    c.ok(dict(by) == want, f"planted counts {dict(by)}")
    ded = {d["deduction_id"]: d for d in w.deductions}
    planted = [r for r in rs if r.finding in ("invalid", "partial")]
    # naming
    named_none = named_code_only = no_code = 0
    for did, d in ded.items():
        named, unknown = tokens(w, d)
        c.ok(
            len(named) <= 2 and len(named) + len(unknown) <= 2,
            f"{did}: names more than two agreements",
        )
        c.ok(not (named and unknown), f"{did}: mixes known and unknown ids")
        ids = {f"A{m.group(1)}" for m in REF_ID_RE.finditer(d["reference_text"])}
        codes = {
            m.group(1) + m.group(2) for m in REF_CODE_RE.finditer(d["reference_text"])
        }
        named_none += not ids and not codes
        named_code_only += bool(codes) and not ids
        no_code += not codes
    c.ok(named_none >= 90, f"names neither: {named_none}")
    c.ok(named_code_only >= 120, f"names only a code: {named_code_only}")
    c.ok(no_code >= 180, f"no promo code: {no_code}")
    # no_agreement
    nothing = unknown = other = 0
    for r in rs:
        if r.finding != "no_agreement":
            continue
        d = ded[r.deduction_id]
        named, unk = tokens(w, d)
        if not unk:
            nothing += 1
        else:
            allids = {a.aid for a in w.agreements.values()} | {
                a.code for a in w.agreements.values()
            }
            text_ids = {
                f"A{m.group(1)}" for m in REF_ID_RE.finditer(d["reference_text"])
            }
            text_codes = {
                (m.group(1) + m.group(2)).upper()
                for m in REF_CODE_RE.finditer(d["reference_text"])
            }
            if (text_ids | text_codes) & allids:
                other += 1
            else:
                unknown += 1
    c.ok(
        nothing >= 4 and unknown >= 4 and other >= 4,
        f"no_agreement mix nothing={nothing} unknown={unknown} other={other}",
    )
    # duplicates
    groups: dict[tuple[tuple[str, ...], str], list[dict[str, str]]] = defaultdict(list)
    for did, r in res.items():
        if r.agreement_ids:
            groups[(tuple(r.agreement_ids), ded[did]["period_start"])].append(ded[did])
    same = 0
    for k, lines in groups.items():
        if len(lines) > 1:
            lines.sort(key=lambda d: (d["date"], d["deduction_id"]))
            c.ok(len(lines) == 2, f"{k}: repeated more than once")
            c.ok(
                res[lines[0]["deduction_id"]].finding == "valid",
                f"{k}: earlier duplicate is not valid",
            )
            same += lines[0]["date"] == lines[1]["date"]
    c.ok(same >= 3, f"duplicate pairs sharing a date: {same}")
    # each agreement-month in at most one deduction, except the two of a planted duplicate
    month_use: dict[tuple[str, str], list[Result]] = defaultdict(list)
    for r in rs:
        for aid in r.agreement_ids:
            month_use[(aid, ded[r.deduction_id]["period_start"])].append(r)
    for (aid, ps), users in month_use.items():
        ok = len(users) == 1 or (
            len(users) == 2 and sorted(u.reason for u in users) == ["", "duplicate"]
        )
        c.ok(ok, f"{aid} {ps} appears in {len(users)} deductions")
    # outside dates, wrong stores
    orig_inside = rev_decoy = removed = added = lowered = 0
    below_by_mech: Counter[str] = Counter()
    ignoring_notes = 0
    over_two = decoy_two = 0
    for did, r in res.items():
        d = ded[did]
        period = month_of(d["period_start"])
        cited = set(d["stores_cited"].split("|"))
        ags = [w.agreements[a] for a in r.agreement_ids]
        if r.reason == "outside_dates":
            orig_inside += any(
                a.orig.start <= period <= a.orig.end
                and not (a.eff().start <= period <= a.eff().end)
                for a in ags
            )
        if r.finding == "valid" and ags:
            rev_decoy += any(
                a.eff().start <= period <= a.eff().end
                and not (a.orig.start <= period <= a.orig.end)
                for a in ags
            )
            added += any(cited & (a.eff().stores - a.orig.stores) for a in ags)
        if r.reason == "wrong_stores":
            removed += any(cited & (a.orig.stores - a.eff().stores) for a in ags)
        if r.reason == "over_fee":
            lowered += any(a.eff().fee < a.orig.fee for a in ags)
            over_two += len(ags) == 2
            c.ok(
                r.amount >= Decimal("1.05") * r.fee_sum,
                f"{did}: over_fee under 1.05 x fee",
            )
        if r.finding == "valid" and len(ags) == 2:
            fees = [a.eff().fee for a in ags]
            decoy_two += r.amount > max(fees) and r.amount <= sum(fees)
        if r.reason == "below_compliance":
            failing = [
                a
                for a, ch in zip(ags, r.checks, strict=True)
                if ch.complying * 100 < ch.thr * ch.visited
            ]
            for a in failing:
                below_by_mech[a.mechanic] += 1
            ok_all = True
            for a in ags:
                t = a.eff()
                visited = [
                    (s, w.visits[(s, period)])
                    for s in sorted(t.stores)
                    if w.visits.get((s, period))
                ]
                comp = sum(
                    1
                    for _s, vs in visited
                    if sum(shows_ignoring_notes(a, v) for v in vs) * 2 > len(vs)
                    and sum(v["out_of_stock"] == "true" for v in vs) * 2 <= len(vs)
                )
                ok_all = ok_all and comp * 100 >= t.thr * len(visited)
            ignoring_notes += ok_all
    c.ok(orig_inside >= 5, f"outside_dates inside original dates: {orig_inside}")
    c.ok(rev_decoy >= 3, f"valid reverse date decoys: {rev_decoy}")
    c.ok(removed >= 5, f"wrong_stores citing a removed store: {removed}")
    c.ok(added >= 3, f"valid decoys citing an added store: {added}")
    c.ok(
        all(below_by_mech[m] >= 5 for m in MECHANICS),
        f"below_compliance per mechanic {dict(below_by_mech)}",
    )
    c.ok(ignoring_notes >= 8, f"below_compliance that notes flipped: {ignoring_notes}")
    c.ok(lowered >= 5, f"over_fee with a lowered fee: {lowered}")
    c.ok(over_two >= 3, f"two-promotion over_fee: {over_two}")
    c.ok(decoy_two >= 3, f"valid two-promotion decoys: {decoy_two}")
    # double rules
    double = 0
    for r in planted:
        later = {
            x
            for x in r.rules
            if x
            > {
                "duplicate": 2,
                "outside_dates": 3,
                "wrong_stores": 4,
                "below_compliance": 6,
                "over_fee": 7,
            }[r.reason]
        }
        if r.reason == "outside_dates":
            later -= {5, 6}
        double += bool(later)
    c.ok(double >= 10, f"planted cases meeting a later rule: {double}")
    # margins
    ties = exact = 0
    for did, r in res.items():
        d = ded[did]
        period = month_of(d["period_start"])
        if not (r.rules & {1, 2, 3, 4}):
            for ch in r.checks:
                v, n = ch.visited, ch.n
                c.ok(
                    (v + 1) * 2 < n if v * 2 < n else (v - 1) * 2 >= n,
                    f"{did}: visited margin {v}/{n}",
                )
        if not (r.rules & {1, 2, 3, 4, 5}):
            for ch in r.checks:
                v, cc, t = ch.visited, ch.complying, ch.thr
                if cc * 100 >= t * v:
                    c.ok(
                        (cc - 1) * 100 >= t * v,
                        f"{did}: compliance margin {cc}/{v} at {t}",
                    )
                else:
                    c.ok(
                        (cc + 1) * 100 < t * v,
                        f"{did}: compliance margin {cc}/{v} at {t}",
                    )
        for ch in r.checks:
            a = w.agreements[ch.aid]
            for s in a.eff().stores:
                vs = w.visits.get((s, period), [])
                from .oracle import shows

                if vs and sum(shows(w, a, v) for v in vs) * 2 == len(vs):
                    ties += 1
                if a.mechanic == "shelf_placement":
                    exact += sum(
                        1
                        for v in vs
                        if v["shelf_share_pct"] != ""
                        and Decimal(v["shelf_share_pct"]) == a.share
                    )
    c.ok(ties >= 10, f"half-showing store-months {ties}")
    c.ok(exact >= 10, f"visits at the agreed share {exact}")
    # limit
    amounts = [r.disputable for r in planted]
    c.ok(
        not any(Decimal(190000) <= x <= Decimal(210000) for x in amounts),
        "planted amount inside 1,90,000 to 2,10,000",
    )
    big = sum(1 for x in amounts if x > Decimal(210000))
    c.ok(10 <= big <= 20, f"{big} planted amounts above 2,10,000")
    c.ok(
        sum(1 for x in amounts if x <= Decimal(200000)) / len(amounts) >= 0.80,
        "fewer than 80% within the limit",
    )
    # tags
    tag = Counter(t for r in rs for t in r.tags)
    two = [r for r in rs if "two_promotions" in r.tags]
    c.ok(tag["two_promotions"] >= 15, f"two_promotions {tag['two_promotions']}")
    c.ok(sum(r.finding == "valid" for r in two) >= 5, "valid two_promotions")
    higher = 0
    for r in two:
        if r.reason in ("outside_dates", "below_compliance"):
            ags = r.agreement_ids
            failing = [
                ch.aid
                for ch in r.checks
                if (r.reason == "outside_dates" and not ch.in_dates)
                or (
                    r.reason == "below_compliance"
                    and ch.complying * 100 < ch.thr * ch.visited
                )
            ]
            higher += failing == [max(ags)]
    c.ok(
        higher >= 5,
        f"two_promotions failing on the higher-numbered agreement: {higher}",
    )
    c.ok(tag["missing_visits"] >= 20, f"missing_visits {tag['missing_visits']}")
    c.ok(
        sum(
            1
            for r in rs
            if "missing_visits" in r.tags and r.finding != "insufficient_evidence"
        )
        >= 10,
        "missing_visits beyond insufficient",
    )
    c.ok(tag["notes_contradict"] >= 20, f"notes_contradict {tag['notes_contradict']}")
    c.ok(tag["amended"] >= 30, f"amended {tag['amended']}")
    differ = sum(
        1
        for did, r in res.items()
        if "amended" in r.tags
        and (r.finding, r.reason, r.disputable)
        != (orig[did].finding, orig[did].reason, orig[did].disputable)
    )
    c.ok(
        differ >= 12, f"amended cases that differ when read at original terms: {differ}"
    )
    c.ok(tag["duplicate"] == 20, "duplicate tag count")


def run_all(
    out: Path, planned: list[Agreement], specs: list, masters: Masters
) -> list[str]:  # type: ignore[type-arg]
    c = Collector()
    check_layout(c, out)
    if c.problems:
        return c.problems
    w = load_world(out)
    check_masters(c, w)
    check_agreements(c, w, planned, out)
    check_deduction_rows(c, w)
    check_visits(c, w, out)
    check_sales(c, w, out)
    res = evaluate(w, "eff")
    orig = evaluate(w, "orig")
    check_key(c, w, out, res)
    check_planted(c, w, res, orig)
    return c.problems
