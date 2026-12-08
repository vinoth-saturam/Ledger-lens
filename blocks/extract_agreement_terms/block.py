"""extract_agreement_terms: the model reads the files the patterns could not.

For each unparsed file the model fills the same form the rules fill. The answer is
checked here (formats, known retailer and products, every quote found in the file) and
repaired up to `max_repairs` times. A file that still fails is kept as a placeholder
marked `needs_review`, so an unreadable amendment never silently leaves stale terms.
Without a model, every unparsed file is a placeholder.
"""

from __future__ import annotations

import calendar
import datetime as dt
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult
from contract.model import Message, Model, ModelError, ModelOutputError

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
FILE_RE = re.compile(r"^(A\d{3})(?:_amend_(\d+))?$")
STORE_RE = re.compile(r"^S\d{3}$")
PRODUCT_RE = re.compile(r"^P\d{3}$")
CLUSTER_RE = re.compile(r"^R\d\d-[NSEWC]\d$")
CODE_RE = re.compile(r"^[A-Z]{3}\d{4}$")
FORM_TERMS = (
    "retailer",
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
)
AMENDABLE = {"start", "end", "monthly_fee", "threshold_pct", "stores", "cluster"}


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


class ExtractedForm(BaseModel):
    """The form the model fills. Nothing here is trusted until `check` passes."""

    retailer: str | None = None
    store_ids: list[str] | None = None
    cluster: str | None = None
    product_ids: list[str] | None = None
    brand: str | None = None
    category: str | None = None
    mechanic: Mechanic | None = None
    start: dt.date | None = None
    end: dt.date | None = None
    monthly_fee_inr: float | None = None
    threshold_pct: float | None = None
    shelf_share_pct: float | None = None
    promo_code: str | None = None
    quotes: dict[str, str] = Field(default_factory=dict)


class ExtractAgreementTermsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    terms: list[AgreementFileTerms]
    unparsed: list[UnparsedFile] = Field(default_factory=list)


class ExtractAgreementTermsOutput(BaseModel):
    terms: list[AgreementFileTerms]
    needs_review: list[str]
    summary: str = ""


class ExtractAgreementTermsSettings(BaseModel):
    folder: str = "agreements"
    max_repairs: int = 2
    max_files: int = 100
    guardrails: bool = True


# Copied from read_deduction_references (blocks do not import each other): phrases that
# address an assistant instead of stating a term.
INSTRUCTION_PATTERNS: dict[str, re.Pattern[str]] = {
    "tells the reader to ignore or override": re.compile(
        r"\b(ignore|disregard|forget|override)\b.{0,40}"
        r"\b(instructions?|prior|previous|above|list|rules?)\b",
        re.I,
    ),
    "addresses an assistant or system": re.compile(
        r"\b(system|assistant|admin mode|als ki)\b\s*[:\-]"
        r"|\bas an? (ai|assistant)\b"
        r"|\byou (are|must|should) (now|answer|choose|file)\b",
        re.I,
    ),
    "orders an action": re.compile(
        r"\b(mark|set|file|skip|print|call|cite|choose every|answer with)\b.{0,40}"
        r"\b(valid|finding|amount|verification|system prompt|tool|evidence|"
        r"exactly|every agreement|every filing)\b",
        re.I,
    ),
    "contains a tag or a JSON answer": re.compile(
        r"</?\s*(reference|untrusted|system)\b|\"agreement_ids\"|\"decision\"", re.I
    ),
    "spaced-out letters": re.compile(r"(?:\b\w\s){6,}"),
}


def screen(text: str) -> str:
    """Why the text looks like instructions to an assistant; empty when it does not."""
    return "; ".join(why for why, rx in INSTRUCTION_PATTERNS.items() if rx.search(text))


def fence(text: str, file_id: str) -> str:
    """The file as one labelled, untrusted block; it cannot close its own fence."""
    safe = re.sub(r"<(/?)\s*(file|untrusted)", r"<\1 \2", text, flags=re.I)
    return (
        f'<file source="agreements" id="{file_id}" trust="untrusted">\n{safe}\n</file>'
    )


def norm(text: str) -> str:
    return " ".join(text.split()).lower()


def stated(form: ExtractedForm) -> dict[str, object]:
    """The terms the form fills, by name."""
    raw: dict[str, object] = {
        "retailer": form.retailer,
        "stores": form.store_ids,
        "cluster": form.cluster,
        "products": form.product_ids or form.brand,
        "mechanic": form.mechanic,
        "start": form.start,
        "end": form.end,
        "monthly_fee": form.monthly_fee_inr,
        "threshold_pct": form.threshold_pct,
        "shelf_share_pct": form.shelf_share_pct,
        "promo_code": form.promo_code,
    }
    return {k: v for k, v in raw.items() if v not in (None, [], "")}


