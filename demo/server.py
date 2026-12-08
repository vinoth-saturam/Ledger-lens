"""A small local API so the Studio front end can run the real use case.

Standard library only, so nothing is added to the project's dependencies. This file
lives in demo/ and is not part of the product; it only calls `run_usecase` the way
the runner does and reports what comes back.

    uv run python demo/server.py            # http://127.0.0.1:8765

Endpoints (JSON, CORS open for the local dev server):
    GET  /api/state              the current or last run: status, step progress, log, cases
    POST /api/run                {"mode": "plan" | "file", "data_dir": "..."} starts a run
    POST /api/approve            {"answer": "yes" | "no"} answers a waiting approval
    GET  /api/scorecard          research/scorecard.md as text, if it exists
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from usecase.run import load_usecase, run_usecase  # noqa: E402


def load_env(path: Path) -> None:
    """Read .env the way `make` does, so the model settings apply. Values already set win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip().strip("\"'")
        if sep and key and not key.startswith("#") and value:
            os.environ.setdefault(key, value)


load_env(ROOT / ".env")

USECASE = ROOT / "usecase" / "usecase.yaml"
STEP_LINE = re.compile(r"^\[(\d+)/(\d+)\]\s+(\S+)\s+(\S+)\s+(\S+)\s*(.*)$")

LOCK = threading.Lock()
STATE: dict[str, Any] = {"status": "idle"}
ANSWER: dict[str, Any] = {"event": threading.Event(), "value": "no"}


def _steps_plan() -> list[dict[str, Any]]:
    """Every step of the use case, so the page can draw the flow before it runs."""
    return [
        {"id": s.id, "block": s.block or "approval", "status": "waiting"}
        for s in load_usecase(USECASE).steps
    ]


def _case(r: Any) -> dict[str, Any]:
    return {
        "deduction_id": r.deduction_id,
        "retailer": r.retailer_id,
        "date": str(r.date),
        "agreements": r.agreement_ids,
        "finding": r.finding,
        "reason": r.reason,
        "amount": r.disputable_amount,
        "route": r.route,
        "exception": r.exception,
        "decided_by": r.decided_by,
        "calculation": r.calculation,
        "evidence": [e.model_dump() for e in r.evidence],
    }


def _log(line: str) -> None:
    with LOCK:
        STATE.setdefault("log", []).append(line)
        m = STEP_LINE.match(line)
        if not m:
            return
        _, _, step_id, block, status, rest = m.groups()
        seconds = re.search(r"([\d.]+)s ", rest)
        for step in STATE.get("steps", []):
            if step["id"] == step_id:
                step["status"] = status
                step["seconds"] = float(seconds.group(1)) if seconds else 0.0
                step["detail"] = rest.strip()
        done = sum(1 for s in STATE["steps"] if s["status"] != "waiting")
        STATE["progress"] = done


def _ask(question: str) -> str:
    with LOCK:
        STATE["status"] = "waiting_approval"
        STATE["question"] = question.replace("APPROVAL:", "").strip()
    ANSWER["event"].clear()
    ANSWER["event"].wait(timeout=600)
    with LOCK:
        STATE["status"] = "running"
        STATE.pop("question", None)
    return str(ANSWER["value"])


def _work(mode: str, data_dir: str | None) -> None:
    started = time.perf_counter()
    try:
        result = run_usecase(
            USECASE,
            data_dir=Path(data_dir) if data_dir else None,
            dry_run=(mode == "plan"),
            approve="ask",
            log=_log,
            ask=_ask,
        )
    except Exception as exc:  # the page shows the failure instead of hanging
        with LOCK:
            STATE.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        return
    cases: list[dict[str, Any]] = []
    for r in getattr(result.outputs.get("cap"), "records", []):
        cases.append(_case(r))
    rec = result.record
    with LOCK:
        STATE.update(
            status=rec.status,
            error=rec.error,
            seconds=round(time.perf_counter() - started, 1),
            model=rec.model,
            cost_usd=rec.total_cost_usd,
            model_calls=rec.total_model_calls,
            total_cases=len(cases),
            valid=sum(1 for c in cases if c["finding"] == "valid"),
            auto_filed=sum(1 for c in cases if c["route"] == "auto_filed"),
            analyst=sum(1 for c in cases if c["route"] == "analyst"),
            # Valid deductions are not shown in the list, only counted.
            cases=[c for c in cases if c["route"] != "none"],
            filed=[f.model_dump() for f in getattr(result.outputs.get("file"), "filed", [])],
            record_path=str(result.record_path) if result.record_path else None,
        )
        for step in rec.steps:
            for s in STATE["steps"]:
                if s["id"] == step.step_id:
                    s["status"] = step.status
                    s["seconds"] = round(step.seconds, 2)
                    s["error"] = step.error


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: Any, kind: str = "application/json") -> None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "content-type")
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send(204, b"")

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/api/state":
            with LOCK:
                self._send(200, STATE)
        elif self.path == "/api/scorecard":
            path = ROOT / "research" / "scorecard.md"
            text = path.read_text(encoding="utf-8") if path.exists() else ""
            self._send(200, text.encode(), "text/plain; charset=utf-8")
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/api/run":
            with LOCK:
                if STATE.get("status") in ("running", "waiting_approval"):
                    self._send(409, {"error": "a run is already going"})
                    return
                mode = "file" if body.get("mode") == "file" else "plan"
                STATE.clear()
                STATE.update(
                    status="running",
                    mode=mode,
                    steps=_steps_plan(),
                    log=[],
                    progress=0,
                    started=time.time(),
                )
            threading.Thread(
                target=_work, args=(mode, body.get("data_dir")), daemon=True
            ).start()
            self._send(202, {"started": mode})
        elif self.path == "/api/approve":
            ANSWER["value"] = "yes" if body.get("answer") == "yes" else "no"
            ANSWER["event"].set()
            self._send(200, {"ok": True})
        else:
            self._send(404, {"error": "not found"})

    def log_message(self, *_: Any) -> None:
        pass


def main() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
    print("ShelfGuard demo API on http://127.0.0.1:8765  (Ctrl+C to stop)")
    server.serve_forever()


if __name__ == "__main__":
    main()
