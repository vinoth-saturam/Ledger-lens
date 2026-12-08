"""parse_agreement_terms: read each agreement and amendment file into terms, with quotes.

Rules only, no model. A file the patterns cannot read completely goes to `unparsed`
with the reason; it is never half-read. Amendments state only what changed (None
elsewhere); consolidate_amendments puts the files together.
"""

from __future__ import annotations

import calendar
import datetime as dt
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult

Mechanic = Literal["display", "shelf_placement", "price_cut"]
TermName = Literal[
    "retailer_id",
    "stores",
    "cluster",
    "products",
    "mechanic",
    "start",
    "end",
    "monthly_fee",
    "threshold_pct",
    "shelf_share_pct",
    "promo_code",
]
ParsedBy = Literal["rules", "model"]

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
MECHANIC_WORDS: dict[str, list[str]] = {
    "display": ["display", "end-cap display", "gondola end", "floor stand"],
    "shelf_placement": ["shelf placement", "shelf space", "planogram share"],
    "price_cut": ["price cut", "temporary price reduction", "TPR", "promotional price"],
}
_MONTH_RE = "|".join(MONTHS)
DATE_RE = re.compile(
    rf"(\d{{4}})-(\d{{2}})-(\d{{2}})|(\d{{1,2}}) ({_MONTH_RE}) (\d{{4}})"
    rf"|({_MONTH_RE}) (\d{{4}})"
)
CUE_RE = re.compile(r"\b(from|starts?|begins?|to|until|ends?|expires?)\b", re.I)
START_CUES = ("from", "start", "begin")
PCT_RE = re.compile(r"(\d+)\s*(?:%|percent|per cent)")
CODE_RE = re.compile(r"\b[A-Z]{3}\d{4}\b")
REF_CODE_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{3})-?(\d{4})(?![A-Za-z0-9])")
CLUSTER_RE = re.compile(r"\bR\d\d-[NSEWC]\d\b")
STORE_RE = re.compile(r"\bS\d{3}\b")
PRODUCT_RE = re.compile(r"\bP\d{3}\b")
RETAILER_ID_RE = re.compile(r"\bR\d\d\b")
MONEY_RES = [
    (re.compile(r"(\d+(?:\.\d+)?)\s*lakh", re.I), True),
    (re.compile(r"(?:₹|Rs\.?|INR)\s*([\d,]+)"), False),
    (re.compile(r"(?<![\w.,-])(\d[\d,]{4,})(?![\w%])"), False),
]
BREAK_RE = re.compile(r"(?<!Rs\.)(?<=[.!?])\s+|\n+")
FILE_RE = re.compile(r"^(A\d{3})(?:_amend_(\d+))?$")


class AgreementFileTerms(BaseModel):
    """Terms stated in ONE file. For an amendment, None means "not changed here"."""

    file_id: str
    agreement_id: str
    amendment_no: int
    retailer_id: str | None = None
    stores: list[str] | None = None
    cluster: str | None = None
    products: list[str] | None = None
    mechanic: Mechanic | None = None
    start: dt.date | None = None
    end: dt.date | None = None
    monthly_fee: float | None = None
    threshold_pct: float | None = None
    shelf_share_pct: float | None = None
    promo_code: str | None = None
    quotes: dict[TermName, str] = Field(default_factory=dict)
    parsed_by: ParsedBy = "rules"
    needs_review: bool = False


class UnparsedFile(BaseModel):
    file_id: str
    agreement_id: str
    why: str


class ParseAgreementTermsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ParseAgreementTermsOutput(BaseModel):
    terms: list[AgreementFileTerms]
    unparsed: list[UnparsedFile]
    summary: str = ""


class ParseAgreementTermsSettings(BaseModel):
    folder: str = "agreements"


class ParseError(Exception):
    pass


def mask(text: str, rx: re.Pattern[str]) -> str:
    """Blank out matches with spaces, so positions in the text stay the same."""
    return rx.sub(lambda m: " " * len(m.group(0)), text)


