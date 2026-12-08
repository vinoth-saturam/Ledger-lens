from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from contract.model import FakeModel
from contract.record import BlockRecord, ModelCall, RunRecord, StepRecord
from research import trace
from research.experiments import kpi_write
from tests.test_thin_chain import data_dir  # noqa: F401


def call(purpose: str, tokens_in: int = 100, tokens_out: int = 20) -> ModelCall:
    return ModelCall(
        provider="fake",
        model_id="fake",
        purpose=purpose,
        input_tokens=tokens_in,
        output_tokens=tokens_out,
        cost_usd=0.001,
    )


def record() -> RunRecord:
    def step(
        sid: str, block: str, seconds: float, calls: list[ModelCall]
    ) -> StepRecord:
        return StepRecord(
            step_id=sid,
            kind="block",
            block=block,
            status="ok",
            seconds=seconds,
            record=BlockRecord(
                block=block,
                dry_run=True,
                model_calls=calls,
                cost_usd=sum(c.cost_usd for c in calls),
            ),
        )

    return RunRecord(
        run_id="r",
        usecase="u",
        started_at=datetime.now(UTC),
        dry_run=True,
        approve_mode="auto",
        model="fake",
        data_dir=".",
        steps=[
            step("kpis", "compute_compliance_kpis", 5.0, []),
            step("refs", "read_deduction_references", 0.5, [call("read reference D1")]),
            step(
                "agent",
                "review_unclear_cases",
                2.0,
                [
                    call("agent step 1"),
                    call("agent step 2"),
                    call("agent step 1"),
                ],
            ),
        ],
    )


def test_there_is_a_span_per_block_per_agent_step_and_per_call() -> None:
    spans = trace.spans_from_record(record(), [0.5, 0.4, 0.3, 0.2])
    levels = [s.level for s in spans]
    assert levels.count("block") == 3
    assert levels.count("agent_step") == 3 and levels.count("call") == 1
    assert [s.seconds for s in spans if s.level != "block"] == [0.5, 0.4, 0.3, 0.2]


def test_agent_steps_are_grouped_into_cases_that_start_at_step_one() -> None:
    cases = trace.agent_cases(trace.spans_from_record(record()))
    assert [c["steps"] for c in cases] == [2, 1]


def test_the_trace_puts_the_slowest_block_first_with_its_share() -> None:
    text = "\n".join(trace.format_trace(trace.spans_from_record(record())))
    first = text.splitlines()[2]
    assert "kpis (compute_compliance_kpis)" in first and "67%" in first


def test_a_run_without_model_calls_says_so() -> None:
    rec = record()
    rec.steps = rec.steps[:1]
    text = "\n".join(trace.format_trace(trace.spans_from_record(rec)))
    assert "No model calls in this run" in text


def test_time_calls_times_each_model_call_in_order() -> None:
    model = FakeModel(["a", "b"])
    latencies = trace.time_calls(model)
    model.complete([{"role": "user", "content": "hi"}], purpose="one")
    model.complete([{"role": "user", "content": "hi"}], purpose="two")
    assert len(latencies) == len(model.calls) == 2
    assert all(x >= 0 for x in latencies)


def test_the_trace_command_reads_a_run_record_file(tmp_path: Path) -> None:
    path = tmp_path / "2026-01-01.json"
    path.write_text(record().model_dump_json(), encoding="utf-8")
    loaded = RunRecord.model_validate(json.loads(path.read_text(encoding="utf-8")))
    assert trace.format_trace(trace.spans_from_record(loaded))


def test_the_faster_write_changes_no_table_and_is_faster(data_dir: Path) -> None:  # noqa: F811
    before = kpi_write.measure(data_dir, bulk=False)
    after = kpi_write.measure(data_dir, bulk=True)
    assert kpi_write.identical(before, after)
    assert after.seconds < before.seconds
