"""D7: independent re-derivation of every finding from the written files.

This module reads only what `make data` wrote (the six CSVs and agreements/*.md) and
applies the statement's matching and finding rules. It never sees the planner's intent;
`checks.py` compares its output with the answer key.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .common import CATEGORY_WORDS, MECHANIC_WORDS, load_templates, month_index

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
MONTH_RE = "|".join(MONTHS)
DATE_RE = re.compile(
    rf"(\d{{4}})-(\d{{2}})-(\d{{2}})|(\d{{1,2}}) ({MONTH_RE}) (\d{{4}})|({MONTH_RE}) (\d{{4}})"
)
CUE_RE = re.compile(r"\b(from|starts?|begins?|to|until|ends?|expires?)\b", re.I)
START_CUES = ("from", "start", "begin")
PCT_RE = re.compile(r"(\d+)\s*(?:%|percent|per cent)")
CODE_RE = re.compile(r"\b[A-Z]{3}\d{4}\b")
CLUSTER_RE = re.compile(r"\bR\d\d-[NSEWC]\d\b")
STORE_RE = re.compile(r"\bS\d{3}\b")
PRODUCT_RE = re.compile(r"\bP\d{3}\b")
RETAILER_ID_RE = re.compile(r"\bR\d\d\b")
REF_ID_RE = re.compile(r"(?<![A-Za-z0-9])[Aa]-?(\d{3})(?![A-Za-z0-9])")
REF_CODE_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{3})-?(\d{4})(?![A-Za-z0-9])")
MONEY_RES = [
    (re.compile(r"(\d+(?:\.\d+)?)\s*lakh", re.I), "lakh"),
    (re.compile(r"(?:₹|Rs\.?|INR)\s*([\d,]+)"), "sym"),
    (re.compile(r"(?<![\w.,-])(\d[\d,]{4,})(?![\w%])"), "bare"),
]
MONTH_LAST_DAY = {}


class ParseError(Exception):
    pass


@dataclass
class OTerms:
    stores: frozenset[str]
    start: int
    end: int
    fee: int
    thr: int


@dataclass
class OAgreement:
    aid: str
    retailer: str
    mechanic: str
    share: int | None
    code: str
    products: frozenset[str]
    orig: OTerms
    amendments: list[dict[str, object]] = field(default_factory=list)

    def eff(self) -> OTerms:
        t = {
            "stores": self.orig.stores,
            "start": self.orig.start,
            "end": self.orig.end,
            "fee": self.orig.fee,
            "thr": self.orig.thr,
        }
        for a in self.amendments:
            t.update(a)
        return OTerms(**t)  # type: ignore[arg-type]

    def terms(self, mode: str) -> OTerms:
        return self.eff() if mode == "eff" else self.orig


@dataclass
class World:
    retailers: dict[str, str]
    stores: dict[str, dict[str, str]]
    clusters: dict[str, frozenset[str]]
    products: dict[str, dict[str, str]]
    agreements: dict[str, OAgreement]
    visits: dict[tuple[str, int], list[dict[str, str]]]
    deductions: list[dict[str, str]]
    notes: dict[str, list[str]]


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def parse_dates(text: str) -> dict[str, int]:
    found: dict[str, int] = {}
    prev_end = 0
    for m in DATE_RE.finditer(text):
        window = text[prev_end : m.start()]
        cut = max(window.rfind(". "), window.rfind("\n"))
        window = window[cut + 1 :] if cut >= 0 else window
        cues = CUE_RE.findall(window)
        if not cues:
            raise ParseError(f"date without cue: {m.group(0)}")
        role = "start" if cues[-1].lower().startswith(START_CUES) else "end"
        if m.group(1):
            idx = month_index(_date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
        elif m.group(4):
            idx = month_index(
                _date(int(m.group(6)), MONTHS.index(m.group(5)) + 1, int(m.group(4)))
            )
        else:
            idx = month_index(_date(int(m.group(8)), MONTHS.index(m.group(7)) + 1, 1))
        if role in found:
            raise ParseError(f"two {role} dates")
        found[role] = idx
        prev_end = m.end()
    return found


def _date(y: int, mo: int, d: int):  # type: ignore[no-untyped-def]
    import datetime as dt

    return dt.date(y, mo, d)


def parse_fee(text: str) -> int | None:
    stripped = DATE_RE.sub(" ", text)
    stripped = REF_CODE_RE.sub(" ", stripped)
    values: list[int] = []
    for rx, kind in MONEY_RES:
        for m in rx.finditer(stripped):
            raw = m.group(1).replace(",", "").rstrip(".")
            if kind == "lakh":
                values.append(int(round(float(raw) * 100000)))
            else:
                values.append(int(float(raw)))
            stripped = (
                stripped[: m.start()]
                + " " * (m.end() - m.start())
                + stripped[m.end() :]
            )
    if not values:
        return None
    if len(set(values)) != 1 or len(values) != 1:
        raise ParseError(f"fee values {values}")
    return values[0]


def parse_percents(text: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for sent in sentences(text):
        for m in PCT_RE.finditer(sent):
            role = "share" if re.search(r"\bshare\b", sent, re.I) else "thr"
            if role in out:
                raise ParseError(f"two {role} values")
            out[role] = int(m.group(1))
    return out


def parse_stores(
    text: str, clusters: dict[str, frozenset[str]]
) -> frozenset[str] | None:
    cl = CLUSTER_RE.findall(text)
    ids = STORE_RE.findall(text)
    if cl and ids:
        raise ParseError("cluster and store list")
    if len(set(cl)) > 1:
        raise ParseError("two clusters")
    if cl:
        return clusters[cl[0]]
    if ids:
        return frozenset(ids)
    return None


def parse_mechanic(text: str) -> str:
    work = text
    found: list[str] = []
    words = [(w, m) for m, ws in MECHANIC_WORDS.items() for w in ws]
    for w, m in sorted(words, key=lambda x: -len(x[0])):
        rx = re.compile(rf"(?<![\w-]){re.escape(w)}(?![\w-])", re.I)
        for hit in rx.finditer(work):
            found.append(m)
            work = (
                work[: hit.start()]
                + " " * (hit.end() - hit.start())
                + work[hit.end() :]
            )
    if len(found) != 1:
        raise ParseError(f"mechanic mentions {found}")
    return found[0]


def parse_products(text: str, products: dict[str, dict[str, str]]) -> frozenset[str]:
    ids = PRODUCT_RE.findall(text)
    if ids:
        return frozenset(ids)
    brands = sorted({p["brand"] for p in products.values()}, key=lambda b: -len(b))
    hit = [b for b in brands if re.search(rf"\b{re.escape(b)}\b", text)]
    if len(hit) != 1:
        raise ParseError(f"brands {hit}")
    cats = [
        c
        for c, w in CATEGORY_WORDS.items()
        if re.search(rf"\b{re.escape(w)}\b", text, re.I)
    ]
    if len(cats) > 1:
        raise ParseError(f"categories {cats}")
    return frozenset(
        pid
        for pid, p in products.items()
        if p["brand"] == hit[0] and (not cats or p["category"] == cats[0])
    )


def strip_signed(text: str) -> str:
    lines = text.rstrip("\n").split("\n")
    if lines and lines[-1].startswith("Signed on "):
        lines = lines[:-1]
    return "\n".join(lines)


def parse_original(
    aid: str,
    text: str,
    retailers: dict[str, str],
    clusters: dict[str, frozenset[str]],
    products: dict[str, dict[str, str]],
) -> OAgreement:
    lines = text.split("\n")
    if lines[0] != f"# Promotion agreement {aid}":
        raise ParseError(f"{aid}: bad heading {lines[0]!r}")
    body = strip_signed("\n".join(lines[1:]))
    hits = {rid for rid, n in retailers.items() if n in body}
    hits |= {r for r in RETAILER_ID_RE.findall(body) if r in retailers}
    if len(hits) != 1:
        raise ParseError(f"{aid}: retailers {hits}")
    stores = parse_stores(body, clusters)
    dates = parse_dates(body)
    fee = parse_fee(body)
    pct = parse_percents(body)
    mech = parse_mechanic(body)
    codes = set(CODE_RE.findall(body))
    if stores is None or fee is None or "thr" not in pct or len(codes) != 1:
        raise ParseError(f"{aid}: missing term")
    if set(dates) != {"start", "end"}:
        raise ParseError(f"{aid}: dates {dates}")
    if (mech == "shelf_placement") != ("share" in pct):
        raise ParseError(f"{aid}: share/mechanic mismatch")
    return OAgreement(
        aid=aid,
        retailer=next(iter(hits)),
        mechanic=mech,
        share=pct.get("share"),
        code=next(iter(codes)),
        products=parse_products(body, products),
        orig=OTerms(stores, dates["start"], dates["end"], fee, pct["thr"]),
    )


def parse_amendment(
    aid: str,
    n: int,
    text: str,
    clusters: dict[str, frozenset[str]],
) -> dict[str, object]:
    lines = text.split("\n")
    if lines[0] != f"# Amendment {n} to {aid}":
        raise ParseError(f"{aid}_amend_{n}: bad heading {lines[0]!r}")
    body = strip_signed("\n".join(lines[1:]))
    body_no_id = re.sub(rf"\b{aid}\b", " ", body)
    out: dict[str, object] = {}
    out.update(parse_dates(body_no_id))
    fee = parse_fee(body_no_id)
    if fee is not None:
        out["fee"] = fee
    pct = parse_percents(body_no_id)
    if "share" in pct:
        raise ParseError("amendment states a share")
    if "thr" in pct:
        out["thr"] = pct["thr"]
    stores = parse_stores(body_no_id, clusters)
    if stores is not None:
        out["stores"] = stores
    if not out:
        raise ParseError(f"{aid}_amend_{n}: no term")
    return out


def load_world(data: Path) -> World:
    retailers = {r["retailer_id"]: r["name"] for r in read_csv(data / "retailers.csv")}
    store_rows = read_csv(data / "stores.csv")
    stores = {s["store_id"]: s for s in store_rows}
    cl: dict[str, set[str]] = {}
    for s in store_rows:
        cl.setdefault(s["cluster"], set()).add(s["store_id"])
    clusters = {k: frozenset(v) for k, v in cl.items()}
    products = {p["product_id"]: p for p in read_csv(data / "products.csv")}
    agreements: dict[str, OAgreement] = {}
    folder = data / "agreements"
    for path in sorted(folder.glob("A[0-9][0-9][0-9].md")):
        aid = path.stem
        ag = parse_original(
            aid, path.read_text(encoding="utf-8"), retailers, clusters, products
        )
        n = 1
        while (folder / f"{aid}_amend_{n}.md").exists():
            text = (folder / f"{aid}_amend_{n}.md").read_text(encoding="utf-8")
            ag.amendments.append(parse_amendment(aid, n, text, clusters))
            n += 1
        agreements[aid] = ag
    visits: dict[tuple[str, int], list[dict[str, str]]] = {}
    for v in read_csv(data / "visits.csv"):
        y, m, _d = v["date"].split("-")
        visits.setdefault(
            (v["store_id"], (int(y) - 2025) * 12 + int(m) - 12), []
        ).append(v)
    notes = load_templates("notes")
    return World(
        retailers=retailers,
        stores=stores,
        clusters=clusters,
        products=products,
        agreements=agreements,
        visits=visits,
        deductions=read_csv(data / "deductions.csv"),
        notes={
            k: [str(x).lower() for x in v]
            for k, v in notes.items()
            if isinstance(v, list)
        },
    )


# ---------------------------------------------------------------- rules


def is_override(w: World, mechanic: str, note: str) -> bool:
    note = note.lower()
    key = {"display": "override_display", "price_cut": "override_price"}.get(mechanic)
    return bool(key) and any(p in note for p in w.notes[key])  # type: ignore[index]


def shows(w: World, ag: OAgreement, v: dict[str, str]) -> bool:
    if ag.mechanic == "display":
        return v["display_present"] == "true" and not is_override(
            w, "display", v["rep_notes"]
        )
    if ag.mechanic == "price_cut":
        return v["promo_price_seen"] == "true" and not is_override(
            w, "price_cut", v["rep_notes"]
        )
    assert ag.share is not None
    return v["shelf_share_pct"] != "" and Decimal(v["shelf_share_pct"]) >= ag.share


def store_complies(w: World, ag: OAgreement, vs: list[dict[str, str]]) -> bool:
    k = len(vs)
    show = sum(1 for v in vs if shows(w, ag, v))
    oos = sum(1 for v in vs if v["out_of_stock"] == "true")
    return show * 2 > k and oos * 2 <= k


@dataclass
class AgCheck:
    aid: str
    n: int
    visited: int
    complying: int
    thr: int
    fee: int
    in_dates: bool
    missing_share_ok: bool
    contradict: bool
    has_amend: bool


@dataclass
class Result:
    deduction_id: str
    agreement_ids: list[str]
    finding: str
    reason: str
    disputable: Decimal
    tags: list[str]
    rules: set[int]
    checks: list[AgCheck]
    cited_ok: bool
    amount: Decimal
    fee_sum: int


def month_of(date: str) -> int:
    y, m, _d = date.split("-")
    return (int(y) - 2025) * 12 + int(m) - 12


def match(w: World, ded: dict[str, str], mode: str) -> tuple[list[str], str]:
    """The statement's matching rule. Returns (agreement ids, how)."""
    text = ded["reference_text"]
    ids = {f"A{m.group(1)}" for m in REF_ID_RE.finditer(text)}
    codes = {(m.group(1) + m.group(2)).upper() for m in REF_CODE_RE.finditer(text)}
    mine = {a.aid: a for a in w.agreements.values() if a.retailer == ded["retailer_id"]}
    named = sorted(aid for aid, a in mine.items() if aid in ids or a.code in codes)
    if named:
        return named, "named"
    if ids or codes:
        return [], "unknown"
    cited = set(ded["stores_cited"].split("|"))
    period = month_of(ded["period_start"])
    fit = [
        aid
        for aid, a in mine.items()
        if cited <= a.terms(mode).stores
        and a.terms(mode).start <= period <= a.terms(mode).end
    ]
    return sorted(fit), "fit"


