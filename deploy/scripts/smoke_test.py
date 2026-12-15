#!/usr/bin/env python3
"""Smoke test for a deployed ShelfGuard. Standard library only.

Basic (about 10 seconds, no model calls):
    health, front end, sign-in, warehouse, Neo4j (when it is deployed)

With --run (minutes, uses the deployment's model, so it costs a little):
    starts a dry-run "test" run on the active dataset, waits for it, then checks the
    properties the statement scores. It never files anything: a test run is a dry run.

The password comes from the SMOKE_PASSWORD environment variable, never from the command line.
Exit code 0 = every check passed, 1 = a check failed.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any

HEADERS = {"x-requested-with": "shelfguard", "content-type": "application/json"}
# Statement 3: at least 60% of the 120 planted invalid and partial deductions are filed
# automatically. This floor is only meaningful for the seed-42 dataset the image ships with.
DEFAULT_MIN_AUTO_FILED = 72

failures: list[str] = []


def ok(name: str, detail: str = "") -> None:
    print(f"OK   {name}" + (f"  ({detail})" if detail else ""))


def fail(name: str, detail: str = "") -> None:
    failures.append(name)
    print(f"FAIL {name}" + (f"  ({detail})" if detail else ""))


class Client:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(jar)
        )

    def call(self, method: str, path: str, body: Any = None, timeout: int = 60) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            self.base + path, data=data, method=method, headers=HEADERS
        )
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                text = resp.read().decode()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode()[:200]
            raise RuntimeError(f"{method} {path} -> {exc.code} {detail}") from exc
        return json.loads(text) if text else None


def basic_checks(client: Client, email: str, password: str, need_neo4j: bool) -> bool:
    try:
        health = client.call("GET", "/api/health")
        ok("health", health.get("status", "")) if health.get(
            "status"
        ) == "ok" else fail("health", str(health))
        who = client.call(
            "POST", "/api/auth/login", {"email": email, "password": password}
        )
        ok("sign-in", who.get("role", ""))
        status = client.call("GET", "/api/insights/status")
    except (RuntimeError, urllib.error.URLError, OSError) as exc:
        fail("basic checks", str(exc))
        return False
    wh = status.get("warehouse", {})
    ok("warehouse connected") if wh.get("connected") else fail(
        "warehouse connected", wh.get("detail", "")
    )
    graph = status.get("neo4j", {})
    if graph.get("connected"):
        ok("neo4j connected", f"{graph.get('nodes')} nodes")
    elif need_neo4j:
        fail("neo4j connected", graph.get("detail", ""))
    return not failures


def run_checks(client: Client, min_auto_filed: int, timeout_s: int) -> None:
    # The active dataset, as the Studio's Configure screen reports it
    configured = client.call("GET", "/api/studio/configure")["datasets"]
    active = next((d for d in configured if d.get("active")), None)
    if active is None:
        fail("an active dataset is set")
        return
    dataset = {"id": active["id"], "name": active["name"]}
    expected = active["rows"]["deductions"]
    print(
        f"     dataset {dataset['name']}: {expected} deductions; starting a dry-run test run"
    )
    try:
        run = client.call(
            "POST", "/api/runs", {"dataset_id": dataset["id"], "mode": "test"}
        )
    except RuntimeError as exc:
        fail("start test run", str(exc))
        return
    deadline = time.monotonic() + timeout_s
    last = ""
    while run["status"] in ("queued", "running") and time.monotonic() < deadline:
        time.sleep(10)
        run = client.call("GET", f"/api/runs/{run['id']}")
        line = f"{run['status']} {run['steps_done']}/{run['steps_total']} {run.get('current_step') or ''}"
        if line != last:
            print(f"     {line}")
            last = line
    if run["status"] != "ok":
        fail("run finished ok", f"status {run['status']}; errors {run.get('errors')}")
        return
    ok(
        "run finished ok",
        f"{run['steps_done']}/{run['steps_total']} steps in {run['runtime_s']}s",
    )
    (ok if run["steps_done"] == run["steps_total"] else fail)("every step ran")
    (ok if run["complete"] else fail)("run complete")

    summary = run.get("summary") or {}
    (ok if summary.get("valid_auto_filed") == 0 else fail)(
        "no valid deduction filed",
        f"valid_auto_filed={summary.get('valid_auto_filed')}",
    )
    (ok if summary.get("auto_filed_without_citation") == 0 else fail)(
        "every auto filing cites evidence",
        f"without_citation={summary.get('auto_filed_without_citation')}",
    )
    total = client.call("GET", f"/api/runs/{run['id']}/findings?limit=1")["total"]
    (ok if total == expected else fail)(
        "a finding for every deduction", f"{total}/{expected}"
    )
    bad = client.call(
        "GET", f"/api/runs/{run['id']}/findings?finding=valid&route=auto_filed&limit=1"
    )["total"]
    (ok if bad == 0 else fail)("findings: valid and auto_filed together", str(bad))
    filed = client.call(
        "GET", f"/api/runs/{run['id']}/findings?route=auto_filed&limit=1"
    )["total"]
    (ok if filed >= min_auto_filed else fail)(
        "auto-filed above the pass-test floor", f"{filed} >= {min_auto_filed}"
    )
    placeholder = " (placeholder price)" if run.get("price_is_placeholder") else ""
    print(
        f"     model {run.get('model')}: {run.get('model_calls')} calls, "
        f"${run.get('cost_usd')}{placeholder}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("url")
    parser.add_argument("--email", required=True)
    parser.add_argument("--require-neo4j", action="store_true")
    parser.add_argument(
        "--run", action="store_true", help="also start a dry-run test run"
    )
    parser.add_argument("--min-auto-filed", type=int, default=DEFAULT_MIN_AUTO_FILED)
    parser.add_argument("--run-timeout-min", type=int, default=45)
    args = parser.parse_args()

    password = os.environ.get("SMOKE_PASSWORD", "")
    if not password:
        print("Set SMOKE_PASSWORD (the admin password) in the environment.")
        return 1
    client = Client(args.url)
    if basic_checks(client, args.email, password, args.require_neo4j) and args.run:
        run_checks(client, args.min_auto_filed, args.run_timeout_min * 60)
    print()
    if failures:
        print(f"{len(failures)} check(s) failed: {', '.join(failures)}")
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
