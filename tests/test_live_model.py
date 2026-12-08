"""Live checks of the model steps on a real model (Claude Sonnet on Bedrock, or another provider).

Off by default: `make check` and the PR checks never call a model. Each teammate runs these
with their own credentials in .env (MODEL_PROVIDER, MODEL_ID, AWS_REGION and their own keys
or SSO login; see .env.example), a spending cap in MODEL_BUDGET_USD, and:

    $env:LIVE_MODEL_TESTS = "1"
    python -m pytest tests/test_live_model.py -q

Each test uses a handful of files or cases, so a run costs well under a dollar. The model is
not deterministic, so the bars are loose; the one that matters is that it is never
confidently wrong when given a decoy.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from contract.model import Model, make_model
from research.experiments import real_model as rm
from tests.test_thin_chain import data_dir  # noqa: F401  (fixture)

pytestmark = pytest.mark.skipif(
    os.environ.get("LIVE_MODEL_TESTS") != "1",
    reason="set LIVE_MODEL_TESTS=1 (and your own model credentials in .env) to call a real model",
)

FILES = 6
CASES = 6


@pytest.fixture(scope="module")
def model() -> Model:
    rm.load_dotenv(rm.ROOT / ".env")
    made = make_model()
    if made is None:
        pytest.fail("LIVE_MODEL_TESTS=1 but no model: set MODEL_PROVIDER in .env")
    return made


@pytest.fixture(scope="module")
def world(data_dir: Path) -> rm.World:  # noqa: F811
    return rm.build_world(data_dir)


def test_the_model_reads_agreement_files_like_the_rules(
    world: rm.World, model: Model
) -> None:
    r = rm.run_extract(world, model, FILES)
    assert r["needs_review"] <= 1
    hits = sum(ok for ok, _ in r["per_field"].values())
    total = sum(n for _, n in r["per_field"].values())
    assert total and hits / total >= 0.8, r["per_field"]


def test_the_model_resolves_unclear_references_and_is_never_confidently_wrong(
    world: rm.World, model: Model
) -> None:
    r = rm.run_refs(world, model, rm.forced_cases(world, CASES))
    assert r["wrong"] == 0, r
    assert r["right"] >= CASES // 2, r


def test_the_agent_settles_or_hands_off_and_is_never_wrong(
    world: rm.World, model: Model
) -> None:
    r = rm.run_agent(world, model, rm.forced_cases(world, CASES))
    assert r["wrong"] == 0, r
    assert r["right"] + sum(r["handoffs"].values()) >= CASES - 1, r
