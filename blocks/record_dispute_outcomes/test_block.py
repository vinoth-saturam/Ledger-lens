from __future__ import annotations

from pathlib import Path
from typing import Any

from contract.block import make_context
from contract.store import Store

from .block import (
    RecordDisputeOutcomes,
    RecordDisputeOutcomesInput,
    RecordDisputeOutcomesOutput,
)


def rec(
    did: str, route: str, amount: float, finding: str = "partial"
) -> dict[str, Any]:
    return {
        "deduction_id": did,
        "retailer_id": "R01",
        "month": "2026-03",
        "agreement_ids": ["A001"],
        "finding": finding,
        "reason": "over_fee" if finding == "partial" else "",
        "disputable_amount": amount,
        "route": route,
    }


RECORDS = [
    rec("D1", "auto_filed", 70000.0),
    rec("D2", "analyst", 0.0, "no_agreement"),
    rec("D3", "none", 0.0, "valid"),
    rec("D4", "auto_filed", 30000.5),
]
FILED = [
    {
        "deduction_id": d,
        "retailer_id": "R01",
        "amount": a,
        "pack_file": f"dispute_{d}.md",
        "idempotency_key": "k",
    }
    for d, a in (("D1", 70000.0), ("D4", 30000.5))
]


def run(
    tmp_path: Path, *, dry_run: bool = True, history: list[dict[str, Any]] | None = None
) -> tuple[RecordDisputeOutcomesOutput, Store]:
    store = Store()
    store.meta = {"as_of_date": "2026-12-15"}
    if history:
        store.load_rows("raw.dispute_history", history)
    ctx = make_context(store=store, dry_run=dry_run, outbox_dir=tmp_path)
    payload = RecordDisputeOutcomesInput.model_validate(
        {"records": RECORDS, "filed": FILED}
    )
    return RecordDisputeOutcomes().run(payload, ctx).output, store


def test_filed_and_queued_are_in_the_ledger_and_not_disputed_are_not(
    tmp_path: Path,
) -> None:
    out, store = run(tmp_path)
    assert [(r.deduction_id, r.status) for r in out.ledger] == [
        ("D1", "filed"),
        ("D2", "queued"),
        ("D4", "filed"),
    ]
    table = store.query(
        "SELECT deduction_id, amount, status FROM kpi.dispute_ledger ORDER BY 1"
    )
    assert [(t["deduction_id"], t["status"]) for t in table] == [
        ("D1", "filed"),
        ("D2", "queued"),
        ("D4", "filed"),
    ]
    assert out.ledger[0].as_of_date.isoformat() == "2026-12-15"


def test_the_table_is_written_in_a_dry_run_but_the_file_only_in_a_live_run(
    tmp_path: Path,
) -> None:
    _, store = run(tmp_path, dry_run=True)
    assert (
        list(tmp_path.iterdir()) == []
        and store.query("SELECT count(*) AS n FROM kpi.dispute_ledger")[0]["n"] == 3
    )
    run(tmp_path, dry_run=False)
    text = (tmp_path / "ledger.csv").read_text(encoding="utf-8").splitlines()
    assert text[0].startswith("deduction_id,retailer_id,month") and text[1].startswith(
        "D1,R01,2026-03,A001,partial,over_fee,70000.00,auto_filed,filed,2026-12-15"
    )


def test_an_earlier_status_from_the_history_is_carried_over(tmp_path: Path) -> None:
    out, _ = run(
        tmp_path,
        history=[
            {"deduction_id": "D1", "status": "won"},
            {"deduction_id": "D2", "status": "garbage"},
        ],
    )
    status = {r.deduction_id: r.status for r in out.ledger}
    assert status == {"D1": "won", "D2": "queued", "D4": "filed"}


def test_the_summary_counts_and_sums_by_status(tmp_path: Path) -> None:
    out, _ = run(tmp_path)
    assert out.summary == (
        "Ledger: 2 filed (100,000.50), 1 queued (0.00); 1 deductions not disputed; 2 packs written this run"
    )


def test_no_disputes_gives_an_empty_ledger_table(tmp_path: Path) -> None:
    store = Store()
    store.meta = {"as_of_date": "2026-12-15"}
    payload = RecordDisputeOutcomesInput.model_validate(
        {"records": [rec("D3", "none", 0.0, "valid")], "filed": []}
    )
    out = (
        RecordDisputeOutcomes()
        .run(payload, make_context(store=store, outbox_dir=tmp_path))
        .output
    )
    assert (
        out.ledger == []
        and store.query("SELECT count(*) AS n FROM kpi.dispute_ledger")[0]["n"] == 0
    )