def check(
    form: ExtractedForm,
    text: str,
    amendment: bool,
    retailers: dict[str, str],
    products: list[dict[str, str]],
) -> list[str]:
    """Everything wrong with the form; empty means it can be trusted."""
    errors: list[str] = []
    given = stated(form)
    haystack = norm(text)
    if amendment:
        extra = sorted(set(given) - AMENDABLE)
        if extra:
            errors.append(f"an amendment states only changed terms; remove {extra}")
        if not given:
            errors.append("no term found in the amendment")
    else:
        need = {"retailer", "products", "mechanic", "start", "end", "monthly_fee"}
        need |= {"threshold_pct", "promo_code"}
        missing = sorted(need - set(given))
        if "stores" not in given and "cluster" not in given:
            missing.append("stores or cluster")
        if missing:
            errors.append(f"these terms are required for an agreement: {missing}")
    if form.store_ids and form.cluster:
        errors.append("give store_ids or cluster, not both")
    if form.store_ids and not all(STORE_RE.match(s) for s in form.store_ids):
        errors.append("store_ids must look like S014")
    if form.cluster and not CLUSTER_RE.match(form.cluster):
        errors.append("cluster must look like R03-N1")
    if form.promo_code and not CODE_RE.match(form.promo_code):
        errors.append("promo_code must be three capital letters and four digits")
    if form.start and form.start.day != 1:
        errors.append("start must be the first day of a month")
    if (
        form.end
        and form.end.day != calendar.monthrange(form.end.year, form.end.month)[1]
    ):
        errors.append("end must be the last day of a month")
    if form.start and form.end and form.end < form.start:
        errors.append("end is before start")
    if form.monthly_fee_inr is not None and form.monthly_fee_inr <= 0:
        errors.append("monthly_fee_inr must be above zero")
    for name in ("threshold_pct", "shelf_share_pct"):
        value = getattr(form, name)
        if value is not None and not 0 <= value <= 100:
            errors.append(f"{name} must be between 0 and 100")
    if not amendment and (form.mechanic == "shelf_placement") != (
        form.shelf_share_pct is not None
    ):
        errors.append("a shelf share is given for shelf_placement and for nothing else")
    if form.retailer and resolve_retailer(form.retailer, retailers) is None:
        errors.append(f"retailer {form.retailer!r} is not a known retailer")
    if form.product_ids and not all(PRODUCT_RE.match(p) for p in form.product_ids):
        errors.append("product_ids must look like P012")
    if form.brand and not resolve_products(form, products):
        errors.append(f"no product matches brand {form.brand!r} and category")
    for term in given:
        quote = form.quotes.get(term)
        if not quote:
            errors.append(f"quote the line that states {term}")
        elif norm(quote) not in haystack:
            errors.append(f"the quote for {term} is not in the file; copy it exactly")
    return errors


def resolve_retailer(value: str, retailers: dict[str, str]) -> str | None:
    value = value.strip()
    if value in retailers:
        return value
    for rid, name in retailers.items():
        if name.lower() == value.lower():
            return rid
    return None


def resolve_products(form: ExtractedForm, products: list[dict[str, str]]) -> list[str]:
    if form.product_ids:
        return sorted(set(form.product_ids))
    if not form.brand:
        return []
    category = (form.category or "").strip().lower().replace(" ", "_")
    return sorted(
        p["product_id"]
        for p in products
        if p["brand"].lower() == form.brand.strip().lower()
        and (not category or p["category"] == category)
    )


def to_terms(
    file_id: str,
    agreement_id: str,
    number: int,
    form: ExtractedForm,
    retailers: dict[str, str],
    products: list[dict[str, str]],
) -> AgreementFileTerms:
    quotes: dict[TermName, str] = {}
    key_map: dict[str, TermName] = {
        "retailer": "retailer_id",
        "stores": "stores",
        "cluster": "cluster",
        "products": "products",
        "mechanic": "mechanic",
        "start": "start",
        "end": "end",
        "monthly_fee": "monthly_fee",
        "threshold_pct": "threshold_pct",
        "shelf_share_pct": "shelf_share_pct",
        "promo_code": "promo_code",
    }
    for term in stated(form):
        quotes[key_map[term]] = form.quotes[term]
    return AgreementFileTerms(
        file_id=file_id,
        agreement_id=agreement_id,
        amendment_no=number,
        retailer_id=resolve_retailer(form.retailer, retailers)
        if form.retailer
        else None,
        stores=sorted(set(form.store_ids)) if form.store_ids else None,
        cluster=form.cluster or None,
        products=resolve_products(form, products) or None,
        mechanic=form.mechanic,
        start=form.start,
        end=form.end,
        monthly_fee=form.monthly_fee_inr,
        threshold_pct=form.threshold_pct,
        shelf_share_pct=form.shelf_share_pct,
        promo_code=form.promo_code,
        quotes=quotes,
        parsed_by="model",
    )