def sentence_at(text: str, pos: int) -> str:
    start = 0
    for m in BREAK_RE.finditer(text):
        if m.end() <= pos:
            start = m.end()
        else:
            break
    m2 = BREAK_RE.search(text, pos)
    end = m2.start() if m2 else len(text)
    return text[start:end].strip()


def _month_edge(year: int, month: int, role: str) -> dt.date:
    day = 1 if role == "start" else calendar.monthrange(year, month)[1]
    return dt.date(year, month, day)


def parse_dates(text: str) -> dict[str, tuple[dt.date, str]]:
    found: dict[str, tuple[dt.date, str]] = {}
    prev_end = 0
    for m in DATE_RE.finditer(text):
        window = text[prev_end : m.start()]
        cut = max(window.rfind(". "), window.rfind("\n"))
        window = window[cut + 1 :] if cut >= 0 else window
        cues = CUE_RE.findall(window)
        if not cues:
            raise ParseError(f"date without a start or end cue: {m.group(0)}")
        role = "start" if cues[-1].lower().startswith(START_CUES) else "end"
        if m.group(1):
            year, month = int(m.group(1)), int(m.group(2))
        elif m.group(4):
            year, month = int(m.group(6)), MONTHS.index(m.group(5)) + 1
        else:
            year, month = int(m.group(8)), MONTHS.index(m.group(7)) + 1
        if role in found:
            raise ParseError(f"two {role} dates")
        found[role] = (_month_edge(year, month, role), sentence_at(text, m.start()))
        prev_end = m.end()
    return found


def parse_fee(text: str) -> tuple[float, str] | None:
    work = mask(mask(text, DATE_RE), REF_CODE_RE)
    values: list[tuple[float, int]] = []
    for rx, is_lakh in MONEY_RES:
        for m in rx.finditer(work):
            raw = m.group(1).replace(",", "").rstrip(".")
            values.append((float(raw) * (100000 if is_lakh else 1), m.start()))
            work = work[: m.start()] + " " * (m.end() - m.start()) + work[m.end() :]
    if not values:
        return None
    if len(values) != 1:
        raise ParseError(f"more than one money value: {[v for v, _ in values]}")
    return values[0][0], sentence_at(text, values[0][1])


def parse_percents(text: str) -> dict[str, tuple[float, str]]:
    out: dict[str, tuple[float, str]] = {}
    for m in PCT_RE.finditer(text):
        sentence = sentence_at(text, m.start())
        role = "share" if re.search(r"\bshare\b", sentence, re.I) else "thr"
        if role in out:
            raise ParseError(f"two {role} percentages")
        out[role] = (float(m.group(1)), sentence)
    return out


def parse_mechanic(text: str) -> tuple[Mechanic, str]:
    work = text
    found: list[tuple[Mechanic, int]] = []
    words = [(w, k) for k, ws in MECHANIC_WORDS.items() for w in ws]
    for word, kind in sorted(words, key=lambda x: -len(x[0])):
        rx = re.compile(rf"(?<![\w-]){re.escape(word)}(?![\w-])", re.I)
        for hit in rx.finditer(work):
            found.append((kind, hit.start()))  # type: ignore[arg-type]
            work = (
                work[: hit.start()]
                + " " * (hit.end() - hit.start())
                + work[hit.end() :]
            )
    if len(found) != 1:
        raise ParseError(f"mechanic words found: {[k for k, _ in found]}")
    return found[0][0], sentence_at(text, found[0][1])


