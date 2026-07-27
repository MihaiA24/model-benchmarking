from __future__ import annotations

from model_benchmark.analysis.comparison import ComparisonGroup, build_comparison


def _cell(
    scenario: str,
    condition: str,
    *,
    success: bool | None,
    tokens: int,
    acceptance: int = 1,
) -> dict[str, object]:
    scores: dict[str, object] = {
        "acceptance_score": acceptance,
        "regression_score": 1,
    }
    if success is not None:
        scores["task_success"] = success
    return {
        "condition": condition,
        "cost_usd": "0.01000000",
        "duration_ns": 2_000_000_000,
        "provider_requests": 2,
        "provider_tokens": tokens,
        "scenario": scenario,
        "scores": scores,
    }


def _comparison(cells: list[dict[str, object]]) -> dict[str, object]:
    return build_comparison(
        [
            ComparisonGroup(
                manifest_identity="functional-v1-manifest:sha256:" + "a" * 64,
                label="test-model",
                records=({"cells": cells},),
            )
        ]
    )


def _metric(scope: dict[str, object], condition: str) -> dict[str, object]:
    return next(
        metric
        for metric in scope["harnesses"]  # type: ignore[union-attr]
        if metric["condition"] == condition
    )


def test_selection_prioritizes_quality_and_excludes_raw_api_baseline() -> None:
    comparison = _comparison(
        [
            _cell("one", "omp", success=True, tokens=10_000),
            _cell("one", "opencode", success=False, tokens=100),
            _cell("one", "hermes", success=False, tokens=50),
            _cell("one", "raw-api", success=True, tokens=1),
            _cell("two", "omp", success=True, tokens=10_000),
            _cell("two", "opencode", success=True, tokens=100),
            _cell("two", "hermes", success=False, tokens=50),
            _cell("two", "raw-api", success=True, tokens=1),
        ]
    )

    overall = comparison["overall"]
    assert overall["selection"]["condition"] == "omp"  # type: ignore[index]
    assert overall["selection"]["token_minimum"] == ["hermes"]  # type: ignore[index]
    assert _metric(overall, "raw-api")["role"] == "baseline"


def test_exact_quality_tie_is_broken_by_mean_provider_tokens() -> None:
    comparison = _comparison(
        [
            _cell("one", "omp", success=True, tokens=1_000),
            _cell("one", "opencode", success=True, tokens=500),
            _cell("one", "hermes", success=False, tokens=200),
            _cell("one", "raw-api", success=True, tokens=1),
        ]
    )

    selection = comparison["overall"]["selection"]  # type: ignore[index]
    assert selection == {
        "status": "selected",
        "condition": "opencode",
        "conditions": ["opencode"],
        "quality_leaders": ["omp", "opencode"],
        "token_minimum": ["hermes"],
        "rule": "maximize task_success_rate; among exact quality leaders minimize provider_tokens_per_cell",
        "authority": "descriptive_only",
    }


def test_comparison_discloses_missing_quality_and_preserves_strata() -> None:
    comparison = _comparison(
        [
            _cell("one", "omp", success=None, tokens=1_001, acceptance=0),
            _cell("one", "opencode", success=True, tokens=500),
            _cell("one", "hermes", success=False, tokens=250),
            _cell("one", "raw-api", success=True, tokens=100),
        ]
    )

    overall = comparison["overall"]
    omp = _metric(overall, "omp")
    assert omp["missing_task_success"] == 1
    assert omp["task_success_rate"] == "0.0000"
    assert omp["provider_tokens_per_cell"] == "1001.00"
    assert omp["score_means"] == {
        "acceptance_score": "0.0000",
        "regression_score": "1.0000",
    }
    assert comparison["by_model"][0]["model"] == "test-model"  # type: ignore[index]
    assert comparison["by_scenario"][0]["scenario"] == "one"  # type: ignore[index]