def evaluate(w: World, mode: str = "eff") -> dict[str, Result]:
    matched: dict[str, list[str]] = {}
    for d in w.deductions:
        matched[d["deduction_id"]] = match(w, d, mode)[0]
    order = sorted(w.deductions, key=lambda d: (d["date"], d["deduction_id"]))
    seen: set[tuple[tuple[str, ...], str]] = set()
    dup: set[str] = set()
    for d in order:
        m = matched[d["deduction_id"]]
        if not m:
            continue
        key = (tuple(m), d["period_start"])
        if key in seen:
            dup.add(d["deduction_id"])
        seen.add(key)
    out: dict[str, Result] = {}
    for d in w.deductions:
        out[d["deduction_id"]] = judge(
            w, d, matched[d["deduction_id"]], d["deduction_id"] in dup, mode
        )
    return out


def judge(w: World, d: dict[str, str], m: list[str], is_dup: bool, mode: str) -> Result:
    amount = Decimal(d["amount"])
    period = month_of(d["period_start"])
    rules: set[int] = set()
    checks: list[AgCheck] = []
    cited = set(d["stores_cited"].split("|"))
    union: set[str] = set()
    fee_sum = 0
    if not m:
        return Result(
            d["deduction_id"],
            [],
            "no_agreement",
            "",
            Decimal("0.00"),
            [],
            {1},
            [],
            True,
            amount,
            0,
        )
    for aid in m:
        a = w.agreements[aid]
        t = a.terms(mode)
        union |= t.stores
        fee_sum += t.fee
        n = len(t.stores)
        vis = [(s, w.visits.get((s, period), [])) for s in sorted(t.stores)]
        visited = [(s, vs) for s, vs in vis if vs]
        comply = sum(1 for _s, vs in visited if store_complies(w, a, vs))
        contradict = False
        if a.mechanic in ("display", "price_cut"):
            field_ = (
                "display_present" if a.mechanic == "display" else "promo_price_seen"
            )
            contradict = any(
                v[field_] == "true" and is_override(w, a.mechanic, v["rep_notes"])
                for _s, vs in visited
                for v in vs
            )
        chk = AgCheck(
            aid=aid,
            n=n,
            visited=len(visited),
            complying=comply,
            thr=t.thr,
            fee=t.fee,
            in_dates=t.start <= period <= t.end,
            missing_share_ok=(n - len(visited)) * 4 >= n,
            contradict=contradict,
            has_amend=bool(a.amendments),
        )
        checks.append(chk)
    if is_dup:
        rules.add(2)
    if any(not c.in_dates for c in checks):
        rules.add(3)
    cited_ok = cited <= union
    if not cited_ok:
        rules.add(4)
    if any(c.visited * 2 < c.n for c in checks):
        rules.add(5)
    if any(c.visited == 0 or c.complying * 100 < c.thr * c.visited for c in checks):
        rules.add(6)
    if amount > fee_sum:
        rules.add(7)
    finding, reason, disp = "valid", "", Decimal("0.00")
    two = Decimal("0.01")
    if 2 in rules:
        finding, reason, disp = "invalid", "duplicate", amount
    elif 3 in rules:
        finding, reason, disp = "invalid", "outside_dates", amount
    elif 4 in rules:
        finding, reason, disp = "invalid", "wrong_stores", amount
    elif 5 in rules:
        finding = "insufficient_evidence"
    elif 6 in rules:
        finding, reason, disp = "invalid", "below_compliance", amount
    elif 7 in rules:
        finding, reason, disp = (
            "partial",
            "over_fee",
            (amount - fee_sum).quantize(two, ROUND_HALF_UP),
        )
    tags = []
    if reason == "duplicate":
        tags.append("duplicate")
    if len(m) == 2:
        tags.append("two_promotions")
    if any(c.missing_share_ok for c in checks):
        tags.append("missing_visits")
    if any(c.contradict for c in checks):
        tags.append("notes_contradict")
    if any(c.has_amend for c in checks):
        tags.append("amended")
    return Result(
        d["deduction_id"],
        m,
        finding,
        reason,
        disp.quantize(two),
        sorted(tags),
        rules,
        checks,
        cited_ok,
        amount,
        fee_sum,
    )
