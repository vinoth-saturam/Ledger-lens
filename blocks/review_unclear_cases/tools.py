"""The agent's tools. They only read: every query goes through `Store.query`, which
refuses anything but a read, and nothing here returns a handle that can write."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from contract.agent import Tool
from contract.graph import Graph
from contract.store import Store

from .guard import withhold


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


@dataclass(frozen=True)
class Scope:
    """What one case may look at: its retailer, its month, its agreements and stores."""

    retailer_id: str
    month: str
    agreement_ids: frozenset[str]
    store_ids: frozenset[str]


@dataclass
class Policy:
    """The permission hook that runs before every tool call of one case.

    A call outside the case's scope is not run: the agent gets a refusal as the tool
    result, and the attempt is kept in `blocked`. With `enabled` off every call runs
    (only for the with/without experiment).
    """

    scope: Scope
    store: Store
    enabled: bool = True
    blocked: list[str] = field(default_factory=list)
    nodes: frozenset[str] = frozenset()
    max_rows: int = 25

    def why_not(self, name: str, args: Any) -> str:
        """The limit a call breaks; empty when the call is inside the scope."""
        sc = self.scope
        if name == "get_deduction":
            rows = self.store.query(
                "SELECT retailer_id, month FROM clean.deductions WHERE deduction_id = ?",
                [args.deduction_id],
            )
            if rows and (rows[0]["retailer_id"], str(rows[0]["month"])) != (
                sc.retailer_id,
                sc.month,
            ):
                return f"{args.deduction_id} is not of {sc.retailer_id} in {sc.month}"
        elif name == "list_deductions":
            if (args.retailer_id, args.month) != (sc.retailer_id, sc.month):
                return f"only {sc.retailer_id} in {sc.month} may be listed"
        elif name in ("get_agreement", "get_sales_lift", "get_compliance"):
            if args.agreement_id not in sc.agreement_ids:
                return f"{args.agreement_id} is not an agreement of this case"
            if name == "get_compliance" and args.month != sc.month:
                return f"only month {sc.month} may be read"
        elif name == "get_visits":
            if args.store_id not in sc.store_ids:
                return f"store {args.store_id} is not a store of this case"
            if args.month != sc.month:
                return f"only month {sc.month} may be read"
        elif name == "graph_neighbors":
            if args.node_id not in self.nodes:
                return f"node {args.node_id} is not part of this case"
        elif name == "graph_path" and not {args.source, args.target} <= self.nodes:
            return "both ends of a path must be part of this case"
        return ""

    def scoped(self, name: str, result: Any) -> Any:
        """A graph result cut to the nodes of this case; a refusal when none are left."""
        if name == "graph_path":
            inside = all(node in self.nodes for node in result)
            kept = result if inside else []
        else:
            kept = [r for r in result if r["id"] in self.nodes][: self.max_rows]
        if result and not kept:
            self.blocked.append(f"{name}: every result was outside the case")
            return "not allowed: nothing in the result belongs to this case."
        return kept

    def wrap(self, tool: Tool) -> Tool:
        def checked(args: Any) -> object:
            reason = self.why_not(tool.name, args) if self.enabled else ""
            if reason:
                self.blocked.append(f"{tool.name}({args.model_dump_json()}): {reason}")
                return f"not allowed: {reason}. Stay inside this case."
            result = tool.fn(args)
            if self.enabled and tool.name.startswith("graph_"):
                return self.scoped(tool.name, result)
            return result

        return Tool(tool.name, tool.description, tool.args_model, checked)


def clip(rows: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    out = [{k: v for k, v in r.items()} for r in rows[:limit]]
    if len(rows) > limit:
        out.append({"note": f"{len(rows) - limit} more rows not shown"})
    return out


def case_nodes(graph: Graph, scope: Scope) -> frozenset[str]:
    """The graph nodes one case may see: its retailer, agreements, stores, and the
    clusters and products linked to them."""
    nodes = {scope.retailer_id, *scope.agreement_ids, *scope.store_ids}
    links = [(s, "in_cluster") for s in scope.store_ids]
    links += [
        (a, kind)
        for a in scope.agreement_ids
        for kind in ("covers_cluster", "covers_product")
    ]
    for node_id, kind in links:
        found = graph.neighbors(node_id, edge_type=kind, direction="out")
        nodes.update(str(n["id"]) for n in found)
    return frozenset(nodes)


def guarded_text(tool: Tool) -> Tool:
    """Withhold instruction-like text from whatever the tool returns."""

    def screened(args: Any) -> object:
        return withhold(tool.fn(args))

    return Tool(tool.name, tool.description, tool.args_model, screened)


def build_tools(
    store: Store,
    agreements: dict[str, dict[str, Any]],
    graph: Graph,
    guard: CallGuard,
    *,
    max_rows: int = 25,
    policy: Policy | None = None,
    guardrails: bool = True,
) -> list[Tool]:
    scoping = policy is not None and policy.enabled
    if policy is not None:
        policy.nodes = case_nodes(graph, policy.scope)
        policy.max_rows = max_rows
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
        # filtered to the case first and cut to max_rows after, when scoping
        *graph.as_tools(max_results=len(graph) if scoping else max_rows),
    ]
    if guardrails:
        tools = [guarded_text(t) for t in tools]
    if policy is not None:
        tools = [policy.wrap(t) for t in tools]
    return [guard.wrap(t) for t in tools]
