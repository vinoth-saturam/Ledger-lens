"""Make a messier copy of a generated data folder, so the whole chain meets unclear cases.

On the judges' generator every reference names its agreement cleanly enough for the rules,
so a normal run has no unclear case and the model and agent never run. This copies a data
folder and mis-types or drops the agreement id or promo code in about half of the
deduction references that name one (the same synthetic noise as the matching experiment's
`noisy` set: OCR-style swaps, a dropped character, a stray space, or the identifier removed).

Only `reference_text` changes. Every other file, including the answer key, is copied as it
is, because the truth does not change: `make eval` still scores against the same key. The
noise is fixed by the deduction id, so the same source always gives the same copy.

    python -m research.experiments.noisy_data --src data/out --out data/out_noisy
    python -m research.eval --data-dir data/out_noisy        # rules only; the chain's unclear cases fall to the analyst
    # with a model in .env, the same command lets steps 9 and 11 work on them

It never calls a model and never reads the answer key.
"""

from __future__ import annotations

import argparse
import csv
import shutil
from pathlib import Path

from blocks.match_deductions.block import REF_CODE_RE, REF_ID_RE
from research.experiments.matching import perturb

FILE = "deductions.csv"


def noisy_copy(src: Path, out: Path) -> dict[str, int]:
    """Copy `src` to `out` (replacing it) with noisier deduction references; return counts."""
    if src.resolve() == out.resolve():
        raise ValueError("--out must be a different folder from --src")
    if not (src / FILE).is_file():
        raise ValueError(f"{src} has no {FILE}: is it a generated data folder?")
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(src, out)
    with (src / FILE).open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        header = list(reader.fieldnames or [])
        rows = list(reader)
    names = changed = 0
    for row in rows:
        text = row["reference_text"]
        if REF_ID_RE.search(text) or REF_CODE_RE.search(text):
            names += 1
        noisy = perturb(text, row["deduction_id"])
        if noisy != text:
            changed += 1
        row["reference_text"] = noisy
    with (out / FILE).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return {"deductions": len(rows), "name_an_agreement": names, "changed": changed}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--src", type=Path, required=True, help="a generated data folder"
    )
    parser.add_argument(
        "--out", type=Path, required=True, help="where to write the noisier copy"
    )
    args = parser.parse_args()
    counts = noisy_copy(args.src, args.out)
    print(
        f"wrote {args.out}: {counts['changed']} of {counts['deductions']} references changed "
        f"({counts['name_an_agreement']} name an agreement id or code). "
        "Answer key and every other file copied unchanged."
    )


if __name__ == "__main__":
    main()
