from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pytest

from contract.block import BlockContext, make_context
from contract.store import Store

from .block import FileDisputes, FileDisputesInput, FileDisputesOutput

AGREEMENT = {
    "agreement_id": "A001",
    "promo_code": "UTE7860",
    "start": dt.date(2026, 1, 1),
    "end": dt.date(2026, 6, 30),
    "monthly_fee": 100000.0,
    "threshold_pct": 50.0,
    "source_file": {"monthly_fee": "A001", "end": "A001_amend_1"},
}


def rec(did: str, route: str = "auto_filed", **kw: Any) -> dict[str, Any]:
    return {
        "deduction_id": did,
        "retailer_id": "R01",
        "month": "2026-03",
        "date": dt.date(2026, 4, 10),
        "agreement_ids": ["A001"],
        "finding": "partial",
        "reason": "over_fee",
        "disputable_amount": 70000.0,
        "route": route,
        "evidence": [
            {"source": "agreements", "id": "A001", "quote": "Fee: 100000 per month."}
        ],
        "calculation": "170000.00 - 100000.00 = 70000.00",
        **kw,
    }


def make_store(history: list[dict[str, Any]] | None = None) -> Store:
    store = Store()
    store.meta = {"as_of_date": "2026-12-15"}
    store.write(
        "clean.deductions",
        [
            {
                "deduction_id": d,
                "retailer_id": "R01",
                "invoice_id": "INV-100001",
                "date": dt.date(2026, 4, 10),
                "period_start": dt.date(2026, 3, 1),
                "period_end": dt.date(2026, 3, 31),
                "amount": 170000.0,
                "stores_cited": "S001",
                "reference_text": "co-op fee A001",
            }
            for d in ("D1", "D2", "D3", "D4")
        ],
    )
    if history:
        store.load_rows("raw.dispute_history", history)
    return store


def run(records: list[dict[str, Any]], ctx: BlockContext) -> FileDisputesOutput:
    payload = FileDisputesInput.model_validate(
        {"records": records, "agreements": [AGREEMENT]}
    )
    return FileDisputes().run(payload, ctx).output


def live(tmp_path: Path, store: Store | None = None) -> BlockContext:
    return make_context(store=store or make_store(), dry_run=False, outbox_dir=tmp_path)


RECORDS = [
    rec("D1"),
    rec(
        "D2",
        "analyst",
        finding="no_agreement",
        reason="",
        disputable_amount=0.0,
        exception="NO_AGREEMENT",
    ),
    rec("D3", "none", finding="valid", reason="", disputable_amount=0.0),
]


def test_a_dry_run_writes_nothing_but_plans_the_files(tmp_path: Path) -> None:
    ctx = make_context(store=make_store(), dry_run=True, outbox_dir=tmp_path)
    out = run(RECORDS, ctx)
    assert list(tmp_path.iterdir()) == []
    assert out.filed[0].pack_file == "dispute_D1.md"
    planned = [e.target for e in (ctx.outbox.events if ctx.outbox else [])]
    assert any(t.endswith("dispute_D1.md") for t in planned) and any(
        t.endswith("analyst_queue.csv") for t in planned
    )


def test_a_live_run_writes_one_pack_per_filing_and_the_queue(tmp_path: Path) -> None:
    out = run(RECORDS, live(tmp_path))
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "analyst_queue.csv",
        "dispute_D1.md",
    ]
    assert (out.queued, len(out.filed)) == (1, 1)
    pack = (tmp_path / "dispute_D1.md").read_text(encoding="utf-8")
    assert (
        "Fee: 100000 per month." in pack and "70000.00" in pack and "INV-100001" in pack
    )
    assert "A001_amend_1" in pack  # the file that set a term is named
    queue = (tmp_path / "analyst_queue.csv").read_text(encoding="utf-8").splitlines()
    assert queue[0].startswith("deduction_id,") and queue[1].startswith(
        "D2,R01,2026-03,no_agreement"
    )
    assert queue[1].endswith(",NO_AGREEMENT,249,A001")  # 10 Apr to 15 Dec


def test_a_valid_deduction_routed_to_auto_filed_is_refused(tmp_path: Path) -> None:
    bad = rec("D1", finding="valid", reason="", disputable_amount=0.0)
    with pytest.raises(RuntimeError, match="refusing to file"):
        run([bad], live(tmp_path))
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(RuntimeError, match="with an exception"):
        run([rec("D1", exception="AGENT_CAP")], live(tmp_path))


def test_the_idempotency_key_is_stable_and_changes_with_the_amount(
    tmp_path: Path,
) -> None:
    a = run([rec("D1")], live(tmp_path)).filed[0].idempotency_key
    b = run([rec("D1")], live(tmp_path)).filed[0].idempotency_key
    c = (
        run([rec("D1", disputable_amount=70000.01)], live(tmp_path))
        .filed[0]
        .idempotency_key
    )
    assert a == b and a != c


def test_a_rerun_overwrites_the_pack_instead_of_adding_a_second(tmp_path: Path) -> None:
    run([rec("D1")], live(tmp_path))
    run([rec("D1")], live(tmp_path))
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "analyst_queue.csv",
        "dispute_D1.md",
    ]


def test_history_stops_a_deduction_being_filed_or_queued_twice(tmp_path: Path) -> None:
    history = [
        {"deduction_id": "D1", "status": "filed"},
        {"deduction_id": "D2", "status": "withdrawn"},
        {"deduction_id": "D4", "status": "open"},  # open is not closed
    ]
    out = run(RECORDS + [rec("D4")], live(tmp_path, make_store(history)))
    assert [f.deduction_id for f in out.filed] == ["D4"]
    assert out.already_handled == 2 and out.queued == 0
