"""The noisy copy changes only reference text, keeps the key, and is repeatable."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from research.experiments.noisy_data import noisy_copy

HEADER = [
    "deduction_id", "retailer_id", "invoice_id", "date", "period_start",
    "period_end", "amount", "stores_cited", "reference_text",
]  # fmt: skip


def make_source(root: Path) -> Path:
    src = root / "src"
    (src / "_key").mkdir(parents=True)
    (src / "_key" / "answer_key.json").write_text('{"records": {}}', encoding="utf-8")
    (src / "meta.json").write_text('{"statement": 3}', encoding="utf-8")
    rows = []
    for n in range(1, 61):
        did = f"D{n:04d}"
        rows.append([
            did, "R01", f"INV-{n}", "2026-02-01", "2026-01-01", "2026-01-31",
            "1000.00", "S001", f"promo support Agmt A{n:03d} January 2026 inv INV-{n}",
        ])  # fmt: skip
    rows.append(["D0099", "R01", "INV-99", "2026-02-01", "2026-01-01", "2026-01-31",
                 "50.00", "S001", "trade promo January 2026 shelf"])  # fmt: skip
    with (src / "deductions.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(HEADER)
        writer.writerows(rows)
    return src


def read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_only_reference_text_changes_and_the_key_is_copied(tmp_path: Path) -> None:
    src = make_source(tmp_path)
    counts = noisy_copy(src, tmp_path / "out")
    before, after = (
        read(src / "deductions.csv"),
        read(tmp_path / "out" / "deductions.csv"),
    )
    assert len(before) == len(after) == counts["deductions"] == 61
    assert counts["name_an_agreement"] == 60
    assert 10 <= counts["changed"] <= 45  # about half of those that name one
    for a, b in zip(before, after, strict=True):
        assert {k: v for k, v in a.items() if k != "reference_text"} == {
            k: v for k, v in b.items() if k != "reference_text"
        }
    assert [r["reference_text"] for r in before if r["deduction_id"] == "D0099"] == [
        r["reference_text"] for r in after if r["deduction_id"] == "D0099"
    ]
    assert (tmp_path / "out" / "_key" / "answer_key.json").read_text(
        encoding="utf-8"
    ) == ('{"records": {}}')
    assert (tmp_path / "out" / "meta.json").exists()


def test_the_same_source_gives_the_same_copy(tmp_path: Path) -> None:
    src = make_source(tmp_path)
    noisy_copy(src, tmp_path / "one")
    noisy_copy(src, tmp_path / "two")
    assert (tmp_path / "one" / "deductions.csv").read_bytes() == (
        tmp_path / "two" / "deductions.csv"
    ).read_bytes()


def test_refuses_the_same_folder_and_a_folder_with_no_deductions(
    tmp_path: Path,
) -> None:
    src = make_source(tmp_path)
    with pytest.raises(ValueError, match="different folder"):
        noisy_copy(src, src)
    with pytest.raises(ValueError, match="no deductions.csv"):
        noisy_copy(tmp_path / "missing", tmp_path / "out")
