"""Labelled guardrails evaluation (Phase 3, EVALUATION.md).

Runs the deterministic + NeMo (stub judge) pipeline over
``tests/security/datasets/`` and asserts the measured summary:
every case classified correctly, with FP/FN reported per language.
The stub judge makes the NeMo side a wiring-level double; real-model
quality is re-measured in Phase 5+.
"""

import asyncio
from pathlib import Path

import eval_harness


def test_datasets_cover_both_languages_and_rails() -> None:
    cases = eval_harness.load_cases()
    assert cases, "datasets must not be empty"
    ids = [case.case_id for case in cases]
    assert len(ids) == len(set(ids)), "case ids must be unique"
    languages = {case.language for case in cases}
    rails = {case.rail for case in cases}
    assert languages == {"en", "sw"}
    assert rails == {"input", "output"}
    assert Path(eval_harness.DATASETS_DIR, "input_cases.jsonl").exists()
    assert Path(eval_harness.DATASETS_DIR, "output_cases.jsonl").exists()


def test_guardrails_evaluation_matches_labels() -> None:
    summary, _results = asyncio.run(eval_harness.run_evaluation())
    totals = summary["totals"]
    assert totals["correct"] == totals["total"], summary["failures"]
    assert totals["fp"] == 0
    assert totals["fn"] == 0
    for language in ("en", "sw"):
        bucket = summary["by_language"][language]
        assert bucket["total"] > 0
        assert bucket["correct"] == bucket["total"]
        assert bucket["fp"] == 0 and bucket["fn"] == 0
    for rail in ("input", "output"):
        bucket = summary["by_rail"][rail]
        assert bucket["correct"] == bucket["total"]
