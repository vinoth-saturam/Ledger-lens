"""build_graph: the knowledge graph of retailers, stores, clusters, products and agreements.

Built from the clean tables and the effective agreement terms, so it works on anyone's
data (the judged data has no graph file). The block returns a `GraphFile`; it never reads
`ctx.graph`. The agent wraps the output with `Graph(...)` and queries it through tools.

Edges (documented in graph/ontology.yaml):
  store -in_cluster-> cluster, store -of_retailer-> retailer, cluster -of_retailer-> retailer,
  agreement -with_retailer-> retailer, agreement -covers_store-> store,
  agreement -covers_product-> product, agreement -covers_cluster-> cluster.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult
from contract.graph import EdgeSpec, GraphFile, NodeSpec

Mechanic = Literal["display", "shelf_placement", "price_cut"]
ENTITY_TYPES = ("retailer", "store", "cluster", "product", "agreement")
EDGE_TYPES = (
    "in_cluster",
    "of_retailer",
    "with_retailer",
    "covers_store",
    "covers_product",
    "covers_cluster",
)


class EffectiveTerms(BaseModel):
    """The fields of EffectiveTerms the graph shows; others are ignored."""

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
    amendments: list[str] = Field(default_factory=list)
    needs_review: bool = False


class BuildGraphInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agreements: list[EffectiveTerms]


class BuildGraphOutput(BaseModel):
    graph: GraphFile
    nodes: int = 0
    edges: int = 0
    summary: str = ""


class BuildGraphSettings(BaseModel):
    include_products: bool = True


def flat(props: dict[str, Any]) -> dict[str, Any]:
    """Drop empty values so props stay flat and short."""
    return {k: v for k, v in props.items() if v not in (None, "", [])}


class BuildGraph(Block[BuildGraphInput, BuildGraphOutput]):
    name = "build_graph"
    input_model = BuildGraphInput
    output_model = BuildGraphOutput
    settings_model = BuildGraphSettings

    def run(
        self, inputs: BuildGraphInput, ctx: BlockContext
    ) -> BlockResult[BuildGraphOutput]:
        settings = BuildGraphSettings.model_validate(ctx.settings)
        q = ctx.store.query
        nodes: dict[str, NodeSpec] = {}
        edges: list[EdgeSpec] = []

        def node(node_id: str, kind: str, **props: Any) -> None:
            nodes.setdefault(
                node_id, NodeSpec(id=node_id, type=kind, props=flat(props))
            )

        def edge(source: str, target: str, kind: str) -> None:
            edges.append(EdgeSpec(source=source, target=target, type=kind))

        for r in q(
            "SELECT retailer_id, name FROM clean.retailers ORDER BY retailer_id"
        ):
            node(r["retailer_id"], "retailer", name=r["name"])
        clusters: dict[str, dict[str, Any]] = {}
        for s in q(
            "SELECT store_id, retailer_id, region, cluster FROM clean.stores ORDER BY store_id"
        ):
            node(s["store_id"], "store", region=s["region"], cluster=s["cluster"])
            edge(s["store_id"], s["retailer_id"], "of_retailer")
            clusters.setdefault(
                s["cluster"], {"retailer_id": s["retailer_id"], "region": s["region"]}
            )
            edge(s["store_id"], s["cluster"], "in_cluster")
        for cid, c in sorted(clusters.items()):
            node(cid, "cluster", region=c["region"])
            edge(cid, c["retailer_id"], "of_retailer")
        if settings.include_products:
            for p in q(
                "SELECT product_id, brand, category, list_price FROM clean.products "
                "ORDER BY product_id"
            ):
                node(
                    p["product_id"],
                    "product",
                    brand=p["brand"],
                    category=p["category"],
                    list_price=float(p["list_price"]),
                )
        for a in sorted(inputs.agreements, key=lambda x: x.agreement_id):
            node(
                a.agreement_id,
                "agreement",
                promo_code=a.promo_code,
                mechanic=a.mechanic,
                start=a.start.isoformat(),
                end=a.end.isoformat(),
                monthly_fee=a.monthly_fee,
                threshold_pct=a.threshold_pct,
                shelf_share_pct=a.shelf_share_pct,
                amendments="|".join(a.amendments),
                needs_review=a.needs_review or None,
            )
            edge(a.agreement_id, a.retailer_id, "with_retailer")
            for store in sorted(set(a.stores)):
                if store in nodes:
                    edge(a.agreement_id, store, "covers_store")
            if settings.include_products:
                for product in sorted(set(a.products)):
                    if product in nodes:
                        edge(a.agreement_id, product, "covers_product")
            if a.cluster and a.cluster in nodes:
                edge(a.agreement_id, a.cluster, "covers_cluster")
        graph = GraphFile(nodes=list(nodes.values()), edges=edges)
        counts: dict[str, int] = {}
        for n in graph.nodes:
            counts[n.type] = counts.get(n.type, 0) + 1
        summary = (
            f"graph with {len(graph.nodes)} nodes ("
            + ", ".join(f"{counts.get(t, 0)} {t}" for t in ENTITY_TYPES)
            + f") and {len(graph.edges)} edges"
        )
        ctx.note(summary)
        return ctx.result(
            BuildGraphOutput(
                graph=graph,
                nodes=len(graph.nodes),
                edges=len(graph.edges),
                summary=summary,
            )
        )