def parse_products(
    text: str, products: list[dict[str, str]]
) -> tuple[list[str], str] | None:
    ids = sorted(set(PRODUCT_RE.findall(text)))
    if ids:
        return ids, sentence_at(text, PRODUCT_RE.search(text).start())  # type: ignore[union-attr]
    brands = sorted({p["brand"] for p in products}, key=lambda b: -len(b))
    hit = [b for b in brands if re.search(rf"\b{re.escape(b)}\b", text)]
    if len(hit) != 1:
        raise ParseError(f"brands found: {hit}")
    categories = sorted({p["category"] for p in products})
    cats = [
        c
        for c in categories
        if re.search(rf"\b{re.escape(c.replace('_', ' '))}\b", text, re.I)
    ]
    if len(cats) > 1:
        raise ParseError(f"categories found: {cats}")
    chosen = sorted(
        p["product_id"]
        for p in products
        if p["brand"] == hit[0] and (not cats or p["category"] == cats[0])
    )
    pos = re.search(rf"\b{re.escape(hit[0])}\b", text).start()  # type: ignore[union-attr]
    return chosen, sentence_at(text, pos)


def strip_signed(text: str) -> str:
    lines = text.rstrip("\n").split("\n")
    if lines and lines[-1].startswith("Signed on "):
        lines = lines[:-1]
    return "\n".join(lines)


def _scope(text: str) -> tuple[list[str] | None, str | None, str]:
    clusters = CLUSTER_RE.findall(text)
    stores = STORE_RE.findall(text)
    if clusters and stores:
        raise ParseError("both a cluster and store ids")
    if len(set(clusters)) > 1:
        raise ParseError("two clusters")
    if clusters:
        return None, clusters[0], sentence_at(text, CLUSTER_RE.search(text).start())  # type: ignore[union-attr]
    if stores:
        first = STORE_RE.search(text).start()  # type: ignore[union-attr]
        return sorted(set(stores)), None, sentence_at(text, first)
    return None, None, ""


def parse_original(
    file_id: str,
    body: str,
    retailers: dict[str, str],
    products: list[dict[str, str]],
) -> AgreementFileTerms:
    hits = {rid for rid, name in retailers.items() if name in body}
    hits |= {r for r in RETAILER_ID_RE.findall(body) if r in retailers}
    if len(hits) != 1:
        raise ParseError(f"retailers found: {sorted(hits)}")
    retailer = next(iter(hits))
    name = retailers[retailer]
    r_pos = body.find(name) if name in body else body.find(retailer)
    stores, cluster, scope_quote = _scope(body)
    dates = parse_dates(body)
    fee = parse_fee(body)
    pct = parse_percents(body)
    mechanic, mech_quote = parse_mechanic(body)
    codes = sorted(set(CODE_RE.findall(body)))
    prods = parse_products(body, products)
    if stores is None and cluster is None:
        raise ParseError("no stores or cluster")
    if fee is None or "thr" not in pct or len(codes) != 1 or prods is None:
        raise ParseError("a term is missing (fee, threshold, promo code or products)")
    if set(dates) != {"start", "end"}:
        raise ParseError(f"dates found: {sorted(dates)}")
    if (mechanic == "shelf_placement") != ("share" in pct):
        raise ParseError("shelf share and mechanic do not agree")
    quotes: dict[TermName, str] = {
        "retailer_id": sentence_at(body, max(r_pos, 0)),
        "mechanic": mech_quote,
        "start": dates["start"][1],
        "end": dates["end"][1],
        "monthly_fee": fee[1],
        "threshold_pct": pct["thr"][1],
        "promo_code": sentence_at(body, body.find(codes[0])),
        "products": prods[1],
        ("cluster" if cluster else "stores"): scope_quote,
    }
    if "share" in pct:
        quotes["shelf_share_pct"] = pct["share"][1]
    return AgreementFileTerms(
        file_id=file_id,
        agreement_id=file_id,
        amendment_no=0,
        retailer_id=retailer,
        stores=stores,
        cluster=cluster,
        products=prods[0],
        mechanic=mechanic,
        start=dates["start"][0],
        end=dates["end"][0],
        monthly_fee=fee[0],
        threshold_pct=pct["thr"][0],
        shelf_share_pct=pct["share"][0] if "share" in pct else None,
        promo_code=codes[0],
        quotes=quotes,
    )


