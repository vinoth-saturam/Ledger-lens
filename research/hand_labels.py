"""Pick the 100 deductions to label by hand, and compare the labels with the generator.

    python research/hand_labels.py pick    --data data/out [--seed 1] [--out research/hand_labels.csv]
    python research/hand_labels.py compare --data data/out [--file research/hand_labels.csv]

`pick` uses the answer key only to make sure the set covers every finding, every tag, at
least 30 deductions that name neither an id nor a code, and at least 15 tagged
notes_contradict (data/SCHEMA.md section 11). It writes only the deduction ids: the labeller
must not see the key, so the generator columns stay empty.

The labeller fills human_agreement_ids (pipe-separated agreement ids; write none if no agreement matches;
leave it empty only while a row is still unlabelled) and
human_contradict_visit_ids (pipe-separated visit ids whose note overrides a true checkbox
for the matched agreement's mechanic), using only the data files, never _key/.

`compare` then fills generator_agreement_ids, ids_agree, generator_notes_contradict,
notes_agree. Fill `cause` by hand wherever a row disagrees.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
import sys
from collections import defaultdict
from pathlib import Path

COLUMNS = [
    "deduction_id",
    "human_agreement_ids",
    "generator_agreement_ids",
    "ids_agree",
    "human_contradict_visit_ids",
    "generator_notes_contradict",
    "notes_agree",
    "cause",
]
ID_RE = re.compile(r"(?<![A-Za-z0-9])[Aa]-?\d{3}(?![A-Za-z0-9])")
CODE_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{3}-?\d{4}(?![A-Za-z0-9])")


def load(data: Path) -> tuple[dict[str, dict[str, object]], dict[str, dict[str, str]]]:
    key = json.loads((data / "_key" / "answer_key.json").read_text(encoding="utf-8"))
    recs = {r["deduction_id"]: r for r in key["records"]["deductions"]}
    with (data / "deductions.csv").open(encoding="utf-8", newline="") as handle:
        rows = {r["deduction_id"]: r for r in csv.DictReader(handle)}
    return recs, rows


def pick(data: Path, seed: int, out: Path) -> None:
    recs, rows = load(data)
    rng = random.Random(seed)
    chosen: set[str] = set()

    def take(ids: list[str], n: int) -> None:
        ids = [i for i in ids if i not in chosen]
        rng.shuffle(ids)
        chosen.update(ids[:n])

    by_group: dict[tuple[str, str], list[str]] = defaultdict(list)
    by_tag: dict[str, list[str]] = defaultdict(list)
    for did, r in recs.items():
        by_group[(str(r["finding"]), str(r["reason"]))].append(did)
        for t in r["tags"]:  # type: ignore[attr-defined]
            by_tag[t].append(did)
    nameless = [
        d
        for d, r in rows.items()
        if not ID_RE.search(r["reference_text"])
        and not CODE_RE.search(r["reference_text"])
    ]
    take(by_tag["notes_contradict"], 15)
    take(nameless, 32)
    for ids in by_group.values():
        take(ids, 3)
    for tag in ("duplicate", "two_promotions", "missing_visits", "amended"):
        take(by_tag[tag], 3)
    rest = [d for d in recs if d not in chosen]
    rng.shuffle(rest)
    chosen.update(rest[: max(0, 100 - len(chosen))])
    if len(chosen) != 100:
        raise SystemExit(f"picked {len(chosen)}, expected 100")
    with out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, COLUMNS, lineterminator="\n")
        writer.writeheader()
        for did in sorted(chosen):
            writer.writerow({"deduction_id": did})
    print(f"wrote {out}: 100 deductions; label them from the data files only")


def compare(data: Path, path: Path) -> None:
    recs, _rows = load(data)
    with path.open(encoding="utf-8", newline="") as handle:
        labels = list(csv.DictReader(handle))
    ids_total = ids_ok = notes_ok = done = 0
    for row in labels:
        rec = recs[row["deduction_id"]]
        human = row["human_agreement_ids"].strip()
        gen = "|".join(rec["agreement_ids"])  # type: ignore[arg-type]
        gen_notes = "notes_contradict" in rec["tags"]  # type: ignore[operator]
        row["generator_agreement_ids"] = gen
        row["generator_notes_contradict"] = str(gen_notes).lower()
        if human == "":
            continue
        if human.lower() == "none":
            human = ""
        done += 1
        agree = sorted(human.split("|") if human else []) == sorted(
            rec["agreement_ids"]
        )  # type: ignore[type-var]
        row["ids_agree"] = str(agree).lower()
        has_notes = row["human_contradict_visit_ids"].strip() != ""
        row["notes_agree"] = str(has_notes == gen_notes).lower()
        ids_total += 1
        ids_ok += agree
        notes_ok += has_notes == gen_notes
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(labels)
    if ids_total:
        print(
            f"{done} labelled: ids agree {ids_ok}/{ids_total}, notes agree {notes_ok}/{ids_total}"
        )
    else:
        print("no labelled rows yet")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pick")
    p.add_argument("--data", type=Path, default=Path("data/out"))
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--out", type=Path, default=Path("research/hand_labels.csv"))
    c = sub.add_parser("compare")
    c.add_argument("--data", type=Path, default=Path("data/out"))
    c.add_argument("--file", type=Path, default=Path("research/hand_labels.csv"))
    args = parser.parse_args()
    if args.cmd == "pick":
        pick(args.data, args.seed, args.out)
    else:
        compare(args.data, args.file)


if __name__ == "__main__":
    sys.exit(main())
