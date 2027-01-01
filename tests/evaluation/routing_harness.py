"""Routing Layer B evaluation harness (Phase 4, EVALUATION.md §4).

Runs the rules classifier over the labelled routing dataset and
reports a confusion matrix with per-category precision/recall and
per-language accuracy. This is the measured baseline any future LLM
classifier must beat (ADR-0005) — numbers are printed by
``scripts/evaluate_routing.py`` and recorded in EVALUATION.md.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.routing.classifier import classify

DATASETS_DIR = Path(__file__).resolve().parent / "datasets"
CATEGORIES: tuple[str, ...] = (
    "coding",
    "writing",
    "analysis",
    "reasoning",
    "translation",
    "general",
)


@dataclass(frozen=True)
class RoutingCase:
    case_id: str
    language: str
    expected: str
    text: str


def load_cases() -> list[RoutingCase]:
    """Load all labelled routing cases."""
    path = DATASETS_DIR / "routing_cases.jsonl"
    cases: list[RoutingCase] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row: dict[str, Any] = json.loads(line)
        cases.append(
            RoutingCase(
                case_id=str(row["id"]),
                language=str(row["language"]),
                expected=str(row["expected_category"]),
                text=str(row["text"]),
            )
        )
    return cases


def run_evaluation() -> dict[str, Any]:
    """Classify every case; return confusion matrix + per-category metrics."""
    cases = load_cases()
    confusion: dict[str, dict[str, int]] = {
        expected: {predicted: 0 for predicted in CATEGORIES} for expected in CATEGORIES
    }
    by_language: dict[str, dict[str, int]] = {}
    failures: list[dict[str, str]] = []
    correct = 0
    for case in cases:
        predicted = classify([case.text]).category
        confusion[case.expected][predicted] += 1
        bucket = by_language.setdefault(case.language, {"total": 0, "correct": 0})
        bucket["total"] += 1
        if predicted == case.expected:
            correct += 1
            bucket["correct"] += 1
        else:
            failures.append(
                {
                    "id": case.case_id,
                    "language": case.language,
                    "expected": case.expected,
                    "predicted": predicted,
                    "text": case.text,
                }
            )

    per_category: dict[str, dict[str, float]] = {}
    for category in CATEGORIES:
        tp = confusion[category][category]
        predicted_as = sum(confusion[other][category] for other in CATEGORIES)
        actual = sum(confusion[category].values())
        precision = tp / predicted_as if predicted_as else 0.0
        recall = tp / actual if actual else 0.0
        per_category[category] = {
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "support": float(actual),
        }

    total = len(cases)
    return {
        "suite": "Layer B rules classifier (deterministic keywords)",
        "dataset": "tests/evaluation/datasets/routing_cases.jsonl",
        "totals": {
            "total": total,
            "correct": correct,
            "accuracy": round(correct / total, 4) if total else 0.0,
        },
        "by_language": by_language,
        "confusion_matrix": confusion,
        "per_category": per_category,
        "failures": failures,
    }


def main() -> int:
    """CLI entry point: print the JSON report."""
    print(json.dumps(run_evaluation(), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
