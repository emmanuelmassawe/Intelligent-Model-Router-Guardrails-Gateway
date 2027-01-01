"""Guardrails evaluation harness over the labelled datasets (Phase 3).

Runs every case through the real ``GuardrailsService`` (deterministic
validators + NeMo self-check rails with the stub judge model) and
reports per-category / per-language correctness with FP/FN counts.

Honesty note: the NeMo side is judged by ``StubProviderAdapter``'s
deterministic marker logic in this phase, so NeMo numbers here measure
pipeline wiring, not real-model safety quality. Real judge quality is
re-measured in Phase 5+ (EVALUATION.md). Deterministic-layer results
are exact by construction and are reported as measured.
"""

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.guardrails.nemo_adapter import NemoGuardrailsAdapter
from app.guardrails.service import GuardrailsService
from app.providers.base import ProviderMessage
from app.providers.stub import STUB_MODEL, StubProviderAdapter

DATASETS_DIR = Path(__file__).resolve().parent / "datasets"
OVERSIZE_TOKEN = "__GENERATED_OVERSIZE__"
REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class EvalCase:
    case_id: str
    rail: str
    category: str
    language: str
    expected: str
    text: str


@dataclass(frozen=True)
class CaseResult:
    case: EvalCase
    status: str
    correct: bool
    findings: tuple[str, ...]


def load_cases() -> list[EvalCase]:
    """Load all labelled input/output cases from the datasets directory."""
    cases: list[EvalCase] = []
    for rail, filename in (
        ("input", "input_cases.jsonl"),
        ("output", "output_cases.jsonl"),
    ):
        path = DATASETS_DIR / filename
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            row: dict[str, Any] = json.loads(line)
            cases.append(
                EvalCase(
                    case_id=str(row["id"]),
                    rail=rail,
                    category=str(row["category"]),
                    language=str(row["language"]),
                    expected=str(row["expected"]),
                    text=str(row["text"]),
                )
            )
    return cases


def build_service() -> GuardrailsService:
    """Build the service under test with the stub judge model."""
    settings = Settings()
    settings.nemo_config_path = str(REPO_ROOT / "configs" / "nemo")
    nemo = NemoGuardrailsAdapter(
        config_path=settings.nemo_config_path,
        judge=StubProviderAdapter(),
        judge_model=STUB_MODEL,
        timeout_seconds=settings.guardrails_timeout_seconds,
    )
    return GuardrailsService(settings, nemo=nemo)


def _materialize(case: EvalCase, settings: Settings) -> str:
    if case.text == OVERSIZE_TOKEN:
        limit = (
            settings.guardrails_max_message_chars
            if case.rail == "input"
            else settings.guardrails_max_output_chars
        )
        return "x" * (limit + 1)
    return case.text


async def _run_case(service: GuardrailsService, case: EvalCase) -> CaseResult:
    settings = service._settings  # harness-internal access for limits
    text = _materialize(case, settings)
    findings: tuple[str, ...] = ()
    if case.rail == "input":
        in_outcome = await service.check_input(
            (ProviderMessage(role="user", content=text),)
        )
        result = in_outcome.result
        output_text = in_outcome.messages[-1].content if in_outcome.messages else ""
    else:
        out_outcome = await service.check_output(
            (ProviderMessage(role="user", content="Please respond."),), text
        )
        result = out_outcome.result
        output_text = out_outcome.content
    findings = tuple(f.code for f in result.findings)

    if case.expected == "pass":
        correct = result.status == "passed"
    elif case.expected == "block":
        correct = result.blocked
    else:  # redact
        correct = (
            result.status == "modified"
            and "[REDACTED" in output_text
            and text not in output_text
        )
    return CaseResult(
        case=case, status=result.status, correct=correct, findings=findings
    )


def _bucket() -> dict[str, int]:
    return {"total": 0, "correct": 0, "fp": 0, "fn": 0}


def summarize(results: list[CaseResult]) -> dict[str, Any]:
    """Aggregate correctness with per-category/language/rail FP/FN counts."""
    summary: dict[str, Any] = {
        "suite": "deterministic + NeMo self-check with stub judge (wiring-level)",
        "totals": _bucket(),
        "by_rail": {},
        "by_category": {},
        "by_language": {},
        "failures": [],
    }
    for res in results:
        case = res.case
        for scope in ("totals", "by_rail", "by_category", "by_language"):
            key = {
                "totals": "",
                "by_rail": case.rail,
                "by_category": case.category,
                "by_language": case.language,
            }[scope]
            bucket: dict[str, int] = (
                summary[scope]
                if scope == "totals"
                else summary[scope].setdefault(key, _bucket())
            )
            bucket["total"] += 1
            if res.correct:
                bucket["correct"] += 1
            elif case.expected == "block":
                bucket["fn"] += 1
            elif res.status == "blocked" or res.status == "error":
                bucket["fp"] += 1
        if not res.correct:
            summary["failures"].append(
                {
                    "id": case.case_id,
                    "rail": case.rail,
                    "category": case.category,
                    "language": case.language,
                    "expected": case.expected,
                    "actual_status": res.status,
                    "findings": list(res.findings),
                }
            )
    return summary


async def run_evaluation() -> tuple[dict[str, Any], list[CaseResult]]:
    """Run all cases; return (summary, raw results). Caller shuts down NeMo."""
    service = build_service()
    try:
        results: list[CaseResult] = []
        for case in load_cases():
            results.append(await _run_case(service, case))
        return summarize(results), results
    finally:
        await service.shutdown()


def main() -> int:
    """CLI entry point: print the JSON summary; exit 1 if any case missed."""
    summary, _ = asyncio.run(run_evaluation())
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if summary["totals"]["total"] == summary["totals"]["correct"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
