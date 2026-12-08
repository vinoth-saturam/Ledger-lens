"""The statement 3 generator: layout, planted counts, determinism, parser, key.

`data/generate.py` verifies its own output against data/SCHEMA.md while it runs (gen/checks.py
re-derives every finding from the written files). These tests check what lands on disk and
the pieces that are easy to break: the agreement parser, the naming forms, determinism.
"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def helper(name: str) -> ModuleType:
    """Import data/gen/<name> (data/ is not a package)."""
    if str(DATA) not in sys.path:
        sys.path.insert(0, str(DATA))
    return importlib.import_module(f"gen.{name}")


def load_generator() -> ModuleType:
    sys.path.insert(0, str(DATA))
    spec = importlib.util.spec_from_file_location("cpg_generate", DATA / "generate.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["cpg_generate"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def generator() -> ModuleType:
    return load_generator()


@pytest.fixture(scope="module")
def data_dir(generator: ModuleType, tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("cpg") / "seed42"
    generator.generate(42, out)
    return out


def rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def digest(folder: Path) -> dict[str, str]:
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def test_folder_holds_only_the_agreed_files(data_dir: Path) -> None:
    names = {p.name for p in data_dir.iterdir()}
    assert names == {
        "retailers.csv",
        "stores.csv",
        "products.csv",
        "deductions.csv",
        "visits.csv",
        "sales_weekly.csv",
        "meta.json",
        "agreements",
        "_key",
    }
    assert [p.name for p in (data_dir / "_key").iterdir()] == ["answer_key.json"]
    meta = json.loads((data_dir / "meta.json").read_text(encoding="utf-8"))
    assert meta == {
        "statement": 3,
        "seed": 42,
        "as_of_date": "2026-12-15",
        "params": {"auto_file_limit_inr": 200000},
    }


def test_sizes(data_dir: Path) -> None:
    assert len(rows(data_dir / "retailers.csv")) == 8
    assert len(rows(data_dir / "stores.csv")) >= 400
    assert len(rows(data_dir / "products.csv")) == 150
    assert len(rows(data_dir / "deductions.csv")) == 600
    assert len(rows(data_dir / "visits.csv")) >= 3000
    originals = list((data_dir / "agreements").glob("A???.md"))
    assert len(originals) >= 120
    assert list((data_dir / "agreements").glob("*_amend_1.md"))


def test_planted_counts_and_tags(data_dir: Path) -> None:
    key = json.loads(
        (data_dir / "_key" / "answer_key.json").read_text(encoding="utf-8")
    )
    recs = key["records"]["deductions"]
    assert len(recs) == 600
    by = Counter((r["finding"], r["reason"]) for r in recs)
    assert by[("invalid", "duplicate")] == 20
    assert by[("invalid", "outside_dates")] == 20
    assert by[("invalid", "wrong_stores")] == 20
    assert by[("invalid", "below_compliance")] == 20
    assert by[("partial", "over_fee")] == 40
    assert by[("no_agreement", "")] == 15
    assert by[("insufficient_evidence", "")] == 10
    assert by[("valid", "")] == 455
    tags = Counter(t for r in recs for t in r["tags"])
    for tag in (
        "duplicate",
        "two_promotions",
        "missing_visits",
        "notes_contradict",
        "amended",
    ):
        assert tags[tag] >= 2
    for r in recs:
        if r["finding"] in ("valid", "no_agreement", "insufficient_evidence"):
            assert r["disputable_amount"] == 0
        assert r["agreement_ids"] == sorted(r["agreement_ids"])
        assert (r["finding"] == "no_agreement") == (r["agreement_ids"] == [])


def test_oracle_reproduces_the_key_from_the_files(data_dir: Path) -> None:
    oracle = helper("oracle")
    world = oracle.load_world(data_dir)
    key = {
        r["deduction_id"]: r
        for r in json.loads(
            (data_dir / "_key" / "answer_key.json").read_text(encoding="utf-8")
        )["records"]["deductions"]
    }
    for did, res in oracle.evaluate(world).items():
        k = key[did]
        assert (k["agreement_ids"], k["finding"], k["reason"], sorted(k["tags"])) == (
            res.agreement_ids,
            res.finding,
            res.reason,
            res.tags,
        )
        assert float(res.disputable) == pytest.approx(k["disputable_amount"])


def test_same_seed_same_files_different_seed_different_files(
    generator: ModuleType, data_dir: Path, tmp_path: Path
) -> None:
    again = tmp_path / "again"
    generator.generate(42, again)
    assert digest(again) == digest(data_dir)
    other = tmp_path / "other"
    generator.generate(43, other)
    a = (data_dir / "agreements" / "A001.md").read_text(encoding="utf-8")
    b = (other / "agreements" / "A001.md").read_text(encoding="utf-8")
    assert a != b
    assert (
        digest(other)["_key/answer_key.json"]
        != digest(data_dir)["_key/answer_key.json"]
    )


def test_parser_reads_the_schema_example() -> None:
    text = (
        "# Promotion agreement A017\n\n"
        "Halvora Consumer Products and Coralbay Grocers (R03) agree a temporary price reduction "
        "on all Sunvale biscuits in all stores of cluster R03-N1, from 1 March 2026 to 31 August 2026.\n\n"
        "The fee is Rs. 1,20,000 per month. The promotion counts as delivered when at least 70% "
        "of visited stores comply. Quote promo code KMV4821 on every claim.\n\n"
        "Signed on 2026-02-12\n"
    )
    retailers = {"R03": "Coralbay Grocers"}
    clusters = {"R03-N1": frozenset({"S001", "S002", "S003", "S004", "S005"})}
    products = {
        "P001": {"brand": "Sunvale", "category": "biscuits"},
        "P002": {"brand": "Sunvale", "category": "snacks"},
    }
    ag = helper("oracle").parse_original("A017", text, retailers, clusters, products)
    assert ag.mechanic == "price_cut"
    assert ag.code == "KMV4821"
    assert ag.orig.fee == 120000 and ag.orig.thr == 70
    assert ag.orig.stores == clusters["R03-N1"]
    assert ag.products == frozenset({"P001"})
    assert (ag.orig.start, ag.orig.end) == (3, 8)  # Mar..Aug 2026


@pytest.mark.parametrize(
    ("text", "ids", "codes"),
    [
        ("Promo deduction A-017 TPR Mar-26", {"A017"}, set()),
        ("co-op fee KMV-4821 stores S014 S022", set(), {"KMV4821"}),
        ("display allowance March 2026 R03-N1 inv INV-204113", set(), set()),
        ("scheme kmv4821 and Ref a017", {"A017"}, {"KMV4821"}),
    ],
)
def test_naming_forms(text: str, ids: set[str], codes: set[str]) -> None:
    oracle = helper("oracle")
    got_ids = {f"A{m.group(1)}" for m in oracle.REF_ID_RE.finditer(text)}
    got_codes = {
        (m.group(1) + m.group(2)).upper() for m in oracle.REF_CODE_RE.finditer(text)
    }
    assert got_ids == ids
    assert got_codes == codes
