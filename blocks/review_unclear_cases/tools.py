"""The agent's tools. They only read: every query goes through `Store.query`, which
refuses anything but a read, and nothing here returns a handle that can write."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from contract.agent import Tool
from contract.graph import Graph
from contract.store import Store


class DeductionArgs(BaseModel):
    deduction_id: str


class LedgerArgs(BaseModel):
    retailer_id: str
    month: str  # YYYY-MM


class AgreementArgs(BaseModel):
    agreement_id: str


class VisitsArgs(BaseModel):
    store_id: str
    month: str  # YYYY-MM


class ComplianceArgs(BaseModel):
    agreement_id: str
    month: str  # YYYY-MM


class LiftArgs(BaseModel):
    agreement_id: str


class CallGuard:
    """Refuses to run the same tool with the same arguments twice in one case."""

    def __init__(self) -> None:
        self.seen: set[str] = set()
        self.repeats = 0

    def wrap(self, tool: Tool) -> Tool:
        def guarded(args: Any) -> object:
            key = f"{tool.name}:{args.model_dump_json()}"
            if key in self.seen:
                self.repeats += 1
                return (
                    "you already made this exact call; use the earlier result "
                    "or give your final answer"
                )
            self.seen.add(key)
            return tool.fn(args)

        return Tool(tool.name, tool.description, tool.args_model, guarded)


def clip(rows: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    out = [{k: v for k, v in r.items()} for r in rows[:limit]]
    if len(rows) > limit:
        out.append({"note": f"{len(rows) - limit} more rows not shown"})
    return out


def build_tools(
    store: Store,
    agreements: dict[str, dict[str, Any]],
    graph: Graph,
    guard: CallGuard,
    *,
    max_rows: int = 25,
) -> list[Tool]:
    q: Callable[..., list[dict[str, Any]]] = store.query

    def get_deduction(a: DeductionArgs) -> object:
        rows = q(
            "SELECT deduction_id, retailer_id, invoice_id, date, period_start, "
            "amount, stores_cited, reference_text FROM clean.deductions "
            "WHERE deduction_id = ?",
            [a.deduction_id],
        )
        return rows[0] if rows else f"no deduction {a.deduction_id}"

    def list_deductions(a: LedgerArgs) -> object:
        return clip(
            q(
                "SELECT deduction_id, date, amount, stores_cited, reference_text "
                "FROM clean.deductions WHERE retailer_id = ? AND month = ? "
                "ORDER BY deduction_id",
                [a.retailer_id, a.month],
            ),
            max_rows,
        )

    def get_agreement(a: AgreementArgs) -> object:
        return agreements.get(a.agreement_id, f"no agreement {a.agreement_id}")

    def get_visits(a: VisitsArgs) -> object:
        return clip(
            q(
                "SELECT visit_id, date, display_present, promo_price_seen, "
                "out_of_stock, shelf_share_pct, rep_notes FROM clean.visits "
                "WHERE store_id = ? AND month = ? ORDER BY date, visit_id",
                [a.store_id, a.month],
            ),
            max_rows,
        )

    def get_compliance(a: ComplianceArgs) -> object:
        return clip(
            q(
                "SELECT store_id, visits, mechanic_shown, out_of_stock, complies, "
                "visit_ids, override_visit_ids, note_quote, note_unclear "
                "FROM kpi.store_month_compliance WHERE agreement_id = ? "
                "AND month = ? ORDER BY store_id",
                [a.agreement_id, a.month],
            ),
            max_rows,
        )

    def get_sales_lift(a: LiftArgs) -> object:
        return clip(
            q(
                "SELECT week, units, baseline_units, lift_pct "
                "FROM kpi.promo_sales_lift WHERE agreement_id = ? ORDER BY week",
                [a.agreement_id],
            ),
            max_rows,
        )

    tools = [
        Tool(
            "get_deduction",
            "one deduction: amount, dates, cited stores and reference text",
            DeductionArgs,
            get_deduction,
        ),
        Tool(
            "list_deductions",
            "the deduction ledger of one retailer for one month",
            LedgerArgs,
            list_deductions,
        ),
        Tool(
            "get_agreement",
            "an agreement's effective terms and the quotes behind them",
            AgreementArgs,
            get_agreement,
        ),
        Tool(
            "get_visits",
            "store visits in a month, with the checkboxes and rep notes",
            VisitsArgs,
            get_visits,
        ),
        Tool(
            "get_compliance",
            "per-store compliance of an agreement in a month, with note flags",
            ComplianceArgs,
            get_compliance,
        ),
        Tool(
            "get_sales_lift",
            "weekly units against the baseline for an agreement",
            LiftArgs,
            get_sales_lift,
        ),
        *graph.as_tools(max_results=max_rows),
    ]
    return [guard.wrap(t) for t in tools]
