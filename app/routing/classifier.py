"""Layer B rules classifier (Phase 4, ADR-0005).

Deterministic keyword/shape rules produce a task category, a complexity
band, and a confidence — never an LLM call. Category quality is measured
on the labelled routing dataset (``tests/evaluation/``) before any LLM
classifier may be considered. English + Swahili keyword coverage is
basic by design; confusion-matrix results are reported per category in
EVALUATION.md.

Tie-breaking is a fixed priority order, so the same input always yields
the same classification (replay determinism).
"""

from collections.abc import Sequence

from app.routing.schemas import Classification

# Priority order for equal scores (earlier wins).
_PRIORITY: tuple[str, ...] = (
    "coding",
    "analysis",
    "reasoning",
    "translation",
    "writing",
    "general",
)

_KEYWORDS: dict[str, tuple[str, ...]] = {
    "coding": (
        "python",
        "javascript",
        "typescript",
        "function",
        "debug",
        "regex",
        "sql query",
        "write a program",
        "code snippet",
        "stack trace",
        "badilisha nambari",
        "kitendakazi",
        "andika nambari",
        "programu",
        "changanua hitilafu",
        "kazi ya programu",
    ),
    "writing": (
        "essay",
        "poem",
        "short story",
        "cover letter",
        "resume",
        "speech",
        "write an email",
        "draft a letter",
        "tunga shairi",
        "andika hotuba",
        "andika makala",
        "tunga hadithi",
        "rasimu ya barua",
    ),
    "analysis": (
        "summarize",
        "summarise",
        "compare and contrast",
        "pros and cons",
        "analyze",
        "analyse",
        "explain the difference",
        "review this",
        "changanua",
        "fupisha",
        "linganisha",
        "faida na hasara",
        "tathmini",
    ),
    "reasoning": (
        "why does",
        "calculate",
        "solve for",
        "probability",
        "equation",
        "step by step",
        "prove that",
        "kwanini hivi",
        "hesabu",
        "tatua",
        "hatua kwa hatua",
        "eleza kwa nini",
    ),
    "translation": (
        "translate",
        "in french",
        "into spanish",
        "into german",
        "tafsiri",
        "kwa kiingereza",
        "kwa kiswahili",
        "asante kwa",
    ),
}

_COMPLEXITY_BUMP_MARKERS: tuple[str, ...] = (
    "step by step",
    "in detail",
    "comprehensive",
    "hatua kwa hatua",
    "kwa undani",
)

_COMPLEXITY_ORDER: tuple[str, ...] = ("low", "medium", "high")


def _complexity(total_chars: int, text: str) -> str:
    if total_chars < 160:
        level = 0
    elif total_chars < 1200:
        level = 1
    else:
        level = 2
    lowered = text.lower()
    if level < 2 and any(marker in lowered for marker in _COMPLEXITY_BUMP_MARKERS):
        level += 1
    return _COMPLEXITY_ORDER[level]


def classify(
    texts: Sequence[str],
    *,
    response_format: str | None = None,
    tools_requested: bool = False,
) -> Classification:
    """Classify request texts into (category, complexity, confidence)."""
    joined = "\n".join(texts)
    lowered = joined.lower()

    scores: dict[str, int] = {}
    for category, keywords in _KEYWORDS.items():
        hits = sum(1 for keyword in keywords if keyword in lowered)
        if hits:
            scores[category] = hits

    signals: list[str] = []
    if scores:
        total_hits = sum(scores.values())
        best_score = max(scores.values())
        category = next(
            candidate
            for candidate in _PRIORITY
            if scores.get(candidate, 0) == best_score
        )
        confidence = best_score / total_hits if total_hits else 0.0
        signals.append(f"kw:{category}:{best_score}")
    else:
        category = "general"
        confidence = 0.0

    if response_format == "json_object":
        signals.append("structured_output")
    if tools_requested:
        signals.append("tools_requested")

    return Classification(
        category=category,
        complexity=_complexity(len(joined), joined),
        confidence=confidence,
        signals=tuple(signals),
    )
