"""Layer B routing evaluation gate (Phase 4, EVALUATION.md §4).

Asserts the measured rules-classifier baseline on the labelled routing
dataset: accuracy floor, every represented category recalled, both
languages present, and byte-identical reruns (determinism). The exact
confusion matrix from the measured run is recorded in EVALUATION.md.
"""

import routing_harness


def test_routing_dataset_shape() -> None:
    cases = routing_harness.load_cases()
    assert len(cases) >= 20
    ids = [case.case_id for case in cases]
    assert len(ids) == len(set(ids))
    assert {case.language for case in cases} == {"en", "sw"}
    assert {case.expected for case in cases} == set(routing_harness.CATEGORIES)


def test_rules_classifier_baseline() -> None:
    summary = routing_harness.run_evaluation()
    totals = summary["totals"]
    assert totals["accuracy"] >= 0.9, summary["failures"]
    for category, metrics in summary["per_category"].items():
        if metrics["support"] > 0:
            assert metrics["recall"] > 0, f"category {category} never recalled"
    for language in ("en", "sw"):
        bucket = summary["by_language"][language]
        assert bucket["total"] > 0
        assert bucket["correct"] / bucket["total"] >= 0.9


def test_routing_evaluation_is_deterministic() -> None:
    assert routing_harness.run_evaluation() == routing_harness.run_evaluation()
