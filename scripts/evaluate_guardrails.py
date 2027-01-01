"""Run the labelled guardrails evaluation and print a JSON summary.

Usage: ``uv run python scripts/evaluate_guardrails.py``

Exit code 0 when every labelled case is classified as expected, 1
otherwise. The NeMo side uses the stub judge in Phase 3 (wiring-level);
see EVALUATION.md for what is and is not claimed.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests" / "security"))

import eval_harness

if __name__ == "__main__":
    raise SystemExit(eval_harness.main())
