"""Neo4j: the ontology and the knowledge graph, kept between runs.

Three kinds of node live here, all written by the service from what the blocks produced:

  the ontology    (:EntityType) with (:Table) behind it, joined by RELATES between types
                  (graph/ontology.yaml: retailer, store, cluster, product, agreement)
  the use case    (:BusinessArea)-[:HAS_SUBJECT_AREA]->(:SubjectArea)-[:USES_TABLE]->(:Table),
                  and (:KPI)-[:IN_SUBJECT_AREA]->(:SubjectArea), (:KPI)-[:DERIVED_FROM]->(:Table)
  the instances   (:Entity:Store {key: "ds_out:S014"}) and so on, one snapshot per dataset,
                  replaced as a whole by every run that built the graph

The pipeline never needs Neo4j: the agent reads the in-memory graph that `build_graph`
returns. This store is for the Studio (to see and follow the ontology and KPI lineage) and for
whoever wants to query the graph. Labels and relationship types come only from a strict pattern;
every value goes in as a parameter. Without a configured server every call says so and does
nothing.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from neo4j import Driver, GraphDatabase

logger = logging.getLogger("shelfguard.graph")
NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,40}$")
TABLE = re.compile(r"(?:clean|kpi|raw)\.[a-z_][a-z0-9_]*")


class GraphStoreError(RuntimeError):
    pass


def label_of(kind: str) -> str:
    """Retailer from retailer, CoversStore never: node types become CamelCase labels."""
    if not NAME.match(kind):
        raise GraphStoreError(f"bad node type {kind!r}")
    return "".join(part.capitalize() for part in kind.split("_"))


def rel_of(kind: str) -> str:
    if not NAME.match(kind):
        raise GraphStoreError(f"bad relationship type {kind!r}")
    return kind.upper()


def flat(props: dict[str, Any]) -> dict[str, Any]:
    """Neo4j properties are primitives or lists of them."""
    out: dict[str, Any] = {}
    for key, value in props.items():
        if not NAME.match(str(key)) or value is None:
            continue
        if isinstance(value, bool | int | float | str):
            out[str(key)] = value
        elif isinstance(value, list | tuple):
            items = [v for v in value if isinstance(v, bool | int | float | str)]
            out[str(key)] = (
                items if len(items) == len(value) else [str(v) for v in value]
            )
        else:
            out[str(key)] = str(value)
    return out


class GraphStore:
    def __init__(self, uri: str, user: str, password: str) -> None:
        self.uri = uri
        self.driver: Driver | None = (
            GraphDatabase.driver(uri, auth=(user, password)) if uri else None
        )

    @property
    def configured(self) -> bool:
        return self.driver is not None

    def _need(self) -> Driver:
        if self.driver is None:
            raise GraphStoreError("Neo4j is not configured (NEO4J_URI)")
        return self.driver

    def close(self) -> None:
        if self.driver is not None:
            self.driver.close()

    def status(self) -> dict[str, Any]:
        if self.driver is None:
            return {
                "connected": False,
                "detail": "Not configured. Run `make infra-up`, then restart the service.",
            }
        try:
            with self.driver.session() as session:
                nodes = session.run("MATCH (n) RETURN count(n) AS n").single()
            return {
                "connected": True,
                "detail": f"Neo4j at {self.uri}",
                "nodes": int(nodes["n"]) if nodes else 0,
            }
        except Exception as exc:
            return {
                "connected": False,
                "detail": f"Cannot connect: {type(exc).__name__}",
            }

    def init(self) -> None:
        """Uniqueness constraints, so loading twice never makes a node twice."""
        with self._need().session() as session:
            for name, label, prop in (
                ("entity_type_name", "EntityType", "name"),
                ("table_name", "Table", "name"),
                ("business_area_key", "BusinessArea", "key"),
                ("subject_area_key", "SubjectArea", "key"),
                ("kpi_key", "KPI", "key"),
                ("entity_key", "Entity", "key"),
            ):
                session.run(
                    f"CREATE CONSTRAINT {name} IF NOT EXISTS "
                    f"FOR (n:{label}) REQUIRE n.{prop} IS UNIQUE"
                )

    # --- writing -----------------------------------------------------------------------

    def sync_ontology(self, ontology: dict[str, Any]) -> dict[str, int]:
        """graph/ontology.yaml as (:EntityType), (:Table) and the RELATES between types."""
        types = ontology.get("entities") or {}
        relations = ontology.get("relations") or {}
        with self._need().session() as session:
            session.execute_write(self._write_ontology, types, relations)
        return {"entity_types": len(types), "relations": len(relations)}

    @staticmethod
    def _write_ontology(
        tx: Any, types: dict[str, Any], relations: dict[str, Any]
    ) -> None:
        for name, spec in types.items():
            tables = TABLE.findall(str(spec.get("from", "")))
            tx.run(
                "MERGE (e:EntityType {name: $name}) "
                "SET e.example_id = $example, e.source = $source, e.props = $props",
                name=name,
                example=str(spec.get("id", "")),
                source=str(spec.get("from", "")),
                props=[str(p) for p in spec.get("props") or []],
            )
            for table in tables:
                tx.run(
                    "MERGE (t:Table {name: $table}) SET t.layer = split($table, '.')[0] "
                    "WITH t MATCH (e:EntityType {name: $name}) MERGE (e)-[:BACKED_BY]->(t)",
                    table=table,
                    name=name,
                )
        for name, spec in relations.items():
            sources = spec.get("from")
            for source in sources if isinstance(sources, list) else [sources]:
                tx.run(
                    "MATCH (a:EntityType {name: $a}), (b:EntityType {name: $b}) "
                    "MERGE (a)-[r:RELATES {name: $name}]->(b) SET r.meaning = $meaning",
                    a=str(source),
                    b=str(spec.get("to")),
                    name=name,
                    meaning=str(spec.get("meaning", "")),
                )

    def sync_areas(self, areas: list[dict[str, Any]]) -> int:
        """Business areas, their subject areas and the tables each one uses."""
        with self._need().session() as session:
            session.execute_write(self._write_areas, areas)
        return len(areas)

    def delete_subject_area(self, key: str) -> None:
        """Remove a deleted Subject Area from the knowledge graph."""
        with self._need().session() as session:
            session.run(
                "MATCH (s:SubjectArea {key: $key}) DETACH DELETE s", key=key
            ).consume()

    @staticmethod
    def _write_areas(tx: Any, areas: list[dict[str, Any]]) -> None:
        for area in areas:
            tx.run(
                "MERGE (b:BusinessArea {key: $key}) SET b.name = $name, b.user = $user",
                key=area["key"],
                name=area["name"],
                user=area.get("user", ""),
            )
            for subject in area.get("subjects", []):
                skey = f"{area['key']}/{subject['key']}"
                tx.run(
                    "MATCH (b:BusinessArea {key: $b}) "
                    "MERGE (s:SubjectArea {key: $key}) "
                    "SET s.name = $name, s.problem = $problem, s.builtin = $builtin "
                    "MERGE (b)-[:HAS_SUBJECT_AREA]->(s)",
                    b=area["key"],
                    key=skey,
                    name=subject["name"],
                    problem=subject.get("problem", ""),
                    builtin=bool(subject.get("builtin")),
                )
                tx.run(
                    "MATCH (s:SubjectArea {key: $key})-[u:USES_TABLE]->() DELETE u",
                    key=skey,
                )
                for table in subject.get("tables", []):
                    if TABLE.fullmatch(str(table)):
                        tx.run(
                            "MERGE (t:Table {name: $t}) SET t.layer = split($t, '.')[0] "
                            "WITH t MATCH (s:SubjectArea {key: $key}) MERGE (s)-[:USES_TABLE]->(t)",
                            t=str(table),
                            key=skey,
                        )

    def sync_kpis(self, dataset: str, kpis: list[dict[str, Any]]) -> int:
        """The proposed, approved and turned-down KPIs, with the tables they are derived from."""
        with self._need().session() as session:
            session.execute_write(self._write_kpis, dataset, kpis)
        return len(kpis)

    @staticmethod
    def _write_kpis(tx: Any, dataset: str, kpis: list[dict[str, Any]]) -> None:
        # A KPI the app no longer holds (replaced by a newer list of suggestions) leaves the graph too
        tx.run(
            "MATCH (k:KPI {ds: $ds}) WHERE NOT k.id IN $ids DETACH DELETE k",
            ds=dataset,
            ids=[str(k["id"]) for k in kpis],
        )
        for kpi in kpis:
            key = f"{dataset}:{kpi['id']}"
            tx.run(
                "MERGE (k:KPI {key: $key}) "
                "SET k.id = $id, k.name = $name, k.status = $status, k.unit = $unit, "
                "k.definition = $definition, k.sql = $sql, k.ds = $ds, k.grain = $grain",
                key=key,
                id=kpi["id"],
                name=kpi["name"],
                status=kpi["status"],
                unit=kpi.get("unit", ""),
                definition=kpi.get("definition", ""),
                sql=kpi.get("sql", ""),
                grain=kpi.get("grain", ""),
                ds=dataset,
            )
            tx.run(
                "MATCH (k:KPI {key: $key})-[r:DERIVED_FROM|IN_SUBJECT_AREA]->() DELETE r",
                key=key,
            )
            for table in kpi.get("sources", []):
                if TABLE.fullmatch(str(table)):
                    tx.run(
                        "MERGE (t:Table {name: $t}) SET t.layer = split($t, '.')[0] "
                        "WITH t MATCH (k:KPI {key: $key}) MERGE (k)-[:DERIVED_FROM]->(t)",
                        t=str(table),
                        key=key,
                    )
            tx.run(
                "MATCH (k:KPI {key: $key}), (s:SubjectArea {key: $area}) "
                "MERGE (k)-[:IN_SUBJECT_AREA]->(s)",
                key=key,
                area=kpi.get("area_key", ""),
            )

    def sync_instance(
        self, dataset: str, run_id: int, graph: dict[str, Any]
    ) -> dict[str, int]:
        """Replace this dataset's snapshot of the knowledge graph with the run's."""
        nodes = graph.get("nodes", [])
        edges = graph.get("edges", [])
        by_kind: dict[str, list[dict[str, Any]]] = {}
        for node in nodes:
            by_kind.setdefault(label_of(str(node["type"])), []).append(
                {
                    "key": f"{dataset}:{node['id']}",
                    "uid": str(node["id"]),
                    "type": str(node["type"]),
                    "props": flat(node.get("props") or {}),
                }
            )
        by_rel: dict[str, list[dict[str, str]]] = {}
        for edge in edges:
            by_rel.setdefault(rel_of(str(edge["type"])), []).append(
                {
                    "a": f"{dataset}:{edge['source']}",
                    "b": f"{dataset}:{edge['target']}",
                }
            )
        with self._need().session() as session:
            session.execute_write(
                self._write_instance, dataset, run_id, by_kind, by_rel
            )
        return {"nodes": len(nodes), "edges": len(edges)}

    @staticmethod
    def _write_instance(
        tx: Any,
        dataset: str,
        run_id: int,
        by_kind: dict[str, list[dict[str, Any]]],
        by_rel: dict[str, list[dict[str, str]]],
    ) -> None:
        tx.run("MATCH (n:Entity {ds: $ds}) DETACH DELETE n", ds=dataset)
        for label, rows in by_kind.items():
            tx.run(
                f"UNWIND $rows AS row CREATE (n:Entity:{label} {{key: row.key}}) "
                "SET n += row.props, n.uid = row.uid, n.type = row.type, "
                "n.ds = $ds, n.run_id = $run",
                rows=rows,
                ds=dataset,
                run=run_id,
            )
        tx.run(
            "MATCH (n:Entity {ds: $ds}) MATCH (t:EntityType {name: n.type}) "
            "MERGE (n)-[:INSTANCE_OF]->(t)",
            ds=dataset,
        )
        for rel, rows in by_rel.items():
            tx.run(
                f"UNWIND $rows AS row MATCH (a:Entity {{key: row.a}}), (b:Entity {{key: row.b}}) "
                f"CREATE (a)-[:{rel}]->(b)",
                rows=rows,
            )

    # --- reading -----------------------------------------------------------------------

    def overview(self, dataset: str) -> dict[str, Any]:
        with self._need().session() as session:
            nodes = session.run(
                "MATCH (n:Entity {ds: $ds}) RETURN n.type AS type, count(*) AS n ORDER BY n DESC",
                ds=dataset,
            ).data()
            edges = session.run(
                "MATCH (:Entity {ds: $ds})-[r]->(:Entity {ds: $ds}) "
                "RETURN type(r) AS type, count(*) AS n ORDER BY n DESC",
                ds=dataset,
            ).data()
            ontology = session.run(
                "MATCH (e:EntityType) OPTIONAL MATCH (e)-[:BACKED_BY]->(t:Table) "
                "RETURN e.name AS name, e.source AS source, e.props AS props, "
                "collect(t.name) AS tables ORDER BY name"
            ).data()
            relations = session.run(
                "MATCH (a:EntityType)-[r:RELATES]->(b:EntityType) "
                "RETURN a.name AS from, r.name AS name, b.name AS to, r.meaning AS meaning "
                "ORDER BY name"
            ).data()
            areas = session.run(
                "MATCH (b:BusinessArea)-[:HAS_SUBJECT_AREA]->(s:SubjectArea) "
                "RETURN b.name AS business, s.name AS subject, s.key AS key ORDER BY business, subject"
            ).data()
            kpis = session.run(
                "MATCH (k:KPI {ds: $ds}) RETURN k.status AS status, count(*) AS n",
                ds=dataset,
            ).data()
        return {
            "nodes": nodes,
            "edges": edges,
            "ontology": ontology,
            "relations": relations,
            "areas": areas,
            "kpis": kpis,
        }

    def lineage(self, dataset: str, kpi_id: str) -> dict[str, Any]:
        """What a KPI is built from: its tables, the entity types behind them and its area."""
        with self._need().session() as session:
            rows = session.run(
                "MATCH (k:KPI {key: $key}) "
                "OPTIONAL MATCH (k)-[:DERIVED_FROM]->(t:Table) "
                "OPTIONAL MATCH (e:EntityType)-[:BACKED_BY]->(t) "
                "OPTIONAL MATCH (k)-[:IN_SUBJECT_AREA]->(s:SubjectArea)<-[:HAS_SUBJECT_AREA]-(b:BusinessArea) "
                "RETURN k.name AS kpi, collect(DISTINCT t.name) AS tables, "
                "collect(DISTINCT e.name) AS entities, s.name AS subject, b.name AS business",
                key=f"{dataset}:{kpi_id}",
            ).single()
        if rows is None or rows["kpi"] is None:
            return {}
        return dict(rows)

    def scope_graph(self, dataset: str, area_keys: list[str]) -> dict[str, Any]:
        """The lineage of what a canvas serves, for drawing: Business Area -> Subject Area ->
        KPIs -> the tables they are derived from -> the entity types behind those tables."""
        nodes: dict[str, dict[str, Any]] = {}
        edges: list[dict[str, str]] = []

        def node(uid: str, label: str, kind: str, **more: Any) -> str:
            nodes.setdefault(uid, {"id": uid, "label": label, "type": kind, **more})
            return uid

        def edge(a: str, b: str, rel: str) -> None:
            edges.append({"from": a, "to": b, "rel": rel})

        with self._need().session() as session:
            for r in session.run(
                "MATCH (b:BusinessArea)-[:HAS_SUBJECT_AREA]->(s:SubjectArea) WHERE s.key IN $keys "
                "RETURN b.key AS b, b.name AS bn, s.key AS s, s.name AS sn",
                keys=area_keys,
            ):
                edge(
                    node(f"ba:{r['b']}", r["bn"], "business"),
                    node(f"sa:{r['s']}", r["sn"], "subject"),
                    "HAS_SUBJECT_AREA",
                )
            for r in session.run(
                "MATCH (s:SubjectArea)-[:USES_TABLE]->(t:Table) WHERE s.key IN $keys "
                "RETURN s.key AS s, t.name AS t",
                keys=area_keys,
            ):
                edge(f"sa:{r['s']}", node(f"t:{r['t']}", r["t"], "table"), "USES_TABLE")
            for r in session.run(
                "MATCH (k:KPI {ds: $ds})-[:IN_SUBJECT_AREA]->(s:SubjectArea) WHERE s.key IN $keys "
                "RETURN k.id AS id, k.name AS name, k.status AS status, s.key AS s",
                ds=dataset,
                keys=area_keys,
            ):
                edge(
                    node(f"k:{r['id']}", r["name"], "kpi", status=r["status"]),
                    f"sa:{r['s']}",
                    "IN_SUBJECT_AREA",
                )
            for r in session.run(
                "MATCH (k:KPI {ds: $ds})-[:IN_SUBJECT_AREA]->(s:SubjectArea), (k)-[:DERIVED_FROM]->(t:Table) "
                "WHERE s.key IN $keys RETURN k.id AS id, t.name AS t",
                ds=dataset,
                keys=area_keys,
            ):
                edge(
                    f"k:{r['id']}", node(f"t:{r['t']}", r["t"], "table"), "DERIVED_FROM"
                )
            tables = [n["label"] for n in nodes.values() if n["type"] == "table"]
            for r in session.run(
                "MATCH (e:EntityType)-[:BACKED_BY]->(t:Table) WHERE t.name IN $tables "
                "RETURN e.name AS e, t.name AS t",
                tables=tables,
            ):
                edge(node(f"e:{r['e']}", r["e"], "entity"), f"t:{r['t']}", "BACKED_BY")
        seen: set[tuple[str, str, str]] = set()
        unique = []
        for e in edges:
            key = (e["from"], e["to"], e["rel"])
            if key not in seen:
                seen.add(key)
                unique.append(e)
        return {"nodes": list(nodes.values()), "edges": unique}

    def neighbors(self, dataset: str, uid: str, limit: int = 60) -> dict[str, Any]:
        with self._need().session() as session:
            data = session.run(
                "MATCH (n:Entity {key: $key})-[r]-(m:Entity) "
                "RETURN n.type AS ntype, type(r) AS rel, startNode(r) = n AS outgoing, "
                "m.uid AS uid, m.type AS type, properties(m) AS props LIMIT $limit",
                key=f"{dataset}:{uid}",
                limit=limit,
            ).data()
        return {"id": uid, "neighbours": data}
