"""Unit tests for the Phase 7 load harness statistics (no server needed)."""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest


def _load_module() -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "scripts" / "load_test.py"
    spec = importlib.util.spec_from_file_location("gwg_load_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


load_test = _load_module()


def test_percentile_nearest_rank() -> None:
    values = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0]
    assert load_test.percentile(values, 50) == 50.0
    assert load_test.percentile(values, 95) == 100.0
    assert load_test.percentile(values, 99) == 100.0
    assert load_test.percentile(values, 10) == 10.0
    assert load_test.percentile([], 95) == 0.0


def test_level_result_summary_math() -> None:
    result = load_test.LevelResult(
        concurrency=10,
        requests=100,
        errors=2,
        elapsed_seconds=4.0,
        latencies_ms=[float(i) for i in range(1, 101)],
    )
    summary = result.summary()
    assert summary["req_per_s"] == 25.0
    assert summary["p50_ms"] == 50.0
    assert summary["p95_ms"] == 95.0
    assert summary["max_ms"] == 100.0
    assert summary["errors"] == 2


def test_parse_levels_validation() -> None:
    assert load_test.parse_levels("1, 10,25") == [1, 10, 25]
    with pytest.raises(ValueError):
        load_test.parse_levels("")
    with pytest.raises(ValueError):
        load_test.parse_levels("0,5")
    with pytest.raises(ValueError):
        load_test.parse_levels("abc")
