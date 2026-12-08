from __future__ import annotations

from pathlib import Path

from contract.block import make_context

from .block import RecordDisputeRollback, RecordDisputeRollbackInput

FILED = [
    {
        "deduction_id": "D2",
        "retailer_id": "R01",
        "amount": 5.0,
        "pack_file": "dispute_D2.md",
        "idempotency_key": "k2",
    },
    {
        "deduction_id": "D1",
        "retailer_id": "R01",
        "amount": 9.0,
        "pack_file": "dispute_D1.md",
        "idempotency_key": "k1",
    },
]


def run(ctx_dry: bool, tmp_path: Path):  # type: ignore[no-untyped-def]
    ctx = make_context(dry_run=ctx_dry, outbox_dir=tmp_path)
    payload = RecordDisputeRollbackInput.model_validate({"filed": FILED})
    return RecordDisputeRollback().run(payload, ctx).output


def test_one_row_per_filing_with_the_same_key_and_the_withdraw_action(
    tmp_path: Path,
) -> None:
    out = run(False, tmp_path)
    assert [
        (r.deduction_id, r.idempotency_key, r.reverse_action) for r in out.rollback
    ] == [
        ("D1", "k1", "withdraw_dispute"),
        ("D2", "k2", "withdraw_dispute"),
    ]
    text = (tmp_path / "rollback.csv").read_text(encoding="utf-8").splitlines()
    assert text[0] == "deduction_id,pack_file,reverse_action,idempotency_key"
    assert text[1] == "D1,dispute_D1.md,withdraw_dispute,k1" and len(text) == 3


def test_a_dry_run_writes_no_file(tmp_path: Path) -> None:
    out = run(True, tmp_path)
    assert len(out.rollback) == 2 and list(tmp_path.iterdir()) == []


def test_no_filings_gives_no_rows(tmp_path: Path) -> None:
    ctx = make_context(dry_run=False, outbox_dir=tmp_path)
    out = RecordDisputeRollback().run(RecordDisputeRollbackInput(filed=[]), ctx).output
    assert out.rollback == []
