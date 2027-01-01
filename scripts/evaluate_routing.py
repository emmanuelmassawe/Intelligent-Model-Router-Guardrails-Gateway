"""Run the labelled routing evaluation and print the JSON report.

Usage: ``uv run python scripts/evaluate_routing.py``

Prints the Layer B confusion matrix, per-category precision/recall, and
per-language accuracy (EVALUATION.md §4). Exit code is always 0; the
accuracy gate lives in ``tests/evaluation/test_routing_eval.py``.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests" / "evaluation"))

import routing_harness

if __name__ == "__main__":
    raise SystemExit(routing_harness.main())
