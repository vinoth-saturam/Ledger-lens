from __future__ import annotations

from contract.block import make_context

from .block import ReadDeductionReferences, ReadDeductionReferencesInput


def test_matches_pass_through_and_unclear_ones_are_counted() -> None:
    inputs = ReadDeductionReferencesInput.model_validate(
        {
            "matches": [
                {
                    "deduction_id": "D0001",
                    "retailer_id": "R01",
                    "agreement_ids": ["A001"],
                    "method": "named_id",
                },
                {
                    "deduction_id": "D0002",
                    "retailer_id": "R01",
                    "agreement_ids": [],
                    "method": "none",
                    "unclear": True,
                    "candidates": ["A002"],
                },
            ],
            "agreements": [{"agreement_id": "A001", "retailer_id": "R01"}],
        }
    )
    result = ReadDeductionReferences().run(inputs, make_context())
    assert [m.deduction_id for m in result.output.matches] == ["D0001", "D0002"]
    assert result.output.still_unclear == 1
