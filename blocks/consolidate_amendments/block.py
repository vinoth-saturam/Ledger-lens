"""consolidate_amendments: one set of effective terms per agreement.

The highest-numbered file that states a term wins; otherwise the original does. Each
term remembers the file that set it and the quoted line. A cluster is expanded into
store ids from clean.stores. An agreement with no readable original is `unreadable`.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Any, Literal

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
REQUIRED = (
    "retailer_id",
    "mechanic",
    "products",
    "promo_code",
    "start",
    "end",
    "monthly_fee",
    "threshold_pct",
)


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


class EffectiveTerms(BaseModel):
    """One agreement after every amendment, highest number winning per term."""

    agreement_id: str
    retailer_id: str
    promo_code: str
    mechanic: Mechanic
    start: dt.date
    end: dt.date
    stores: list[str]
    cluster: str | None = None
    products: list[str]
    monthly_fee: float
    threshold_pct: float
    shelf_share_pct: float | None = None
    source_file: dict[TermName, str]
    quotes: dict[TermName, str] = Field(default_factory=dict)
    amendments: list[str] = Field(default_factory=list)
    needs_review: bool = False
    review_why: str = ""


class ConsolidateAmendmentsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    terms: list[AgreementFileTerms]


class ConsolidateAmendmentsOutput(BaseModel):
    agreements: list[EffectiveTerms]
    unreadable: list[str]
    problems: list[str]
    summary: str = ""


class ConsolidateAmendmentsSettings(BaseModel):
    pass


SCALARS: tuple[TermName, ...] = (
    "retailer_id",
    "mechanic",
    "products",
    "promo_code",
    "start",
    "end",
    "monthly_fee",
    "threshold_pct",
    "shelf_share_pct",
)


def consolidate(
    agreement_id: str,
    files: list[AgreementFileTerms],
    clusters: dict[str, list[str]],
) -> tuple[EffectiveTerms | None, list[str]]:
    problems: list[str] = []
    files = sorted(files, key=lambda f: f.amendment_no)
    if not files or files[0].amendment_no != 0:
        return None, [f"{agreement_id}: no readable original file"]
    numbers = [f.amendment_no for f in files[1:]]
    if numbers != list(range(1, len(numbers) + 1)):
        problems.append(f"{agreement_id}: amendment numbers {numbers} are not 1..n")
    values: dict[str, Any] = {}
    source: dict[TermName, str] = {}
    quotes: dict[TermName, str] = {}
    scope: tuple[TermName, Any] | None = None
    scope_terms: tuple[TermName, ...] = ("stores", "cluster")
    for f in files:
        stated: dict[TermName, Any] = {t: getattr(f, t) for t in SCALARS + scope_terms}
        for term, value in stated.items():
            if value is None:
                continue
            if term in scope_terms:
                scope = (term, value)
            else:
                values[term] = value
            source[term] = f.file_id
            if term in f.quotes:
                quotes[term] = f.quotes[term]
    missing = [t for t in REQUIRED if t not in values] + ([] if scope else ["scope"])
    if missing:
        return None, [f"{agreement_id}: original lacks {missing}"]
    assert scope is not None
    cluster: str | None = None
    if scope[0] == "cluster":
        cluster = str(scope[1])
        stores = clusters.get(cluster, [])
        if not stores:
            return None, [f"{agreement_id}: cluster {cluster} has no stores"]
    else:
        stores = sorted(scope[1])
    review = [f.file_id for f in files if f.needs_review]
    share = values.get("shelf_share_pct")
    effective = EffectiveTerms(
        agreement_id=agreement_id,
        retailer_id=str(values["retailer_id"]),
        promo_code=str(values["promo_code"]),
        mechanic=values["mechanic"],
        start=values["start"],
        end=values["end"],
        stores=stores,
        cluster=cluster,
        products=list(values["products"]),
        monthly_fee=float(values["monthly_fee"]),
        threshold_pct=float(values["threshold_pct"]),
        shelf_share_pct=float(share) if share is not None else None,
        source_file=source,
        quotes=quotes,
        amendments=[f.file_id for f in files[1:]],
        needs_review=bool(review),
        review_why=f"needs review: {', '.join(review)}" if review else "",
    )
    if effective.end < effective.start:
        problems.append(f"{agreement_id}: ends before it starts")
    return effective, problems


class ConsolidateAmendments(
    Block[ConsolidateAmendmentsInput, ConsolidateAmendmentsOutput]
):
    name = "consolidate_amendments"
    input_model = ConsolidateAmendmentsInput
    output_model = ConsolidateAmendmentsOutput
    settings_model = ConsolidateAmendmentsSettings

    def run(
        self, inputs: ConsolidateAmendmentsInput, ctx: BlockContext
    ) -> BlockResult[ConsolidateAmendmentsOutput]:
        clusters: dict[str, list[str]] = defaultdict(list)
        for row in ctx.store.query(
            "SELECT store_id, cluster FROM clean.stores ORDER BY store_id"
        ):
            clusters[str(row["cluster"])].append(str(row["store_id"]))
        by_agreement: dict[str, list[AgreementFileTerms]] = defaultdict(list)
        for t in inputs.terms:
            by_agreement[t.agreement_id].append(t)
        agreements: list[EffectiveTerms] = []
        unreadable: list[str] = []
        problems: list[str] = []
        for agreement_id in sorted(by_agreement):
            effective, found = consolidate(
                agreement_id, by_agreement[agreement_id], clusters
            )
            problems.extend(found)
            if effective is None:
                unreadable.append(agreement_id)
                ctx.decide(agreement_id, "unreadable", "; ".join(found))
            else:
                agreements.append(effective)
        summary = (
            f"{len(agreements)} agreements consolidated, "
            f"{len(unreadable)} unreadable, {len(problems)} problems"
        )
        ctx.note(summary)
        return ctx.result(
            ConsolidateAmendmentsOutput(
                agreements=agreements,
                unreadable=unreadable,
                problems=problems,
                summary=summary,
            )
        )