def parse_amendment(
    file_id: str, agreement_id: str, number: int, body: str
) -> AgreementFileTerms:
    text = mask(body, re.compile(rf"\b{agreement_id}\b"))
    terms = AgreementFileTerms(
        file_id=file_id, agreement_id=agreement_id, amendment_no=number
    )
    for role, (value, quote) in parse_dates(text).items():
        if role == "start":
            terms.start = value
            terms.quotes["start"] = quote
        else:
            terms.end = value
            terms.quotes["end"] = quote
    fee = parse_fee(text)
    if fee is not None:
        terms.monthly_fee = fee[0]
        terms.quotes["monthly_fee"] = fee[1]
    pct = parse_percents(text)
    if "share" in pct:
        raise ParseError("an amendment states a shelf share")
    if "thr" in pct:
        terms.threshold_pct = pct["thr"][0]
        terms.quotes["threshold_pct"] = pct["thr"][1]
    stores, cluster, quote = _scope(text)
    if stores is not None:
        terms.stores = stores
        terms.quotes["stores"] = quote
    if cluster is not None:
        terms.cluster = cluster
        terms.quotes["cluster"] = quote
    if not terms.quotes:
        raise ParseError("no term found in the amendment")
    return terms


def parse_file(
    doc: dict[str, str],
    retailers: dict[str, str],
    products: list[dict[str, str]],
) -> AgreementFileTerms:
    m = FILE_RE.match(doc["id"])
    if not m:
        raise ParseError(f"unexpected file name {doc['id']}")
    agreement_id, number = m.group(1), int(m.group(2) or 0)
    lines = doc["text"].split("\n")
    heading = (
        f"# Promotion agreement {agreement_id}"
        if number == 0
        else f"# Amendment {number} to {agreement_id}"
    )
    if lines[0].strip() != heading:
        raise ParseError(f"heading is {lines[0].strip()!r}, expected {heading!r}")
    body = strip_signed("\n".join(lines[1:]))
    if number == 0:
        return parse_original(doc["id"], body, retailers, products)
    return parse_amendment(doc["id"], agreement_id, number, body)


class ParseAgreementTerms(Block[ParseAgreementTermsInput, ParseAgreementTermsOutput]):
    name = "parse_agreement_terms"
    input_model = ParseAgreementTermsInput
    output_model = ParseAgreementTermsOutput
    settings_model = ParseAgreementTermsSettings

    def run(
        self, inputs: ParseAgreementTermsInput, ctx: BlockContext
    ) -> BlockResult[ParseAgreementTermsOutput]:
        settings = ParseAgreementTermsSettings.model_validate(ctx.settings)
        retailers = {
            str(r["retailer_id"]): str(r["name"])
            for r in ctx.store.query("SELECT retailer_id, name FROM clean.retailers")
        }
        products = [
            {k: str(v) for k, v in r.items()}
            for r in ctx.store.query(
                "SELECT product_id, brand, category FROM clean.products"
            )
        ]
        terms: list[AgreementFileTerms] = []
        unparsed: list[UnparsedFile] = []
        for doc in ctx.store.documents(settings.folder):
            m = FILE_RE.match(doc["id"])
            agreement_id = m.group(1) if m else doc["id"]
            try:
                terms.append(parse_file(doc, retailers, products))
            except ParseError as problem:
                unparsed.append(
                    UnparsedFile(
                        file_id=doc["id"], agreement_id=agreement_id, why=str(problem)
                    )
                )
                ctx.decide(doc["id"], "unparsed", str(problem))
        summary = f"read {len(terms)} files, {len(unparsed)} could not be read"
        ctx.note(summary)
        return ctx.result(
            ParseAgreementTermsOutput(terms=terms, unparsed=unparsed, summary=summary)
        )