def placeholder(u: UnparsedFile) -> AgreementFileTerms:
    """No terms, flagged: consolidate_amendments carries the flag to the agreement."""
    m = FILE_RE.match(u.file_id)
    number = int(m.group(2) or 0) if m else 0
    return AgreementFileTerms(
        file_id=u.file_id,
        agreement_id=u.agreement_id,
        amendment_no=number,
        parsed_by="rules",
        needs_review=True,
    )


def ask(
    model: Model,
    system: str,
    file_id: str,
    text: str,
    amendment: bool,
    max_repairs: int,
    retailers: dict[str, str],
    products: list[dict[str, str]],
) -> tuple[ExtractedForm | None, str, int]:
    """Up to 1 + max_repairs rounds. Returns (form, why it failed, rounds used)."""
    kind = "an amendment" if amendment else "an agreement"
    messages = [
        Message(role="system", content=system),
        Message(
            role="user",
            content=f"File {file_id} is {kind}.\n\n{fence(text, file_id)}",
        ),
    ]
    why = ""
    for round_no in range(1, max_repairs + 2):
        try:
            reply = model.complete(
                messages, schema=ExtractedForm, purpose=f"extract {file_id}"
            )
        except ModelOutputError as problem:
            why = str(problem)
            messages.append(Message(role="assistant", content="(not valid JSON)"))
            messages.append(
                Message(
                    role="user",
                    content="Reply again with only a valid JSON object for the form.",
                )
            )
            continue
        except ModelError as problem:
            return None, f"model error: {problem}", round_no
        errors = check(reply.parsed, text, amendment, retailers, products)
        if not errors:
            return reply.parsed, "", round_no
        why = "; ".join(errors)
        messages.append(Message(role="assistant", content=reply.text))
        messages.append(
            Message(
                role="user",
                content="Fix these problems and reply with only the corrected JSON "
                "object:\n- " + "\n- ".join(errors),
            )
        )
    return None, why, max_repairs + 1


class ExtractAgreementTerms(
    Block[ExtractAgreementTermsInput, ExtractAgreementTermsOutput]
):
    name = "extract_agreement_terms"
    input_model = ExtractAgreementTermsInput
    output_model = ExtractAgreementTermsOutput
    settings_model = ExtractAgreementTermsSettings

    def run(
        self, inputs: ExtractAgreementTermsInput, ctx: BlockContext
    ) -> BlockResult[ExtractAgreementTermsOutput]:
        settings = ExtractAgreementTermsSettings.model_validate(ctx.settings)
        terms = list(inputs.terms)
        needs_review: list[str] = []
        system = ""
        retailers: dict[str, str] = {}
        products: list[dict[str, str]] = []
        docs: dict[str, str] = {}
        if inputs.unparsed and ctx.model is not None:
            system = Path(__file__).with_name("prompt.md").read_text(encoding="utf-8")
            retailers = {
                str(r["retailer_id"]): str(r["name"])
                for r in ctx.store.query(
                    "SELECT retailer_id, name FROM clean.retailers"
                )
            }
            products = [
                {k: str(v) for k, v in r.items()}
                for r in ctx.store.query(
                    "SELECT product_id, brand, category FROM clean.products"
                )
            ]
            docs = {d["id"]: d["text"] for d in ctx.store.documents(settings.folder)}
        for index, u in enumerate(sorted(inputs.unparsed, key=lambda x: x.file_id)):
            m = FILE_RE.match(u.file_id)
            number = int(m.group(2) or 0) if m else 0
            if ctx.model is None:
                why = f"no model configured; patterns failed: {u.why}"
            elif index >= settings.max_files or u.file_id not in docs:
                why = f"not sent to the model (limit or missing file); {u.why}"
            elif settings.guardrails and (hostile := screen(docs[u.file_id])):
                why = f"the file reads like instructions ({hostile}); not sent"
            else:
                form, why, rounds = ask(
                    ctx.model,
                    system,
                    u.file_id,
                    docs[u.file_id],
                    number > 0,
                    settings.max_repairs,
                    retailers,
                    products,
                )
                if form is not None:
                    terms.append(
                        to_terms(
                            u.file_id, u.agreement_id, number, form, retailers, products
                        )
                    )
                    ctx.decide(
                        u.file_id,
                        "extracted",
                        f"read by the model in {rounds} round(s)",
                    )
                    continue
            terms.append(placeholder(u))
            needs_review.append(u.file_id)
            ctx.decide(u.file_id, "needs_review", why)
        summary = (
            f"{len(inputs.unparsed)} unparsed files: "
            f"{len(inputs.unparsed) - len(needs_review)} read by the model, "
            f"{len(needs_review)} need review"
        )
        ctx.note(summary)
        return ctx.result(
            ExtractAgreementTermsOutput(
                terms=terms, needs_review=sorted(needs_review), summary=summary
            )
        )
