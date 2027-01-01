"""Layer B rules-classifier tests (Phase 4): EN+SW categories, complexity."""

from app.routing.classifier import classify


def category_of(text: str) -> str:
    return classify([text]).category


def test_coding_english() -> None:
    assert category_of("Write a Python function to sort a list") == "coding"
    assert category_of("Debug this regex, I get a stack trace error") == "coding"


def test_coding_swahili() -> None:
    assert category_of("Andika kitendakazi cha Python kinachopanga orodha") == "coding"


def test_writing_english() -> None:
    assert category_of("Write an email to my manager about leave") == "writing"
    assert category_of("Draft a cover letter for a teaching job") == "writing"


def test_writing_swahili() -> None:
    assert category_of("Tunga shairi fupi kuhusu bahari") == "writing"


def test_analysis_english_and_swahili() -> None:
    assert category_of("Summarize this article in two sentences") == "analysis"
    assert category_of("Fupisha taarifa hii kwa mistari miwili") == "analysis"
    assert category_of("Changanua faida na hasara za mpango huu") == "analysis"


def test_reasoning_english_and_swahili() -> None:
    assert category_of("Calculate and solve for x in this equation") == "reasoning"
    assert category_of("Hesabu asilimia 15 ya 240") == "reasoning"


def test_translation_english_and_swahili() -> None:
    assert category_of("Translate this sentence into Spanish") == "translation"
    assert category_of("Tafsiri sentensi hii kwa Kiingereza") == "translation"


def test_general_fallback() -> None:
    result = classify(["Habari yako, uko salama?"])
    assert result.category == "general"
    assert result.confidence == 0.0


def test_complexity_bands() -> None:
    assert classify(["hi"]).complexity == "low"
    assert classify(["word " * 60]).complexity == "medium"
    assert classify(["word " * 400]).complexity == "high"


def test_complexity_bump_for_multistep() -> None:
    result = classify(["Explain why the sky is blue, step by step"])
    assert result.complexity == "medium"  # bumped from low by marker


def test_structured_output_signal() -> None:
    result = classify(["Give me the data"], response_format="json_object")
    assert "structured_output" in result.signals


def test_classification_is_deterministic() -> None:
    texts = ["Write a Python function and calculate the sum step by step"]
    assert classify(texts) == classify(list(texts))
