from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import yaml

from contract.block import make_context
from contract.graph import Graph, GraphFile
from contract.store import Store

from .block import (
    EDGE_TYPES,
    ENTITY_TYPES,
    BuildGraph,
    BuildGraphInput,
    BuildGraphOutput,
)

ONTOLOGY = Path(__file__).resolve().parents[2] / "graph" / "ontology.yaml"


def agreement(aid: str = "A001", **extra: Any) -> dict[str, Any]:
    return {
        "agreement_id": aid,
        "retailer_id": "R01",
        "promo_code": "PR1",
        "mechanic": "display",
        "start": dt.date(2026, 1, 1),
        "end": dt.date(2026, 6, 30),
        "stores": ["S001", "S002"],
        "cluster": "R01-N1",
        "products": ["P001"],
        "monthly_fee": 5000.0,
        "threshold_pct": 50.0,
        "amendments": ["narrowed stores"],
        **extra,
    }


def make_store() -> Store:
    store = Store()
    store.write(
        "clean.retailers",
        [
            {"retailer_id": "R01", "name": "Alpha"},
            {"retailer_id": "R02", "name": "Beta"},
        ],
    )
    store.write(
        "clean.stores",
        [
            {
                "store_id": "S001",
                "retailer_id": "R01",
                "region": "N",
                "cluster": "R01-N1",
            },
            {
                "store_id": "S002",
                "retailer_id": "R01",
                "region": "N",
                "cluster": "R01-N1",
            },
            {
                "store_id": "S003",
                "retailer_id": "R02",
                "region": "S",
                "cluster": "R02-S1",
            },
        ],
    )
    store.write(
        "clean.products",
        [
            {"product_id": "P001", "brand": "B", "category": "snack", "list_price": 10},
            {"product_id": "P002", "brand": "B", "category": "drink", "list_price": 20},
        ],
    )
    return store


def build(
    agreements: list[dict[str, Any]] | None = None,
    settings: dict[str, Any] | None = None,
) -> BuildGraphOutput:
    inputs = BuildGraphInput.model_validate(
        {"agreements": agreements if agreements is not None else [agreement()]}
    )
    return (
        BuildGraph()
        .run(inputs, make_context(store=make_store(), settings=settings))
        .output
    )


def test_all_five_entity_types_exist() -> None:
    out = build()
    assert {n.type for n in out.graph.nodes} == set(ENTITY_TYPES)
    assert out.nodes == len(out.graph.nodes)
    assert out.edges == len(out.graph.edges)
    assert "5 agreement" not in out.summary and "1 agreement" in out.summary


def test_output_is_a_valid_graph_file_with_unique_ids() -> None:
    out = build()
    again = GraphFile.model_validate(out.graph.model_dump())
    ids = [n.id for n in again.nodes]
    assert len(ids) == len(set(ids))
    Graph(again)


def test_neighbours_of_a_store() -> None:
    g = Graph(build().graph)
    near = {n["id"] for n in g.neighbors("S001")}
    assert near == {"R01", "R01-N1", "A001"}
    assert {n["id"] for n in g.neighbors("S001", edge_type="in_cluster")} == {"R01-N1"}
    assert {n["id"] for n in g.neighbors("A001", edge_type="covers_store")} == {
        "S001",
        "S002",
    }


def test_neighbours_of_an_agreement_cover_every_relation() -> None:
    g = Graph(build().graph)
    near = {n["id"] for n in g.neighbors("A001")}
    assert near == {"R01", "S001", "S002", "P001", "R01-N1"}


def test_path_from_product_to_store_goes_through_the_agreement() -> None:
    path = Graph(build().graph).path("P001", "S002")
    assert path[0] == "P001" and path[-1] == "S002"
    assert "A001" in path


def test_no_path_between_unconnected_entities() -> None:
    g = Graph(build().graph)
    assert g.path("P002", "S003") == []


def test_find_by_type_and_prop() -> None:
    g = Graph(build().graph)
    assert [n["id"] for n in g.find("agreement", mechanic="display")] == ["A001"]
    assert [n["id"] for n in g.find("store", region="S")] == ["S003"]


def test_agreement_props_are_flat_and_dates_are_text() -> None:
    node = next(n for n in build().graph.nodes if n.id == "A001")
    assert node.props["start"] == "2026-01-01"
    assert node.props["amendments"] == "narrowed stores"
    assert all(not isinstance(v, (list, dict)) for v in node.props.values())
    assert "needs_review" not in node.props
    flagged = next(
        n for n in build([agreement(needs_review=True)]).graph.nodes if n.id == "A001"
    )
    assert flagged.props["needs_review"] is True


def test_agreement_without_cluster_has_no_cluster_edge() -> None:
    out = build([agreement(cluster=None)])
    assert not [e for e in out.graph.edges if e.type == "covers_cluster"]


def test_unknown_store_or_product_ids_are_skipped_not_dangling() -> None:
    out = build([agreement(stores=["S001", "S999"], products=["P001", "P999"])])
    targets = {e.target for e in out.graph.edges}
    assert "S999" not in targets and "P999" not in targets


def test_products_can_be_left_out() -> None:
    out = build(settings={"include_products": False})
    assert "product" not in {n.type for n in out.graph.nodes}
    assert "covers_product" not in {e.type for e in out.graph.edges}


def test_output_is_deterministic() -> None:
    a = build([agreement("A002"), agreement("A001")])
    b = build([agreement("A001"), agreement("A002")])
    assert a.graph.model_dump() == b.graph.model_dump()


def test_ontology_file_matches_the_block() -> None:
    onto = yaml.safe_load(ONTOLOGY.read_text(encoding="utf-8"))
    assert set(onto["entities"]) == set(ENTITY_TYPES)
    assert set(onto["relations"]) == set(EDGE_TYPES)
    out = build()
    assert {e.type for e in out.graph.edges} == set(EDGE_TYPES)
    for node in out.graph.nodes:
        listed = set(onto["entities"][node.type]["props"])
        assert set(node.props) <= listed
