"""Deterministic descriptive comparison of coding harness outcomes.

The primary quality endpoint is strict ``task_success``. A descriptive selection first
maximizes that observed rate, then minimizes mean provider tokens only among exact
quality ties. The raw API arm remains visible as a baseline but is never selected as a
harness. No weighted quality/cost score is manufactured.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from fractions import Fraction

COMPARISON_SCHEMA = "harness-comparison/v1"
BASELINE_CONDITIONS = frozenset({"raw-api"})
_NEUTRAL_CONDITION_ORDER = ("omp", "opencode", "hermes", "raw-api")


@dataclass(frozen=True)
class ComparisonGroup:
    """One compatible manifest/model stratum and its complete Run Records."""

    manifest_identity: str
    label: str
    records: tuple[Mapping[str, object], ...]


def _as_int(value: object) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _as_decimal(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _fixed(value: Decimal, places: int) -> str:
    quantum = Decimal(1).scaleb(-places)
    return format(value.quantize(quantum, rounding=ROUND_HALF_UP), "f")


def _ratio(numerator: int | Decimal, denominator: int, places: int) -> str | None:
    if denominator <= 0:
        return None
    return _fixed(Decimal(numerator) / Decimal(denominator), places)


def _cells(records: Sequence[Mapping[str, object]]) -> list[Mapping[str, object]]:
    cells: list[Mapping[str, object]] = []
    for record in records:
        entries = record.get("cells")
        if not isinstance(entries, list):
            continue
        cells.extend(entry for entry in entries if isinstance(entry, Mapping))
    return cells


def _condition_order(cells: Sequence[Mapping[str, object]]) -> list[str]:
    present = {str(cell.get("condition")) for cell in cells}
    known = [condition for condition in _NEUTRAL_CONDITION_ORDER if condition in present]
    return known + sorted(present.difference(known))


def _summarize(
    condition: str, cells: Sequence[Mapping[str, object]]
) -> dict[str, object]:
    selected = [cell for cell in cells if str(cell.get("condition")) == condition]
    successes = 0
    recorded_successes = 0
    provider_tokens = 0
    provider_requests = 0
    duration_ns = 0
    derived_cost = Decimal(0)
    score_totals: dict[str, Decimal] = {}
    score_counts: dict[str, int] = {}

    for cell in selected:
        scores = cell.get("scores")
        if isinstance(scores, Mapping):
            task_success = scores.get("task_success")
            if isinstance(task_success, bool):
                recorded_successes += 1
                successes += int(task_success)
            for name, raw_score in scores.items():
                if name == "task_success":
                    continue
                score = _as_decimal(raw_score)
                if score is None:
                    continue
                key = str(name)
                score_totals[key] = score_totals.get(key, Decimal(0)) + score
                score_counts[key] = score_counts.get(key, 0) + 1
        provider_tokens += _as_int(cell.get("provider_tokens"))
        provider_requests += _as_int(cell.get("provider_requests"))
        duration_ns += _as_int(cell.get("duration_ns"))
        cost = _as_decimal(cell.get("cost_usd"))
        if cost is not None:
            derived_cost += cost

    cell_count = len(selected)
    score_means = {
        name: _ratio(score_totals[name], score_counts[name], 4)
        for name in sorted(score_totals)
    }
    return {
        "condition": condition,
        "role": "baseline" if condition in BASELINE_CONDITIONS else "harness",
        "cells": cell_count,
        "task_successes": successes,
        "task_success_recorded": recorded_successes,
        "missing_task_success": cell_count - recorded_successes,
        "task_success_rate": _ratio(successes, cell_count, 4),
        "provider_requests": provider_requests,
        "provider_tokens": provider_tokens,
        "provider_tokens_per_cell": _ratio(provider_tokens, cell_count, 2),
        "provider_tokens_per_success": _ratio(provider_tokens, successes, 2),
        "derived_cost_usd": _fixed(derived_cost, 8),
        "derived_cost_usd_per_cell": _ratio(derived_cost, cell_count, 8),
        "mean_duration_seconds": _ratio(duration_ns, cell_count * 1_000_000_000, 3),
        "score_means": score_means,
    }


def _rate(metric: Mapping[str, object]) -> Fraction:
    cells = _as_int(metric.get("cells"))
    return Fraction(_as_int(metric.get("task_successes")), cells) if cells else Fraction(0)


def _tokens_per_cell(metric: Mapping[str, object]) -> Fraction:
    cells = _as_int(metric.get("cells"))
    return Fraction(_as_int(metric.get("provider_tokens")), cells) if cells else Fraction(0)


def _decision(metrics: Sequence[Mapping[str, object]]) -> dict[str, object]:
    eligible = [
        metric
        for metric in metrics
        if metric.get("role") == "harness" and _as_int(metric.get("cells")) > 0
    ]
    rule = "maximize task_success_rate; among exact quality leaders minimize provider_tokens_per_cell"
    if not eligible:
        return {
            "status": "unavailable",
            "condition": None,
            "conditions": [],
            "quality_leaders": [],
            "token_minimum": [],
            "rule": rule,
            "authority": "descriptive_only",
        }

    best_rate = max(_rate(metric) for metric in eligible)
    quality_leaders = [metric for metric in eligible if _rate(metric) == best_rate]
    best_leader_tokens = min(_tokens_per_cell(metric) for metric in quality_leaders)
    selected = [
        str(metric["condition"])
        for metric in quality_leaders
        if _tokens_per_cell(metric) == best_leader_tokens
    ]
    token_minimum_value = min(_tokens_per_cell(metric) for metric in eligible)
    token_minimum = [
        str(metric["condition"])
        for metric in eligible
        if _tokens_per_cell(metric) == token_minimum_value
    ]
    return {
        "status": "selected" if len(selected) == 1 else "tie",
        "condition": selected[0] if len(selected) == 1 else None,
        "conditions": selected,
        "quality_leaders": [str(metric["condition"]) for metric in quality_leaders],
        "token_minimum": token_minimum,
        "rule": rule,
        "authority": "descriptive_only",
    }


def _pareto_front(metrics: Sequence[Mapping[str, object]]) -> list[str]:
    eligible = [
        metric
        for metric in metrics
        if metric.get("role") == "harness" and _as_int(metric.get("cells")) > 0
    ]
    front: list[str] = []
    for candidate in eligible:
        candidate_rate = _rate(candidate)
        candidate_tokens = _tokens_per_cell(candidate)
        dominated = any(
            other is not candidate
            and _rate(other) >= candidate_rate
            and _tokens_per_cell(other) <= candidate_tokens
            and (
                _rate(other) > candidate_rate
                or _tokens_per_cell(other) < candidate_tokens
            )
            for other in eligible
        )
        if not dominated:
            front.append(str(candidate["condition"]))
    return front


def _scope(cells: Sequence[Mapping[str, object]]) -> dict[str, object]:
    metrics = [_summarize(condition, cells) for condition in _condition_order(cells)]
    return {
        "cells": len(cells),
        "harnesses": metrics,
        "pareto_front": _pareto_front(metrics),
        "selection": _decision(metrics),
    }


def build_comparison(groups: Sequence[ComparisonGroup]) -> dict[str, object]:
    """Build a JSON-safe campaign comparison from compatible sealed strata.

    Input records are expected to have passed Run Record validation. Every output ratio is
    a decimal string, keeping exports deterministic and free of binary float rounding.
    """

    all_cells: list[Mapping[str, object]] = []
    by_model: list[dict[str, object]] = []
    run_count = 0
    for group in groups:
        group_cells = _cells(group.records)
        all_cells.extend(group_cells)
        run_count += len(group.records)
        scope = _scope(group_cells)
        by_model.append(
            {
                "manifest_identity": group.manifest_identity,
                "model": group.label,
                "runs": len(group.records),
                **scope,
            }
        )

    scenarios = sorted({str(cell.get("scenario")) for cell in all_cells})
    by_scenario = []
    for scenario in scenarios:
        scenario_cells = [
            cell for cell in all_cells if str(cell.get("scenario")) == scenario
        ]
        by_scenario.append({"scenario": scenario, **_scope(scenario_cells)})

    overall = _scope(all_cells)
    model_selections: dict[str, int] = {}
    for model in by_model:
        selection = model["selection"]
        if not isinstance(selection, Mapping) or selection.get("status") != "selected":
            continue
        condition = str(selection["condition"])
        model_selections[condition] = model_selections.get(condition, 0) + 1
    overall.update(
        {
            "runs": run_count,
            "models": len(groups),
            "scenarios": len(scenarios),
            "model_selections": dict(sorted(model_selections.items())),
        }
    )

    return {
        "schema": COMPARISON_SCHEMA,
        "authority": "descriptive_only",
        "method": {
            "primary_quality_endpoint": "task_success",
            "selection_rule": "quality_first_then_tokens_for_exact_ties",
            "baseline_conditions": sorted(BASELINE_CONDITIONS),
            "missing_task_success_treatment": "counted_as_failure_and_disclosed",
            "weighting": "one_weight_per_executed_cell",
        },
        "overall": overall,
        "by_model": by_model,
        "by_scenario": by_scenario,
    }
