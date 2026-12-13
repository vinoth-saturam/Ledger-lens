"""The canvas as the thing that runs.

The Studio saves the flow a person drew: cards and the connections between them, each
connection firing on success, failure or completion. This turns that drawing into the
step list the engine runs (usecase/run.py), so what is on the canvas is what runs:

  - a pipeline card (type sg-<step>) is that step of usecase.yaml, with its block's settings
  - a core card (type core-<block>, see blocks/layers.yaml) is that block, with the card's settings
  - a connection becomes "this step follows that one, on success / failure / completion"
  - a card nothing leads to from the trigger does not run
  - the analyst queue card is a place on the canvas, not a step

Pure functions over plain dicts: no database, no files except the block manifests.
"""

from __future__ import annotations

from typing import Any

from service.config import ROOT
from usecase.run import load_block

PIPELINE = "sg-"
CORE = "core-"
QUEUE = "sg-queue"
WHEN = {
    "out": "success",
    "fail": "failure",
    "done": "completion",
    "yes": "true",
    "no": "false",
}


def step_of(node: dict[str, Any], known: set[str]) -> str | None:
    """The step id a card stands for: its step in usecase.yaml, its own id for a core card."""
    kind = str(node.get("type", ""))
    if kind == QUEUE:
        return None
    if kind.startswith(PIPELINE) and kind[len(PIPELINE) :] in known:
        return kind[len(PIPELINE) :]
    if kind.startswith(CORE):
        return str(node["id"])
    return None


def upload_dataset_id(graph: dict[str, Any] | None) -> int | None:
    """The uploaded dataset wired between Trigger and Load the data, if any.

    An Upload file card elsewhere on the canvas cannot change what a run reads.
    """
    if not graph:
        return None
    nodes = {str(n.get("id")): n for n in graph.get("nodes", []) if not n.get("off")}
    edges = [
        e
        for e in graph.get("edges", [])
        if e.get("from") in nodes and e.get("to") in nodes
    ]
    reached = {ident for ident, node in nodes.items() if node.get("type") == "trigger"}
    changed = True
    while changed:
        before = len(reached)
        reached.update(e["to"] for e in edges if e["from"] in reached)
        changed = len(reached) != before
    load = {
        ident
        for ident, node in nodes.items()
        if node.get("type") == "sg-load" and ident in reached
    }
    upstream = set(load)
    changed = True
    while changed:
        before = len(upstream)
        upstream.update(
            e["from"] for e in edges if e["to"] in upstream and e["from"] in reached
        )
        changed = len(upstream) != before
    uploads = [
        nodes[ident] for ident in upstream if nodes[ident].get("type") == "upload"
    ]
    if not uploads:
        return None
    if len(uploads) != 1:
        raise ValueError("Connect only one Upload file card before Load the data")
    value = (uploads[0].get("config") or {}).get("datasetId")
    if type(value) is not int or value <= 0:
        raise ValueError(
            "Upload file is connected to Load the data but has no uploaded dataset"
        )
    return value


def coerce(block: str, config: dict[str, Any]) -> dict[str, Any]:
    """A card's settings as the block takes them. Empty means the block's default."""
    manifest = load_block(ROOT / "blocks", block).manifest
    found: dict[str, Any] = {}
    for key, spec in manifest.settings.items():
        value = config.get(key)
        if value in (None, "", []):
            continue
        default = spec.default
        if isinstance(default, bool):
            value = (
                str(value).lower() == "true" if not isinstance(value, bool) else value
            )
        elif isinstance(default, int):
            value = int(value)
        elif isinstance(default, float):
            value = float(value)
        elif isinstance(default, list):
            value = [str(v) for v in (value if isinstance(value, list) else [value])]
        else:
            value = str(value)
        found[key] = value
    return found


def flow_steps(
    steps: list[dict[str, Any]], graph: dict[str, Any], until: str | None = None
) -> list[dict[str, Any]]:
    """usecase.yaml's steps rebuilt from the canvas, in an order every step follows the steps it needs.

    until: a step id (or a core card's id); only that step and what leads to it run.
    Raises ValueError when the drawing loops back on itself.
    """
    by_id = {s["id"]: s for s in steps}
    nodes = [n for n in graph.get("nodes", []) if not n.get("off")]
    card = {n["id"]: n for n in nodes}
    sid = {n["id"]: step_of(n, set(by_id)) for n in nodes}
    edges = [
        e
        for e in graph.get("edges", [])
        if e.get("from") in card and e.get("to") in card
    ]

    # Reached from a trigger: the cards that run
    reached = {n["id"] for n in nodes if n.get("type") == "trigger"}
    grew = True
    while grew:
        grew = False
        for e in edges:
            if e["from"] in reached and e["to"] not in reached:
                reached.add(e["to"])
                grew = True
    runs = [n["id"] for n in nodes if sid[n["id"]] and n["id"] in reached]

    follows: dict[str, list[dict[str, str]]] = {c: [] for c in runs}
    for e in edges:
        a, b = e["from"], e["to"]
        if b in follows and sid.get(a):
            follows[b].append(
                {"step": str(sid[a]), "when": WHEN.get(e.get("port", "out"), "success")}
            )
    # Only what leads to the step asked for
    if until:
        wanted = {c for c in runs if sid[c] == until}
        queue = list(wanted)
        while queue:
            for dep in follows[queue.pop()]:
                for c in runs:
                    if sid[c] == dep["step"] and c not in wanted:
                        wanted.add(c)
                        queue.append(c)
        runs = [c for c in runs if c in wanted]

    # Order: a step comes after the steps it follows; ties keep usecase.yaml's order
    rank = {s["id"]: i for i, s in enumerate(steps)}
    order: list[str] = []
    placed: set[str] = set()
    pending = sorted(runs, key=lambda c: (rank.get(str(sid[c]), len(rank)), c))
    while pending:
        ready = [c for c in pending if all(d["step"] in placed for d in follows[c])]
        if not ready:
            raise ValueError("the flow loops back on itself")
        order.append(ready[0])
        placed.add(str(sid[ready[0]]))
        pending.remove(ready[0])

    out: list[dict[str, Any]] = []
    for c in order:
        step_id = str(sid[c])
        after = [d for d in follows[c] if d["step"] in placed]
        if step_id in by_id:
            # An input that reads a step this flow does not run is left out: a block that can do without
            # it (the revenue ranking, when one of the steps it ranks is not drawn) uses its default
            given = {
                k: v
                for k, v in (by_id[step_id].get("inputs") or {}).items()
                if not (
                    isinstance(v, str)
                    and v.startswith("$")
                    and v[1:].split(".")[0] in by_id
                    and v[1:].split(".")[0] not in placed
                )
            }
            out.append(
                {
                    **by_id[step_id],
                    **({"inputs": given} if "inputs" in by_id[step_id] else {}),
                    "after": after,
                }
            )
        else:
            block = str(card[c]["type"])[len(CORE) :]
            out.append(
                {
                    "id": step_id,
                    "block": block,
                    "settings": coerce(block, card[c].get("config") or {}),
                    "carry": True,
                    "after": after,
                }
            )
    return out
