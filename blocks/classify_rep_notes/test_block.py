from __future__ import annotations

import json
from pathlib import Path

from contract.block import make_context
from contract.store import Store

from .block import ClassifyRepNotes, ClassifyRepNotesInput

POOL = json.loads(
    (
        Path(__file__).resolve().parents[2] / "data" / "templates" / "notes.json"
    ).read_text(encoding="utf-8")
)


def flags(*notes: str):  # type: ignore[no-untyped-def]
    store = Store()
    rows = [
        {
            "visit_id": f"V{i:05d}",
            "store_id": "S001",
            "date": "2026-03-05",
            "rep_notes": note,
        }
        for i, note in enumerate(notes, start=1)
    ]
    store.load_rows("raw.visits", rows)
    store.write("clean.visits", store.query("SELECT * FROM raw.visits"))
    out = (
        ClassifyRepNotes()
        .run(ClassifyRepNotesInput(), make_context(store=store))
        .output
    )
    return {f.visit_id: f for f in out.note_flags}, out


def test_every_override_phrase_in_the_pool_is_caught_with_the_right_mechanic() -> None:
    for phrase in POOL["override_display"]:
        got, _ = flags(phrase)
        assert got["V00001"].denies_display and not got["V00001"].denies_price, phrase
    for phrase in POOL["override_price"]:
        got, _ = flags(phrase)
        assert got["V00001"].denies_price and not got["V00001"].denies_display, phrase


def test_notes_that_do_not_deny_are_not_flagged() -> None:
    harmless = (
        POOL["pos_display"]
        + POOL["pos_price"]
        + POOL["pos_shelf"]
        + POOL["neutral"]
        + POOL["decoy_neg"]
        + POOL["decoy_shelf_low"]
        + POOL["oos_notes"]
        + ["display looks good, no issues", "no damage to the display"]
    )
    got, out = flags(*harmless)
    assert got == {}, {k: v.quote for k, v in got.items()}
    assert out.notes_read == len(harmless)


def test_wording_that_may_or_may_not_deny_is_unclear_not_decided() -> None:
    got, out = flags("display partly built, rest missing", "end-cap maybe not set up")
    assert all(f.unclear and not f.denies_display for f in got.values())
    assert out.unclear == 2


def test_one_note_can_deny_both_and_keeps_the_quote() -> None:
    got, _ = flags("no end-cap set up; regular price on shelf")
    flag = got["V00001"]
    assert flag.denies_display and flag.denies_price
    assert flag.quote == "no end-cap set up"


def test_a_visit_without_a_note_is_skipped() -> None:
    store = Store()
    store.load_rows(
        "raw.visits",
        [
            {
                "visit_id": "V00001",
                "store_id": "S001",
                "date": "2026-03-05",
                "rep_notes": None,
            },
            {
                "visit_id": "V00002",
                "store_id": "S001",
                "date": "2026-03-05",
                "rep_notes": "no display",
            },
        ],
    )
    store.write("clean.visits", store.query("SELECT * FROM raw.visits"))
    out = (
        ClassifyRepNotes()
        .run(ClassifyRepNotesInput(), make_context(store=store))
        .output
    )
    assert [f.visit_id for f in out.note_flags] == ["V00002"] and out.notes_read == 1
