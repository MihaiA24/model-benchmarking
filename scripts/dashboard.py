"""Static, no-claims results dashboard over sealed Functional V1 Run Records.

One self-contained HTML page from ``run-record.json`` paths (issue #109).
Records are grouped by ``manifest_identity`` — the benchmark's version key —
and every group is validated and analyzed by ``scripts/readout.py``'s
``build_readout`` (same fail-closed rules, same statistics); the dashboard
adds presentation only: a hero summary, a quality-first harness comparison by model
and test, tables, inline-SVG charts, and an inline switcher between complete precomputed
views. stdlib-only, no external scripts or requests, deterministic output bytes, every record field escaped.

Human-friendly version names come from an optional ``--names`` JSON file
mapping a manifest-identity prefix (>= 8 hex chars, with or without the
``functional-v1-manifest:sha256:`` prefix) to a display label::

    {"57e2ba7a": "deepseek-v4-flash — July campaign"}

Named versions show their label everywhere; runs render as "Run N". The
sealed identities are never dropped — every version carries a collapsed
"Internal identities" drawer with the full manifest, resolved-manifest,
run-id, and record digests, so traceability to the sealed evidence stays
one click away.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

from model_benchmark.analysis.comparison import ComparisonGroup, build_comparison

try:  # imported as scripts.dashboard (tests) or executed from scripts/
    from scripts.readout import ReadoutError, build_readout, load_sealed_run_record
except ImportError:  # pragma: no cover - script-execution fallback
    from readout import ReadoutError, build_readout, load_sealed_run_record


_BANNER = "Diagnostic readout — no claims. Reference margins are annotation only."
_KNOWN_COLORS = {
    "omp": "#6679ad",
    "opencode": "#bd8a4a",
    "hermes": "#5b9176",
    "raw-api": "#9279a8",
}
_VERSION_COLORS = (
    "#6683a3", "#a87587", "#668c76", "#628895",
    "#ad7d5e", "#86749d", "#5e817d", "#a66f6f",
    "#6b7f9d", "#9d895b", "#806e94", "#638a86",
)
_EXTRA_COLORS = ("#a86f72", "#729491", "#b09a62", "#92788e")
_DISPOSITION_CLASS = {
    "valid_completed": "ok",
    "valid_limit_outcome": "warn",
    "valid_harness_outcome": "na",
}
_MIN_NAME_KEY_HEX = 8
_CHART_WIDTH = 720
_CHART_GUTTER = 190
_BAR_HEIGHT = 22
_BAR_GAP = 8


class DashboardError(ValueError):
    """The dashboard inputs are unusable."""


# --------------------------------------------------------------------------
# loading


def _load_value(path: Path) -> dict[str, object]:
    try:
        value = load_sealed_run_record(path)["value"]
    except ReadoutError as error:
        raise DashboardError(str(error)) from error
    if not isinstance(value, dict):  # load_sealed_run_record guarantees this
        raise DashboardError(f"{path} is not a Run Record object")
    return value


def _grouped(paths: list[Path]) -> list[tuple[str, list[Path], list[dict[str, object]]]]:
    groups: dict[str, tuple[list[Path], list[dict[str, object]]]] = {}
    order: list[str] = []
    for path in paths:
        value = _load_value(path)
        manifest = str(value["manifest_identity"])
        if manifest not in groups:
            groups[manifest] = ([], [])
            order.append(manifest)
        groups[manifest][0].append(path)
        groups[manifest][1].append(value)
    return [(manifest, *groups[manifest]) for manifest in order]




# --------------------------------------------------------------------------
# version naming (presentation-only; sealed identities stay in the page)


def _identity_hex(identity: str) -> str:
    return identity.rsplit(":", 1)[-1]


def _bound_model_label(path: Path, record: dict[str, object]) -> str | None:
    resolved_path = path.parent / "input" / "resolved-manifest.json"
    try:
        value = json.loads(resolved_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise DashboardError(
            f"unreadable resolved manifest {resolved_path}: {error}"
        ) from error
    if not isinstance(value, dict):
        raise DashboardError(f"{resolved_path} is not a resolved manifest object")
    manifest = value.get("manifest")
    provider = manifest.get("provider") if isinstance(manifest, dict) else None
    model = provider.get("model") if isinstance(provider, dict) else None
    if value.get("manifest_identity") != record.get("manifest_identity"):
        raise DashboardError(f"{resolved_path} does not match its Run Record manifest")
    if not isinstance(model, str) or not model.strip():
        raise DashboardError(f"{resolved_path} has no provider model")
    return model.strip()


def _infer_names(
    groups: list[tuple[str, list[Path], list[dict[str, object]]]],
) -> dict[str, str]:
    inferred: dict[str, str] = {}
    for manifest, paths, records in groups:
        label: str | None = None
        for path, record in zip(paths, records, strict=True):
            candidate = _bound_model_label(path, record)
            if candidate is None:
                continue
            if label is not None and candidate != label:
                raise DashboardError(
                    f"manifest {manifest} has conflicting provider model labels"
                )
            label = candidate
        if label is not None:
            inferred[manifest] = label
    return inferred


def _load_names(path: Path | None) -> dict[str, str]:
    if path is None:
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise DashboardError(f"unreadable names file {path}: {error}") from error
    if not isinstance(value, dict) or not all(
        isinstance(key, str) and isinstance(label, str) and label.strip()
        for key, label in value.items()
    ):
        raise DashboardError(
            f"{path} must map manifest-identity prefixes to non-empty labels"
        )
    return {key: str(label).strip() for key, label in value.items()}


def _resolve_names(names: dict[str, str], manifests: list[str]) -> dict[str, str]:
    resolved: dict[str, str] = {}
    for key, label in names.items():
        key_hex = _identity_hex(key.strip())
        if len(key_hex) < _MIN_NAME_KEY_HEX:
            raise DashboardError(
                f"names key needs at least {_MIN_NAME_KEY_HEX} hex characters: {key!r}"
            )
        matches = [
            manifest
            for manifest in manifests
            if _identity_hex(manifest).startswith(key_hex)
        ]
        if not matches:
            raise DashboardError(f"names key matches no input manifest: {key!r}")
        if len(matches) > 1:
            raise DashboardError(f"names key is ambiguous: {key!r}")
        if matches[0] in resolved:
            raise DashboardError(f"manifest named twice: {matches[0]}")
        resolved[matches[0]] = label
    return resolved


def _safe_int(value: object, default: int = 0) -> int:
    """Parse int-like values without raising."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _task_success(cell: dict[str, object]) -> int:
    scores = cell.get("scores")
    if not isinstance(scores, dict):
        return 0
    return 1 if scores.get("task_success") is True else 0


def _condition_color(condition: str, conditions: list[str]) -> str:
    if condition in _KNOWN_COLORS:
        return _KNOWN_COLORS[condition]
    unknown = [item for item in conditions if item not in _KNOWN_COLORS]
    return _EXTRA_COLORS[unknown.index(condition) % len(_EXTRA_COLORS)]


def _success_by_condition(readout: dict[str, object]) -> list[tuple[str, int, int]]:
    per_scenario = readout["per_scenario_task_success"]
    conditions = [str(item) for item in readout["conditions"]]
    totals: list[tuple[str, int, int]] = []
    for condition in conditions:
        successes = runs = 0
        for scenario in readout["scenarios"]:
            scenario_entries = per_scenario.get(str(scenario), {})
            entry = scenario_entries.get(condition, {}) if isinstance(scenario_entries, dict) else {}
            if not isinstance(entry, dict):
                entry = {}
            successes += _safe_int(entry.get("successes"))
            runs += _safe_int(entry.get("runs"))
        totals.append((str(condition), successes, runs))
    return totals


def _success_by_task(readout: dict[str, object]) -> list[tuple[str, int, int]]:
    per_scenario = readout["per_scenario_task_success"]
    scenarios = [str(item) for item in readout["scenarios"]]
    conditions = [str(item) for item in readout["conditions"]]
    totals: list[tuple[str, int, int]] = []
    for scenario in scenarios:
        successes = runs = 0
        scenario_entries = per_scenario.get(scenario, {})
        if isinstance(scenario_entries, dict):
            for condition in conditions:
                entry = scenario_entries.get(condition, {})
                if isinstance(entry, dict):
                    successes += _safe_int(entry.get("successes"))
                    runs += _safe_int(entry.get("runs"))
        totals.append((scenario, successes, runs))
    return totals


def _success_by_task_harness(readout: dict[str, object]) -> list[tuple[str, str, int, int]]:
    per_scenario = readout["per_scenario_task_success"]
    scenarios = [str(item) for item in readout["scenarios"]]
    conditions = [str(item) for item in readout["conditions"]]
    totals: list[tuple[str, str, int, int]] = []
    for scenario in scenarios:
        scenario_entries = per_scenario.get(scenario, {})
        for condition in conditions:
            entry = scenario_entries.get(condition, {}) if isinstance(scenario_entries, dict) else {}
            if not isinstance(entry, dict):
                entry = {}
            totals.append((
                scenario,
                condition,
                _safe_int(entry.get("successes")),
                _safe_int(entry.get("runs")),
            ))
    return totals


def _version_totals(records: list[dict[str, object]]) -> dict[str, object]:
    cells = [
        cell
        for record in records
        for cell in record["cells"]  # type: ignore[union-attr]
        if isinstance(cell, dict)
    ]
    return {
        "runs": len(records),
        "cells": len(cells),
        "requests": sum(_safe_int(cell.get("provider_requests")) for cell in cells),
        "tokens": sum(_safe_int(cell.get("provider_tokens")) for cell in cells),
    }


def _version_task_tokens(records: list[dict[str, object]]) -> dict[str, int]:
    tokens: dict[str, int] = {}
    for record in records:
        for cell in record["cells"]:  # type: ignore[union-attr]
            if not isinstance(cell, dict):
                continue
            task = str(cell.get("scenario"))
            tokens[task] = tokens.get(task, 0) + _safe_int(cell.get("provider_tokens"))
    return tokens


def _version_task_harness_tokens(
    records: list[dict[str, object]]
) -> dict[str, dict[str, int]]:
    tokens: dict[str, dict[str, int]] = {}
    for record in records:
        for cell in record["cells"]:  # type: ignore[union-attr]
            if not isinstance(cell, dict):
                continue
            task = str(cell.get("scenario"))
            condition = str(cell.get("condition"))
            entry = tokens.setdefault(task, {})
            entry[condition] = entry.get(condition, 0) + _safe_int(
                cell.get("provider_tokens")
            )
    return tokens


def _version_harness_tokens(records: list[dict[str, object]]) -> dict[str, int]:
    tokens: dict[str, int] = {}
    for record in records:
        for cell in record["cells"]:  # type: ignore[union-attr]
            if not isinstance(cell, dict):
                continue
            condition = str(cell.get("condition"))
            tokens[condition] = tokens.get(condition, 0) + _safe_int(
                cell.get("provider_tokens")
            )
    return tokens





class _Version:
    """Presentation bundle for one manifest identity."""

    def __init__(
        self,
        index: int,
        manifest: str,
        label: str | None,
        readout: dict[str, object],
        records: list[dict[str, object]],
    ) -> None:
        self.index = index
        self.manifest = manifest
        self.label = label
        self.readout = readout
        self.records = records
        self.conditions = [str(item) for item in readout["conditions"]]
        self.scenarios = [str(item) for item in readout["scenarios"]]
        self.condition_rows = _success_by_condition(readout)
        self.task_rows = _success_by_task(readout)
        self.task_harness_rows = _success_by_task_harness(readout)
        self.condition_rates: dict[str, tuple[int, int]] = {
            condition: (successes, runs)
            for condition, successes, runs in self.condition_rows
        }
        self.task_rates: dict[str, tuple[int, int]] = {
            task: (successes, runs) for task, successes, runs in self.task_rows
        }
        self.run_tokens = [
            sum(
                _safe_int(cell.get("provider_tokens"))
                for cell in record["cells"]  # type: ignore[union-attr]
                if isinstance(cell, dict)
            )
            for record in records
        ]
        self.task_tokens = _version_task_tokens(records)
        self.task_harness_tokens = _version_task_harness_tokens(records)
        self.harness_tokens = _version_harness_tokens(records)
        self.totals = _version_totals(records)
        self.task_harness_rates: dict[str, dict[str, tuple[int, int]]] = {}
        for task, condition, successes, runs in self.task_harness_rows:
            self.task_harness_rates.setdefault(task, {})[condition] = (successes, runs)
    @property
    def tag(self) -> str:
        return self.label or f"v{self.index}"

    @property
    def display(self) -> str:
        return self.tag

    @property
    def heading(self) -> str:
        if self.label:
            return html.escape(self.label)
        return f"<code>…{html.escape(_identity_hex(self.manifest)[-12:])}</code>"


# --------------------------------------------------------------------------
# SVG primitives (deterministic: fixed formats, no environment input)


def _svg_open(height: int) -> str:
    return (
        f'<svg viewBox="0 0 {_CHART_WIDTH} {height}" width="100%" '
        f'height="{height}" role="img" xmlns="http://www.w3.org/2000/svg">'
    )


def _svg_hbars(rows: list[tuple[str, float, str, str]]) -> str:
    """Horizontal bars: rows of (label, value 0..1, color, value text)."""
    height = len(rows) * (_BAR_HEIGHT + _BAR_GAP) + _BAR_GAP
    span = _CHART_WIDTH - _CHART_GUTTER - 70
    parts = [_svg_open(height)]
    for index, (label, value, color, text) in enumerate(rows):
        y = _BAR_GAP + index * (_BAR_HEIGHT + _BAR_GAP)
        width = max(value, 0.0) * span
        parts.append(
            f'<text x="{_CHART_GUTTER - 8}" y="{y + 15}" text-anchor="end" '
            f'class="lbl">{html.escape(label)}</text>'
            f'<rect x="{_CHART_GUTTER}" y="{y}" width="{span}" '
            f'height="{_BAR_HEIGHT}" class="track"/>'
            f'<rect x="{_CHART_GUTTER}" y="{y}" width="{width:.1f}" '
            f'height="{_BAR_HEIGHT}" fill="{color}" rx="3"/>'
            f'<text x="{_CHART_GUTTER + span + 6}" y="{y + 15}" class="val">'
            f"{html.escape(text)}</text>"
        )
    parts.append("</svg>")
    return "".join(parts)




def _legend(conditions: list[str]) -> str:
    chips = "".join(
        f'<span class="chip"><i style="background:{_condition_color(item, conditions)}"></i>'
        f"{html.escape(item)}</span>"
        for item in conditions
    )
    return f'<div class="legend">{chips}</div>'


def _version_color(version: _Version) -> str:
    return _VERSION_COLORS[(version.index - 1) % len(_VERSION_COLORS)]

# --------------------------------------------------------------------------
# per-version fragments


def _minibar(value: float, maximum: float) -> str:
    percent = float(value) / float(maximum) * 100 if maximum else 0.0
    return f'<div class="mini"><i style="width:{percent:.1f}%"></i></div>'


def _token_warning_callout(readout: dict[str, object]) -> str:
    warnings = readout.get("warnings")
    if not isinstance(warnings, list) or not warnings:
        return ""
    items = []
    for warning in warnings:
        if not isinstance(warning, dict):
            continue
        detail = (
            f"{warning.get('run_id')} {warning.get('cell_id')} "
            f"{warning.get('scenario')}/{warning.get('condition')}: "
            f"{warning.get('provider_tokens')} > {warning.get('threshold')} "
            f"({warning.get('code')})"
        )
        items.append(f"<li>{html.escape(detail)}</li>")
    if not items:
        return ""
    return (
        '<div class="callout warn"><strong>Token warnings</strong><ul>'
        + "".join(items)
        + "</ul></div>"
    )


def _state_chip(record: dict[str, object]) -> str:
    state = f"{record['state']}/{record['validity']}"
    variant = (
        "chip-green"
        if record.get("state") == "complete" and record.get("validity") == "valid"
        else "chip-red"
    )
    return f'<span class="chip {variant}">{html.escape(state)}</span>'


def _run_started(record: dict[str, object]) -> str:
    stamps = sorted(
        str(cell["started_at_utc"])
        for cell in record["cells"]  # type: ignore[union-attr]
        if isinstance(cell, dict) and isinstance(cell.get("started_at_utc"), str)
    )
    return stamps[0][:10] if stamps else "—"


def _runs_table(records: list[dict[str, object]]) -> str:
    totals = []
    for record in records:
        cells = [cell for cell in record["cells"] if isinstance(cell, dict)]  # type: ignore[union-attr]
        totals.append(
            (
                record,
                sum(int(cell.get("provider_requests") or 0) for cell in cells),
                sum(int(cell.get("provider_tokens") or 0) for cell in cells),
            )
        )
    max_tokens = max((tokens for _, _, tokens in totals), default=0)
    rows = []
    for number, (record, requests, tokens) in enumerate(totals, start=1):
        rows.append(
            "<tr>"
            f"<td><strong>Run {number}</strong></td>"
            f"<td>{html.escape(_run_started(record))}</td>"
            f"<td>{_state_chip(record)}</td>"
            f"<td>{requests}</td>"
            f"<td>{tokens}{_minibar(tokens, max_tokens)}</td>"
            "</tr>"
        )
    return (
        "<div class=\"tbl-wrap\"><table><thead><tr><th>run</th><th>started</th>"
        "<th>state</th><th>requests</th><th>tokens</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def _internal_identities(version: _Version) -> str:
    digests = {
        str(entry["run_id"]): str(entry["digest"])
        for entry in version.readout["inputs"]  # type: ignore[union-attr]
        if isinstance(entry, dict)
    }
    rows = [
        ("<tr><th>manifest</th>"
        f"<td colspan=\"2\"><code>{html.escape(version.manifest)}</code></td></tr>"),
        ("<tr><th>resolved manifest</th>"
        f"<td colspan=\"2\"><code>{html.escape(str(version.readout['resolved_manifest_identity']))}</code></td></tr>"),
    ]
    for number, record in enumerate(version.records, start=1):
        run_id = str(record["run_id"])
        rows.append(
            f"<tr><th>Run {number}</th><td><code>{html.escape(run_id)}</code></td>"
            f"<td><code>{html.escape(digests.get(run_id, '-'))}</code></td></tr>"
        )
    return (
        '<details class="internal"><summary>Internal identities</summary>'
        f'<div class="tbl-wrap"><table><tbody>{"".join(rows)}</tbody></table></div>'
        "</details>"
    )


def _rate_style(successes: int, runs: int) -> str:
    rate = successes / runs if runs else 0.0
    return f"background:hsl({rate * 120:.0f} 65% 90%)"


def _matrix_table(readout: dict[str, object]) -> str:
    conditions = [str(item) for item in readout["conditions"]]
    scenarios = [str(item) for item in readout["scenarios"]]
    rows = _success_by_task_harness(readout)
    values: dict[str, dict[str, tuple[int, int]]] = {}
    for task, condition, successes, runs in rows:
        values.setdefault(task, {})[condition] = (successes, runs)
    header = "".join(f"<th>{html.escape(item)}</th>" for item in conditions)
    body = []
    for scenario in scenarios:
        task_rows = values.get(scenario, {})
        cells = []
        for condition in conditions:
            successes, runs = task_rows.get(condition, (0, 0))
            cells.append(f"<td style=\"{_rate_style(successes, runs)}\">{successes}/{runs}</td>")
        body.append(f"<tr><th>{html.escape(scenario)}</th>{''.join(cells)}</tr>")
    return (
        f'<div class="tbl-wrap"><table><thead><tr><th>scenario</th>{header}</tr></thead>'
        f"<tbody>{''.join(body)}</tbody></table></div>"
    )










def _run_token_chart(version: _Version) -> str:
    max_tokens = max(version.run_tokens, default=0)
    rows = []
    for number, tokens in enumerate(version.run_tokens, start=1):
        rate = tokens / max_tokens if max_tokens else 0.0
        rows.append(
            (
                f"Run {number}",
                rate,
                _version_color(version),
                f"{tokens} tokens",
            )
        )
    return _svg_hbars(rows)


def _task_token_chart(version: _Version) -> str:
    max_tokens = max(version.task_tokens.values(), default=0)
    rows = []
    for task in version.scenarios:
        tokens = version.task_tokens.get(task, 0)
        rows.append(
            (
                task,
                tokens / max_tokens if max_tokens else 0.0,
                _version_color(version),
                f"{tokens} tok",
            )
        )
    return _svg_hbars(rows)


def _task_harness_token_chart(version: _Version) -> str:
    max_tokens = max(
        (
            version.task_harness_tokens.get(task, {}).get(condition, 0)
            for task in version.scenarios
            for condition in version.conditions
        ),
        default=0,
    )
    rows = []
    for task in version.scenarios:
        for condition in version.conditions:
            tokens = version.task_harness_tokens.get(task, {}).get(condition, 0)
            rows.append(
                (
                    f"{task} · {condition}",
                    tokens / max_tokens if max_tokens else 0.0,
                    _condition_color(condition, version.conditions),
                    f"{tokens} tok",
                )
            )
    return _svg_hbars(rows)


def _harness_token_chart(version: _Version) -> str:
    max_tokens = max(version.harness_tokens.values(), default=0)
    rows = []
    for condition in version.conditions:
        tokens = version.harness_tokens.get(condition, 0)
        rows.append(
            (
                condition,
                tokens / max_tokens if max_tokens else 0.0,
                _condition_color(condition, version.conditions),
                f"{tokens} tok",
            )
        )
    return _svg_hbars(rows)


def _scope_metrics(scope: dict[str, object]) -> list[dict[str, object]]:
    metrics = scope.get("harnesses")
    if not isinstance(metrics, list):
        return []
    return [metric for metric in metrics if isinstance(metric, dict)]


def _metric(scope: dict[str, object], condition: str) -> dict[str, object] | None:
    return next(
        (
            metric
            for metric in _scope_metrics(scope)
            if metric.get("condition") == condition
        ),
        None,
    )


def _percent(metric: dict[str, object]) -> float:
    try:
        return float(metric.get("task_success_rate") or 0) * 100
    except (TypeError, ValueError):
        return 0.0


def _mean_tokens(metric: dict[str, object]) -> float:
    try:
        return float(metric.get("provider_tokens_per_cell") or 0)
    except (TypeError, ValueError):
        return 0.0


def _selection_card(scope: dict[str, object]) -> str:
    selection = scope.get("selection")
    if not isinstance(selection, dict):
        return ""
    condition = selection.get("condition")
    chosen = _metric(scope, str(condition)) if condition is not None else None
    if selection.get("status") == "selected" and chosen is not None:
        leader = html.escape(str(condition))
        result = (
            f"{chosen.get('task_successes')}/{chosen.get('cells')} task successes"
            f" · {_mean_tokens(chosen):,.0f} mean tokens/test"
        )
    else:
        choices = selection.get("conditions")
        values = choices if isinstance(choices, list) else []
        leader = "No unique observed leader"
        result = "Exact tie: " + ", ".join(html.escape(str(item)) for item in values)
    token_minimum = selection.get("token_minimum")
    minimum = token_minimum if isinstance(token_minimum, list) else []
    minimum_text = ", ".join(str(item) for item in minimum) or "—"
    return (
        '<div class="decision-card primary"><div class="eyebrow">Observed leader</div>'
        f'<div class="decision-value">{leader}</div><div class="decision-note">{result}</div></div>'
        '<div class="decision-card"><div class="eyebrow">Lowest token use</div>'
        f'<div class="decision-value">{html.escape(minimum_text)}</div>'
        '<div class="decision-note">Eligible harnesses only · mean provider tokens/test</div></div>'
        '<div class="decision-card"><div class="eyebrow">Selection rule</div>'
        '<div class="decision-value small">Quality first</div>'
        '<div class="decision-note">Maximize strict task success; use tokens only to break exact quality ties.</div></div>'
    )


def _quality_token_plot(scope: dict[str, object]) -> str:
    metrics = _scope_metrics(scope)
    if not metrics:
        return ""
    width, height = 720, 340
    left, right, top, bottom = 84, 34, 32, 64
    plot_width = width - left - right
    plot_height = height - top - bottom
    max_tokens = max((_mean_tokens(metric) for metric in metrics), default=0.0) or 1.0
    parts = [
        (
            f'<svg class="tradeoff" viewBox="0 0 {width} {height}" width="100%" role="img" '
            'aria-label="Task success versus mean provider tokens" xmlns="http://www.w3.org/2000/svg">'
        ),
        (
            '<defs>'
            '<filter id="point-shadow" x="-80%" y="-80%" width="260%" height="260%">'
            '<feDropShadow dx="0" dy="3" stdDeviation="3" flood-color="#334155" flood-opacity=".18"/>'
            '</filter>'
            '</defs>'
        ),
        f'<rect x="{left}" y="{top}" width="{plot_width}" height="{plot_height}" rx="16" fill="#f3f7fa" class="plot-frame"/>',
    ]
    for percent in (0, 25, 50, 75, 100):
        y = top + plot_height * (1 - percent / 100)
        parts.append(
            f'<line x1="{left}" x2="{width - right}" y1="{y:.1f}" y2="{y:.1f}" class="grid"/>'
            f'<text x="{left - 11}" y="{y + 4:.1f}" text-anchor="end" class="axis">{percent}%</text>'
        )
    for fraction in (0.25, 0.5, 0.75):
        x = left + plot_width * fraction
        parts.append(
            f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{top}" y2="{top + plot_height}" class="grid vertical"/>'
        )
    conditions = [str(metric.get("condition")) for metric in metrics]
    for metric in metrics:
        condition = str(metric.get("condition"))
        color = _condition_color(condition, conditions)
        x = left + (_mean_tokens(metric) / max_tokens) * plot_width
        y = top + (1 - _percent(metric) / 100) * plot_height
        baseline = metric.get("role") == "baseline"
        opacity = "0.48" if baseline else "1"
        halo_opacity = "0.08" if baseline else "0.16"
        parts.append(
            f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{y + 12:.1f}" y2="{top + plot_height}" stroke="{color}" class="point-stem" opacity="{halo_opacity}"/>'
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="17" fill="{color}" opacity="{halo_opacity}"/>'
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="9" fill="{color}" opacity="{opacity}" class="tradeoff-point" filter="url(#point-shadow)"/>'
            f'<text x="{x + 14:.1f}" y="{y + 5:.1f}" fill="{color}" class="tradeoff-label" opacity="{opacity}">{html.escape(condition)}</text>'
        )
    parts.append(
        f'<text x="{left + plot_width / 2:.1f}" y="{height - 13}" text-anchor="middle" class="axis axis-title">mean provider tokens per test →</text>'
        f'<text transform="translate(20 {top + plot_height / 2:.1f}) rotate(-90)" text-anchor="middle" class="axis axis-title">task success ↑</text>'
        "</svg>"
    )
    return "".join(parts)


def _comparison_table(scope: dict[str, object]) -> str:
    selection = scope.get("selection")
    selected = selection.get("condition") if isinstance(selection, dict) else None
    pareto = scope.get("pareto_front")
    frontier = {str(item) for item in pareto} if isinstance(pareto, list) else set()
    model_selections = scope.get("model_selections")
    wins = model_selections if isinstance(model_selections, dict) else {}
    rows = []
    for metric in _scope_metrics(scope):
        condition = str(metric.get("condition"))
        role = str(metric.get("role"))
        if condition == selected:
            row_class = "leader-row"
        elif role == "baseline":
            row_class = "baseline-row"
        else:
            row_class = ""
        role_class = "chip-blue" if role == "harness" else ""
        per_success = metric.get("provider_tokens_per_success")
        per_success_text = f"{float(per_success):,.0f}" if per_success is not None else "—"
        rows.append(
            f'<tr class="{row_class}"><th>{html.escape(condition)}</th>'
            f'<td><span class="chip {role_class}">{html.escape(role)}</span></td>'
            f'<td><strong>{metric.get("task_successes")}/{metric.get("cells")}</strong> ({_percent(metric):.1f}%)</td>'
            f'<td>{_mean_tokens(metric):,.0f}</td>'
            f'<td>{per_success_text}</td>'
            f'<td>${float(metric.get("derived_cost_usd_per_cell") or 0):,.4f}</td>'
            f'<td>{float(metric.get("mean_duration_seconds") or 0):,.1f}s</td>'
            f'<td>{"yes" if condition in frontier else "—"}</td>'
            f'<td>{wins.get(condition, 0)}</td></tr>'
        )
    return (
        '<div class="tbl-wrap"><table class="comparison-table"><thead><tr><th>condition</th>'
        '<th>role</th><th>strict task success</th><th>mean tokens/test</th>'
        '<th>tokens/success</th><th>mean cost/test</th><th>mean duration</th>'
        '<th>Pareto</th><th>models led</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>'
    )


def _scope_matrix(
    scopes: list[dict[str, object]], label_key: str, first_heading: str
) -> str:
    conditions = (
        [str(metric.get("condition")) for metric in _scope_metrics(scopes[0])]
        if scopes
        else []
    )
    header = "".join(f'<th>{html.escape(condition)}</th>' for condition in conditions)
    rows = []
    for scope in scopes:
        values = []
        for condition in conditions:
            metric = _metric(scope, condition)
            if metric is None:
                values.append("<td>—</td>")
                continue
            values.append(
                f'<td><strong>{metric.get("task_successes")}/{metric.get("cells")}</strong>'
                f'<span class="cell-note">{_mean_tokens(metric):,.0f} tok/test</span></td>'
            )
        selection = scope.get("selection")
        winner = selection.get("condition") if isinstance(selection, dict) else None
        winner_text = str(winner) if winner is not None else "tie"
        rows.append(
            f'<tr><th>{html.escape(str(scope.get(label_key)))}</th>{"".join(values)}'
            f'<td><strong>{html.escape(winner_text)}</strong></td></tr>'
        )
    return (
        f'<div class="tbl-wrap"><table><thead><tr><th>{html.escape(first_heading)}</th>{header}'
        '<th>observed leader</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>'
    )


def _comparison_section(comparison: dict[str, object]) -> str:
    overall = comparison.get("overall")
    if not isinstance(overall, dict):
        return ""
    raw_models = comparison.get("by_model")
    raw_scenarios = comparison.get("by_scenario")
    by_model = [item for item in raw_models if isinstance(item, dict)] if isinstance(raw_models, list) else []
    by_scenario = [item for item in raw_scenarios if isinstance(item, dict)] if isinstance(raw_scenarios, list) else []
    return (
        '<section id="comparison" data-dashboard-view><h2>Harness quality and token comparison</h2>'
        '<div class="callout warn"><strong>Descriptive result, not a benchmark claim.</strong> '
        'The raw-api arm is shown as a baseline and excluded from harness selection. '
        'One executed cell has one weight; missing task_success counts as failure.</div>'
        f'<div class="decision-grid">{_selection_card(overall)}</div>'
        '<h3>All models and tests</h3>'
        f'{_quality_token_plot(overall)}{_comparison_table(overall)}'
        '<p class="metric-note">Pareto = no eligible harness has both an equal-or-higher observed task-success rate and equal-or-lower mean provider tokens, with one strict improvement.</p>'
        '<h3>By model</h3>'
        f'{_scope_matrix(by_model, "model", "model")}'
        '<h3>By test</h3>'
        f'{_scope_matrix(by_scenario, "scenario", "test")}'
        '</section>'
    )


def _fusion_compare(left: dict[str, object], right: dict[str, object]) -> int:
    left_cells = _safe_int(left.get("eligible_cells"))
    right_cells = _safe_int(right.get("eligible_cells"))
    left_quality = _safe_int(left.get("eligible_successes")) * right_cells
    right_quality = _safe_int(right.get("eligible_successes")) * left_cells
    if left_quality != right_quality:
        return 1 if left_quality > right_quality else -1
    left_tokens = _safe_int(left.get("eligible_tokens")) * right_cells
    right_tokens = _safe_int(right.get("eligible_tokens")) * left_cells
    if left_tokens == right_tokens:
        return 0
    return 1 if left_tokens < right_tokens else -1


def _fusion_payload(
    versions: list[_Version],
    baseline_conditions: set[str],
    condition_order: list[str],
) -> dict[str, object]:
    tasks: list[str] = []
    conditions = list(condition_order)
    for version in versions:
        for task in version.scenarios:
            if task not in tasks:
                tasks.append(task)
        for condition in version.conditions:
            if condition not in conditions:
                conditions.append(condition)

    task_entries: list[dict[str, object]] = []
    for task in tasks:
        model_entries: list[dict[str, object]] = []
        for version in versions:
            series: list[dict[str, object]] = []
            eligible_successes = eligible_cells = eligible_tokens = 0
            for condition in conditions:
                successes, cells = version.task_harness_rates.get(task, {}).get(
                    condition, (0, 0)
                )
                tokens = version.task_harness_tokens.get(task, {}).get(condition, 0)
                baseline = condition in baseline_conditions
                series.append(
                    {
                        "condition": condition,
                        "baseline": baseline,
                        "successes": successes,
                        "cells": cells,
                        "rate_percent": f"{successes / cells * 100:.1f}" if cells else "0.0",
                        "tokens_per_cell": f"{tokens / cells:.1f}" if cells else "0.0",
                    }
                )
                if not baseline:
                    eligible_successes += successes
                    eligible_cells += cells
                    eligible_tokens += tokens
            model_entries.append(
                {
                    "id": f"v{version.index}",
                    "label": version.display,
                    "color": _version_color(version),
                    "eligible_successes": eligible_successes,
                    "eligible_cells": eligible_cells,
                    "eligible_tokens": eligible_tokens,
                    "rate_percent": (
                        f"{eligible_successes / eligible_cells * 100:.1f}"
                        if eligible_cells
                        else "0.0"
                    ),
                    "tokens_per_cell": (
                        f"{eligible_tokens / eligible_cells:.1f}"
                        if eligible_cells
                        else "0.0"
                    ),
                    "series": series,
                }
            )

        leaders: list[dict[str, object]] = []
        for model in model_entries:
            if _safe_int(model.get("eligible_cells")) == 0:
                continue
            if not leaders:
                leaders = [model]
                continue
            comparison = _fusion_compare(model, leaders[0])
            if comparison > 0:
                leaders = [model]
            elif comparison == 0:
                leaders.append(model)
        leader = leaders[0] if leaders else None
        task_entries.append(
            {
                "task": task,
                "leader_ids": [str(item["id"]) for item in leaders],
                "leader_labels": [str(item["label"]) for item in leaders],
                "leader_quality": (
                    f'{leader["eligible_successes"]}/{leader["eligible_cells"]} '
                    f'({leader["rate_percent"]}%)'
                    if leader is not None
                    else "—"
                ),
                "leader_tokens_per_cell": (
                    f'{float(str(leader["tokens_per_cell"])):,.0f}'
                    if leader is not None
                    else "—"
                ),
                "models": model_entries,
            }
        )

    return {
        "schema": "dashboard-task-fusion/v1",
        "conditions": [
            {"name": condition, "baseline": condition in baseline_conditions}
            for condition in conditions
        ],
        "models": [
            {
                "id": f"v{version.index}",
                "label": version.display,
                "color": _version_color(version),
            }
            for version in versions
        ],
        "tasks": task_entries,
    }


def _embedded_json(value: object) -> str:
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return text.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")


def _fusion_section(
    versions: list[_Version], comparison: dict[str, object]
) -> str:
    method = comparison.get("method")
    raw_baselines = method.get("baseline_conditions") if isinstance(method, dict) else []
    baselines = (
        {str(item) for item in raw_baselines}
        if isinstance(raw_baselines, list)
        else set()
    )
    overall = comparison.get("overall")
    raw_metrics = overall.get("harnesses") if isinstance(overall, dict) else []
    condition_order = [
        str(item.get("condition"))
        for item in raw_metrics
        if isinstance(item, dict)
    ] if isinstance(raw_metrics, list) else []
    payload = _fusion_payload(versions, baselines, condition_order)
    tasks = [item for item in payload["tasks"] if isinstance(item, dict)]  # type: ignore[index]
    task_options = "".join(
        f'<option value="{index}">{html.escape(str(task["task"]))}</option>'
        for index, task in enumerate(tasks)
    )
    legend = "".join(
        f'<span class="chip"><i style="background:{_version_color(version)}"></i>'
        f'{html.escape(version.display)}</span>'
        for version in versions
    )
    rows = "".join(
        f'<tr><th>{html.escape(str(task["task"]))}</th>'
        f'<td><strong>{html.escape(", ".join(str(item) for item in task["leader_labels"]))}</strong></td>'
        f'<td>{html.escape(str(task["leader_quality"]))}</td>'
        f'<td>{html.escape(str(task["leader_tokens_per_cell"]))}</td></tr>'
        for task in tasks
    )
    return (
        '<section id="fusion" data-dashboard-view><h2>Task overlap across models</h2>'
        '<div class="callout"><strong>Complete precomputed task comparison.</strong> '
        'Task success is a Yes/No matrix: Yes means every observed cell for that model, task, '
        'and harness succeeded. The provider-token view overlays model lines. Task leaders maximize '
        'strict success across eligible harness cells; tokens break exact ties. raw-api remains visible '
        'as an excluded baseline.</div>'
        '<div class="fusion-controls">'
        '<label for="fusion-task">Task<select id="fusion-task">'
        f'{task_options}</select></label>'
        '<div class="fusion-metric" role="group" aria-label="Overlap metric">'
        '<button type="button" data-fusion-metric="quality" aria-pressed="true">Task success</button>'
        '<button type="button" data-fusion-metric="tokens" aria-pressed="false">Provider tokens</button>'
        '</div></div>'
        '<div id="fusion-leader" class="fusion-leader" aria-live="polite"></div>'
        '<div id="fusion-chart" class="fusion-chart"><p>Task overlap is available when browser scripting is enabled.</p></div>'
        f'<div class="legend fusion-legend">{legend}</div>'
        '<h3>Quality-first leader by task</h3>'
        '<div class="tbl-wrap"><table><thead><tr><th>task</th><th>model leader</th>'
        '<th>strict task success</th><th>mean tokens/test</th></tr></thead>'
        f'<tbody>{rows}</tbody></table></div>'
        f'<script type="application/json" id="fusion-data">{_embedded_json(payload)}</script>'
        '</section>'
    )


def _rate_chart(version: _Version) -> str:
    rows = []
    for condition in version.conditions:
        successes, runs = version.condition_rates.get(condition, (0, 0))
        rate = successes / runs if runs else 0.0
        rows.append(
            (
                condition,
                rate,
                _condition_color(condition, version.conditions),
                f"{successes}/{runs} ({rate * 100:.0f}%)",
            )
        )
    return _svg_hbars(rows)


def _task_rate_chart(version: _Version) -> str:
    rows = []
    for task in version.scenarios:
        successes, runs = version.task_rates.get(task, (0, 0))
        rate = successes / runs if runs else 0.0
        rows.append(
            (
                task,
                rate,
                _version_color(version),
                f"{successes}/{runs} ({rate * 100:.0f}%)",
            )
        )
    return _svg_hbars(rows)


def _task_harness_chart(version: _Version) -> str:
    rows = []
    for task, condition, successes, runs in version.task_harness_rows:
        rate = successes / runs if runs else 0.0
        rows.append(
            (
                f"{task} · {condition}",
                rate,
                _condition_color(condition, version.conditions),
                f"{successes}/{runs} ({rate * 100:.0f}%)",
            )
        )
    return _svg_hbars(rows)


def _cells_table(records: list[dict[str, object]]) -> str:
    rows = []
    for number, record in enumerate(records, start=1):
        for cell in record["cells"]:  # type: ignore[union-attr]
            scores = cell.get("scores") if isinstance(cell, dict) else None
            success = scores.get("task_success") if isinstance(scores, dict) else None
            duration = int(cell.get("duration_ns") or 0) / 1e9
            disposition = str(cell.get("disposition"))
            klass = _DISPOSITION_CLASS.get(
                disposition, "fail" if disposition.startswith("invalid") else ""
            )
            rows.append(
                "<tr>"
                f"<td>Run {number}</td>"
                f"<td>{html.escape(str(cell.get('cell_id')))}</td>"
                f'<td class="{klass}">{html.escape(disposition)}</td>'
                f"<td>{html.escape(str(cell.get('reason_code')))}</td>"
                f"<td>{html.escape(str(success))}</td>"
                f"<td>{int(cell.get('provider_requests') or 0)}</td>"
                f"<td>{int(cell.get('provider_tokens') or 0)}</td>"
                f"<td>{duration:.1f}</td>"
                "</tr>"
            )
    return (
        "<details><summary>All cells</summary>"
        '<div class=\"tbl-wrap\"><table><thead><tr><th>run</th><th>cell</th>'
        "<th>disposition</th><th>reason</th><th>task_success</th><th>requests</th>"
        "<th>tokens</th><th>duration s</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div></details>"
    )



# --------------------------------------------------------------------------
# page assembly


_STYLE = """
:root {
  --brand: #2f4662; --accent: #6f8eaa; --light: #f4f7fa; --muted: #6c7b8a;
  --green: #4f876d; --red: #b55f62; --warn: #b7833d; --border: #d8e0e8;
  --radius: 14px; --shadow: 0 14px 36px rgba(53,75,99,.10), 0 2px 6px rgba(53,75,99,.05);
}
* { box-sizing: border-box; margin: 0; padding: 0; }
body { font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
       background: #eef3f8; color: #263647; line-height: 1.6; min-height: 100vh; }
nav { position: fixed; top: 0; left: 0; right: 0; z-index: 100;
      background: #2f4662;
      display: flex; align-items: center; gap: 8px; padding: 0 28px; height: 52px;
      box-shadow: 0 8px 24px rgba(15,23,42,.28); overflow-x: auto; }
nav a { color: rgba(255,255,255,.78); text-decoration: none; font-size: .78rem;
        font-weight: 600; white-space: nowrap; padding: 5px 11px; border-radius: 999px;
        transition: background .18s ease, color .18s ease; }
nav a:hover { background: rgba(255,255,255,.16); color: #fff; }
nav .sep { color: rgba(255,255,255,.25); user-select: none; }
main { max-width: 1120px; margin: 0 auto; padding: 76px 24px 68px; }
section { position: relative; overflow: hidden; background: #ffffff;
          border: 1px solid rgba(203,213,225,.78); border-radius: var(--radius);
          box-shadow: var(--shadow); padding: 40px 44px; margin-bottom: 30px;
          scroll-margin-top: 64px; }
section::before { content: ''; position: absolute; inset: 0 0 auto; height: 5px;
                  background: #8aa3bd; }
.hero { background: #35516f;
        color: #fff; border: 1px solid rgba(255,255,255,.18); text-align: center;
        padding: 58px 44px; box-shadow: 0 24px 60px rgba(30,41,59,.28); }
.hero::before { height: 0; }
.hero .tag { display: inline-block; background: rgba(255,255,255,.14);
             border: 1px solid rgba(255,255,255,.30); border-radius: 999px;
             padding: 5px 17px; font-size: .8rem; letter-spacing: .07em;
             text-transform: uppercase; margin-bottom: 18px; backdrop-filter: blur(8px); }
.hero h1 { font-size: 2.1rem; font-weight: 760; line-height: 1.25; margin-bottom: 12px;
           text-shadow: 0 3px 16px rgba(15,23,42,.28); }
.hero .subtitle { font-size: 1.02rem; opacity: .84; }
.hero .meta { display: flex; justify-content: center; gap: 38px; flex-wrap: wrap;
              border-top: 1px solid rgba(255,255,255,.22); padding-top: 26px; margin-top: 26px; }
.hero .meta-item .val { font-size: 1.55rem; font-weight: 750; color: #fff; }
.hero .meta-item .lbl { font-size: .78rem; opacity: .72; }
h2 { font-size: 1.42rem; color: var(--brand); font-weight: 750; margin-bottom: 18px; }
h2::after { content: ''; display: block; width: 54px; height: 3px; margin-top: 8px;
            border-radius: 999px; background: var(--accent); }
h3 { font-size: 1.06rem; color: #405a74; font-weight: 680; margin: 28px 0 11px; }
.meta { color: var(--muted); font-size: .88em; margin: .2rem 0 .8rem; }
.callout { border: 1px solid #c7d2fe; border-left: 5px solid var(--accent);
           background: #eff4f8; border-radius: 10px;
           padding: 14px 18px; margin: 14px 0; font-size: .92rem; }
.callout.warn { border-color: #fcd34d; border-left-color: #f59e0b;
                background: #fbf6ec; }
.chip { display: inline-flex; align-items: center; gap: .38rem;
        background: #f3f6f9; border: 1px solid var(--border);
        border-radius: 999px; padding: 3px 11px; font-size: .78rem;
        font-weight: 650; color: var(--brand); margin: 2px; }
.chip i { width: .7rem; height: .7rem; border-radius: 50%; display: inline-block;
          box-shadow: 0 0 0 3px rgba(255,255,255,.85); }
.chip-green { background: #edf6f1; border-color: #a7cdb8; color: #42765e; }
.chip-red { background: #f8eeee; border-color: #d9adaf; color: #9b5558; }
.chip-blue { background: #edf2f8; border-color: #b7c7d8; color: #4f6983; }
.legend { display: flex; gap: .5rem; flex-wrap: wrap; margin: .5rem 0 .8rem; }
.decision-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; margin: 18px 0 26px; }
.decision-card { border: 1px solid #c7d2fe; border-radius: 14px; padding: 19px;
                 background: #f2f6fa; box-shadow: 0 10px 24px rgba(70,89,110,.08);
                 transition: transform .18s ease, box-shadow .18s ease; }
.decision-card:nth-child(2) { border-color: #dfc9a6; background: #faf6ee; }
.decision-card:nth-child(3) { border-color: #b9d3cd; background: #eff7f5; }
.decision-card:hover { transform: translateY(-2px); box-shadow: 0 14px 30px rgba(70,89,110,.12); }
.decision-card.primary { border-color: #b5c5d6; background: #edf3f9; }
.eyebrow { color: #657f9b; font-size: .72rem; font-weight: 750; letter-spacing: .09em; text-transform: uppercase; }
.decision-card:nth-child(2) .eyebrow { color: #a77638; }
.decision-card:nth-child(3) .eyebrow { color: #4f8278; }
.decision-value { color: var(--brand); font-size: 1.38rem; font-weight: 780; margin: 5px 0; }
.decision-value.small { font-size: 1.07rem; }
.decision-note, .metric-note, .cell-note { color: var(--muted); font-size: .8rem; }
.cell-note { display: block; white-space: nowrap; }
.leader-row td { background: #eef4f8 !important; }
.baseline-row { opacity: .72; }
svg.tradeoff { margin: 8px 0 18px; overflow: visible; filter: drop-shadow(0 10px 20px rgba(30,41,59,.08)); }
svg .plot-frame { stroke: rgba(111,142,170,.28); stroke-width: 1.5; }
svg .grid { stroke: rgba(100,116,139,.18); stroke-width: 1; }
svg .grid.vertical { stroke-dasharray: 3 6; }
svg .axis { font: 11px 'Segoe UI', system-ui, sans-serif; fill: #64748b; }
svg .axis-title { font-weight: 650; fill: #475569; letter-spacing: .015em; }
svg .point-stem { stroke-width: 1.5; stroke-dasharray: 3 5; }
svg .tradeoff-point { stroke: #fff; stroke-width: 3; }
svg .tradeoff-label { font: 700 12px 'Segoe UI', system-ui, sans-serif; paint-order: stroke; stroke: #fff; stroke-width: 4px; stroke-linejoin: round; }
.fusion-controls { display: flex; align-items: end; gap: 14px; flex-wrap: wrap; margin: 18px 0; }
.fusion-controls label { display: grid; gap: 5px; color: var(--muted); font-size: .76rem; font-weight: 700; }
.fusion-controls select { min-width: 270px; border: 1px solid #b8c6d4; border-radius: 8px;
                          background: #fff; color: var(--brand); padding: 9px 11px;
                          font: 650 .88rem 'Segoe UI', system-ui, sans-serif; }
.fusion-metric { display: inline-flex; padding: 3px; background: #edf2f6; border-radius: 9px; }
.fusion-metric button { border: 0; border-radius: 7px; background: transparent; color: var(--muted);
                        padding: 8px 12px; font: 650 .8rem 'Segoe UI', system-ui, sans-serif; cursor: pointer; }
.fusion-metric button[aria-pressed="true"] { background: #fff; color: var(--brand); box-shadow: 0 2px 8px rgba(53,75,99,.14); }
.fusion-leader { min-height: 48px; border-left: 4px solid var(--accent); border-radius: 0 9px 9px 0;
                 background: #f1f5f8; color: var(--brand); padding: 12px 16px; font-size: .9rem; font-weight: 650; }
.fusion-chart { min-height: 330px; margin: 16px 0 8px; overflow-x: auto; color: var(--muted); }
.fusion-chart svg { display: block; width: 100%; height: auto; }
svg .fusion-plot { fill: #f6f8fa; stroke: #d8e0e8; stroke-width: 1.5; }
svg .fusion-baseline { fill: #f1edf4; }
svg .fusion-grid { stroke: #dfe5eb; stroke-width: 1; }
svg .fusion-axis { font: 11px 'Segoe UI', system-ui, sans-serif; fill: #6c7b8a; }
svg .fusion-axis-title { font-weight: 650; fill: #405a74; }
svg .fusion-line { fill: none; stroke-width: 3; stroke-linecap: round; stroke-linejoin: round; }
svg .fusion-dot { stroke: #fff; stroke-width: 2.5; }
svg .fusion-binary-cell { stroke: rgba(64,90,116,.16); stroke-width: 1; }
svg .fusion-binary-text { font: 700 12px 'Segoe UI', system-ui, sans-serif; }
svg .fusion-model-label { font: 650 11px 'Segoe UI', system-ui, sans-serif; fill: #405a74; }
.fusion-legend { margin: 8px 0 20px; }
@media (max-width: 760px) { .fusion-controls { display: grid; align-items: stretch; }
  .fusion-controls select { min-width: 0; width: 100%; } .fusion-metric { display: grid; grid-template-columns: 1fr 1fr; }
  .fusion-chart { min-height: 285px; } }
.view-switcher { position: sticky; top: 64px; z-index: 20; display: flex; align-items: center; gap: 18px;
                 background: #f8fafc; border: 1px solid var(--border); border-radius: 12px;
                 box-shadow: 0 10px 28px rgba(53,75,99,.12); padding: 12px 16px; margin: 0 0 22px; }
.view-switcher-copy { display: grid; min-width: max-content; line-height: 1.3; }
.view-switcher-copy strong { color: var(--brand); font-size: .9rem; }
.view-switcher label { display: flex; align-items: center; gap: 10px; margin-left: auto;
                       color: var(--muted); font-size: .78rem; font-weight: 650; }
.view-switcher select { appearance: none; min-width: 220px; border: 1px solid #b8c6d4; border-radius: 8px;
                        background: #fff; color: var(--brand); font: 650 .88rem 'Segoe UI', system-ui, sans-serif;
                        padding: 8px 34px 8px 11px; cursor: pointer;
                        background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='8'%3E%3Cpath d='m1 1 5 5 5-5' fill='none' stroke='%235b7085' stroke-width='2'/%3E%3C/svg%3E");
                        background-repeat: no-repeat; background-position: right 11px center; }
.view-switcher select:focus-visible { outline: 3px solid rgba(111,142,170,.28); outline-offset: 2px; }
.view-status { color: var(--muted); font-size: .76rem; min-width: 145px; }
nav a[aria-current="page"] { background: rgba(255,255,255,.18); color: #fff; }
@media (max-width: 760px) { .decision-grid { grid-template-columns: 1fr; } section { padding: 28px 20px; }
  .view-switcher { position: relative; top: auto; display: grid; gap: 10px; }
  .view-switcher label { display: grid; gap: 5px; margin-left: 0; }
  .view-switcher select { width: 100%; min-width: 0; } .view-status { display: none; } }
.tbl-wrap { overflow-x: auto; border-radius: 10px; }
table { width: 100%; border-collapse: collapse; font-size: .87rem; margin: .5rem 0; }
th { background: #354e6b; color: #fff;
     padding: 10px 13px; text-align: left; font-weight: 650; }
tbody th { background: #f3f6f9; color: var(--brand);
           border-bottom: 1px solid var(--border); }
td { padding: 9px 13px; border-bottom: 1px solid var(--border); vertical-align: top; }
tr:nth-child(even) td { background: rgba(248,250,252,.86); }
tbody tr:hover td { background: #edf4f7; }
.ok { color: var(--green); font-weight: 700; }
.warn { color: var(--warn); font-weight: 700; }
.fail { color: var(--red); font-weight: 700; }
.na { color: var(--muted); }
code { font-size: .8em; word-break: break-all; }
details { margin: 1rem 0 0; }
summary { cursor: pointer; font-weight: 650; color: #4d667f; }
details.internal summary { color: var(--muted); font-weight: 500; font-size: .85rem; }
.mini { background: #e2e8f0; border-radius: 999px; height: 6px; margin-top: 5px; width: 130px; overflow: hidden; }
.mini i { background: var(--accent); border-radius: 999px; height: 6px; display: block; }
svg .lbl { font: 12px 'Segoe UI', system-ui, sans-serif; fill: #334155; }
svg .val { font: 12px 'Segoe UI', system-ui, sans-serif; fill: var(--muted); }
svg .track { fill: #e2e8f0; }
svg .zero { stroke: #94a3b8; stroke-dasharray: 4 3; }
svg .ci { stroke: var(--accent); stroke-width: 2; }
svg .dot { fill: var(--brand); }
footer { color: var(--muted); font-size: .85em; text-align: center; margin-top: 10px; }
@media print { nav, .view-switcher { display: none; } body { background: #fff; }
  section { box-shadow: none; border: 1px solid #ccc; page-break-inside: avoid; }
  section::before { display: none; } [data-dashboard-view][hidden] { display: block !important; }
  main { padding: 0; } }
"""


_INTERACTION = """<script>
(() => {
  const selector = document.querySelector('#view-selector');
  const views = [...document.querySelectorAll('[data-dashboard-view]')];
  if (!selector || views.length === 0) return;

  const valid = new Set(views.map((view) => view.id));
  const status = document.querySelector('#view-status');
  const viewLinks = [...document.querySelectorAll('nav a[href^="#"]')]
    .filter((link) => valid.has(link.hash.slice(1)));
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  const showView = (requested, { scroll = false, updateHash = false } = {}) => {
    const id = valid.has(requested) ? requested : 'comparison';
    views.forEach((view) => { view.hidden = view.id !== id; });
    selector.value = id;
    const label = selector.options[selector.selectedIndex].text;
    if (status) status.textContent = `Showing ${label}`;
    viewLinks.forEach((link) => {
      if (link.hash === `#${id}`) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    });
    if (updateHash) history.replaceState(null, '', `#${id}`);
    if (scroll) {
      document.querySelector(`#${id}`).scrollIntoView({
        behavior: reducedMotion ? 'auto' : 'smooth',
        block: 'start',
      });
    }
  };

  selector.addEventListener('change', () => {
    showView(selector.value, { scroll: true, updateHash: true });
  });
  viewLinks.forEach((link) => {
    link.addEventListener('click', (event) => {
      event.preventDefault();
      showView(link.hash.slice(1), { scroll: true, updateHash: true });
    });
  });
  window.addEventListener('hashchange', () => {
    showView(location.hash.slice(1), { scroll: true });
  });

  const initial = location.hash.slice(1);
  showView(valid.has(initial) ? initial : 'comparison');
})();
</script>"""


_FUSION_INTERACTION = """<script>
(() => {
  const dataNode = document.querySelector('#fusion-data');
  const taskSelect = document.querySelector('#fusion-task');
  const chart = document.querySelector('#fusion-chart');
  const leader = document.querySelector('#fusion-leader');
  const metricButtons = [...document.querySelectorAll('[data-fusion-metric]')];
  if (!dataNode || !taskSelect || !chart || !leader || metricButtons.length === 0) return;

  const data = JSON.parse(dataNode.textContent);
  if (!Array.isArray(data.tasks) || data.tasks.length === 0) return;
  const svgNamespace = 'http://www.w3.org/2000/svg';
  let metric = 'quality';

  const svgNode = (name, attributes = {}, text = '') => {
    const node = document.createElementNS(svgNamespace, name);
    Object.entries(attributes).forEach(([key, value]) => node.setAttribute(key, String(value)));
    if (text) node.textContent = text;
    return node;
  };

  const formatTokens = (value) => {
    if (value >= 1000000) return `${(value / 1000000).toFixed(1)}m`;
    if (value >= 1000) return `${(value / 1000).toFixed(0)}k`;
    return value.toFixed(0);
  };

  const niceMaximum = (value) => {
    if (value <= 0) return 1;
    const magnitude = 10 ** Math.floor(Math.log10(value));
    return Math.ceil((value / magnitude) * 2) / 2 * magnitude;
  };

  const renderBinaryMatrix = (task, width) => {
    const left = 12;
    const right = 12;
    const header = 52;
    const rowHeight = 70;
    const plotWidth = width - left - right;
    const bandWidth = plotWidth / data.conditions.length;
    const height = header + task.models.length * rowHeight + 18;
    const svg = svgNode('svg', {
      viewBox: `0 0 ${width} ${height}`,
      role: 'img',
      'aria-label': `${task.task}: strict task success by model and harness, Yes or No`,
    });
    svg.append(svgNode('rect', {
      x: left,
      y: header - 10,
      width: plotWidth,
      height: task.models.length * rowHeight + 8,
      rx: 14,
      class: 'fusion-plot',
    }));

    data.conditions.forEach((condition, index) => {
      const x = left + bandWidth * index;
      if (condition.baseline) {
        svg.append(svgNode('rect', {
          x,
          y: header - 10,
          width: bandWidth,
          height: task.models.length * rowHeight + 8,
          class: 'fusion-baseline',
        }));
      }
      svg.append(svgNode('text', {
        x: x + bandWidth / 2,
        y: 20,
        'text-anchor': 'middle',
        class: 'fusion-axis fusion-axis-title',
      }, condition.name));
      if (condition.baseline) {
        svg.append(svgNode('text', {
          x: x + bandWidth / 2,
          y: 35,
          'text-anchor': 'middle',
          class: 'fusion-axis',
        }, 'baseline'));
      }
    });

    task.models.forEach((model, rowIndex) => {
      const rowTop = header + rowIndex * rowHeight;
      svg.append(svgNode('circle', {
        cx: left + 9,
        cy: rowTop + 13,
        r: 5,
        fill: model.color,
      }));
      svg.append(svgNode('text', {
        x: left + 20,
        y: rowTop + 17,
        class: 'fusion-model-label',
      }, model.label));
      model.series.forEach((point, columnIndex) => {
        const hasResult = Number(point.cells) > 0;
        const succeeded = hasResult && Number(point.successes) === Number(point.cells);
        const label = hasResult ? (succeeded ? 'Yes' : 'No') : '—';
        const x = left + bandWidth * columnIndex + 5;
        const y = rowTop + 26;
        const cell = svgNode('rect', {
          x,
          y,
          width: bandWidth - 10,
          height: 34,
          rx: 8,
          fill: succeeded ? model.color : '#e8edf1',
          opacity: succeeded ? 0.9 : 1,
          class: 'fusion-binary-cell',
        });
        cell.append(svgNode('title', {},
          `${model.label} — ${point.condition}: ${label} (${point.successes}/${point.cells})`));
        svg.append(cell);
        svg.append(svgNode('text', {
          x: x + (bandWidth - 10) / 2,
          y: y + 22,
          'text-anchor': 'middle',
          fill: succeeded ? '#fff' : '#64748b',
          class: 'fusion-binary-text',
        }, label));
      });
    });
    return svg;
  };

  const renderTokenChart = (task, width) => {
    const allValues = task.models.flatMap((model) => model.series.map((point) =>
      Number(point.tokens_per_cell)));
    const maximum = niceMaximum(Math.max(...allValues, 0));
    const height = 370;
    const left = 72;
    const right = 22;
    const top = 25;
    const bottom = 66;
    const plotWidth = width - left - right;
    const plotHeight = height - top - bottom;
    const bandWidth = plotWidth / data.conditions.length;
    const xFor = (index) => left + bandWidth * (index + 0.5);
    const yFor = (value) => top + plotHeight * (1 - value / maximum);
    const svg = svgNode('svg', {
      viewBox: `0 0 ${width} ${height}`,
      role: 'img',
      'aria-label': `${task.task}: model overlap by harness for provider tokens`,
    });
    svg.append(svgNode('rect', {
      x: left, y: top, width: plotWidth, height: plotHeight, rx: 14, class: 'fusion-plot',
    }));

    data.conditions.forEach((condition, index) => {
      if (condition.baseline) {
        svg.append(svgNode('rect', {
          x: left + bandWidth * index,
          y: top,
          width: bandWidth,
          height: plotHeight,
          class: 'fusion-baseline',
        }));
      }
    });

    for (let index = 0; index <= 4; index += 1) {
      const value = maximum * index / 4;
      const y = yFor(value);
      svg.append(svgNode('line', {
        x1: left, x2: width - right, y1: y, y2: y, class: 'fusion-grid',
      }));
      svg.append(svgNode('text', {
        x: left - 10, y: y + 4, 'text-anchor': 'end', class: 'fusion-axis',
      }, formatTokens(value)));
    }

    data.conditions.forEach((condition, index) => {
      const x = xFor(index);
      svg.append(svgNode('text', {
        x, y: height - 39, 'text-anchor': 'middle', class: 'fusion-axis fusion-axis-title',
      }, condition.name));
      if (condition.baseline) {
        svg.append(svgNode('text', {
          x, y: height - 24, 'text-anchor': 'middle', class: 'fusion-axis',
        }, 'baseline'));
      }
    });

    task.models.forEach((model) => {
      const points = model.series.map((point, index) => ({
        point,
        x: xFor(index),
        y: yFor(Number(point.tokens_per_cell)),
      })).filter((entry) => entry.point.cells > 0);
      if (points.length === 0) return;
      const path = points.map((entry, index) =>
        `${index === 0 ? 'M' : 'L'} ${entry.x.toFixed(1)} ${entry.y.toFixed(1)}`).join(' ');
      svg.append(svgNode('path', {
        d: path, stroke: model.color, class: 'fusion-line', opacity: 0.9,
      }));
      points.forEach((entry) => {
        const dot = svgNode('circle', {
          cx: entry.x, cy: entry.y, r: 6, fill: model.color, class: 'fusion-dot',
        });
        const valueText = `${formatTokens(Number(entry.point.tokens_per_cell))} tokens/test`;
        dot.append(svgNode('title', {}, `${model.label} — ${entry.point.condition}: ${valueText}`));
        svg.append(dot);
      });
    });

    svg.append(svgNode('text', {
      x: 18,
      y: top + plotHeight / 2,
      transform: `rotate(-90 18 ${top + plotHeight / 2})`,
      'text-anchor': 'middle',
      class: 'fusion-axis fusion-axis-title',
    }, 'mean provider tokens/test'));
    return svg;
  };

  const renderFusion = () => {
    const task = data.tasks[Number(taskSelect.value)] || data.tasks[0];
    const width = Math.min(760, Math.max(360, document.documentElement.clientWidth - 72));
    const svg = metric === 'quality'
      ? renderBinaryMatrix(task, width)
      : renderTokenChart(task, width);
    chart.replaceChildren(svg);

    const names = task.leader_labels.join(', ');
    leader.textContent = names
      ? `Quality-first leader: ${names} · ${task.leader_quality} strict success · ${task.leader_tokens_per_cell} mean tokens/test`
      : 'No eligible model cells for this task.';
  };

  taskSelect.addEventListener('change', renderFusion);
  metricButtons.forEach((button) => {
    button.addEventListener('click', () => {
      metric = button.dataset.fusionMetric;
      metricButtons.forEach((item) => item.setAttribute('aria-pressed', String(item === button)));
      renderFusion();
    });
  });
  renderFusion();
})();
</script>"""


def _hero(title: str, versions: list[_Version]) -> str:
    runs = sum(int(version.totals["runs"]) for version in versions)  # type: ignore[arg-type]
    cells = sum(int(version.totals["cells"]) for version in versions)  # type: ignore[arg-type]
    requests = sum(int(version.totals["requests"]) for version in versions)  # type: ignore[arg-type]
    tokens = sum(int(version.totals["tokens"]) for version in versions)  # type: ignore[arg-type]
    items = (
        (str(len(versions)), "versions"),
        (str(runs), "sealed runs"),
        (str(cells), "valid cells"),
        (str(requests), "provider requests"),
        (str(tokens), "provider tokens"),
    )
    meta = "".join(
        f'<div class="meta-item"><div class="val">{html.escape(value)}</div>'
        f'<div class="lbl">{html.escape(label)}</div></div>'
        for value, label in items
    )
    return (
        '<section class="hero" id="overview">'
        '<div class="tag">Diagnostic · no claims</div>'
        f"<h1>{html.escape(title)}</h1>"
        '<p class="subtitle">Sealed Functional V1 Run Records · grouped by manifest version</p>'
        f'<div class="meta">{meta}</div>'
        "</section>"
    )


def _version_section(version: _Version) -> str:
    readout = version.readout
    conditions = [str(item) for item in readout["conditions"]]  # type: ignore[index]
    margins = readout["reference_margins"]
    return (
        f'<section id="v{version.index}" data-dashboard-view>'
        f"<h2>Version {version.index}: {version.heading}</h2>"
        '<div class="legend">'
        f'<span class="chip chip-blue">blocks {readout["block_count"]}</span>'
        f'<span class="chip chip-blue">cells {readout["data_quality"]["cells"]}</span>'  # type: ignore[index]
        f'<span class="chip chip-blue">missing task_success {readout["data_quality"]["missing_task_success"]}</span>'  # type: ignore[index]
        f'<span class="chip">margins (annotation): task_success ±{margins["task_success_worthwhile_pp"]} pp</span>'  # type: ignore[index]
        "</div>"
        f"{_token_warning_callout(readout)}"
        f"<h3>Runs</h3>{_runs_table(version.records)}"
        f"<h3>Provider tokens by run</h3>{_run_token_chart(version)}"
        f"<h3>Provider tokens by test</h3>{_task_token_chart(version)}"
        f"<h3>Provider tokens by test × harness</h3>{_task_harness_token_chart(version)}"
        f"<h3>Provider tokens by harness</h3>{_harness_token_chart(version)}"
        f"<h3>Task-success rate by condition</h3>{_legend(conditions)}{_rate_chart(version)}"
        f"<h3>Task-success rate by test</h3>{_task_rate_chart(version)}"
        f"<h3>Task success by test</h3>{_matrix_table(readout)}"
        f"<h3>Task-success rate by test × harness</h3>{_legend(conditions)}{_task_harness_chart(version)}"
        f"{_cells_table(version.records)}"
        f"{_internal_identities(version)}"
        "</section>"
    )


def _view_switcher(versions: list[_Version]) -> str:
    options = [
        '<option value="comparison">Harness comparison</option>',
        '<option value="fusion">Task overlap</option>',
    ]
    options.extend(
        f'<option value="v{version.index}">{html.escape(version.display)}</option>'
        for version in versions
    )
    return (
        '<div class="view-switcher">'
        '<div class="view-switcher-copy"><span class="eyebrow">Focused view</span>'
        '<strong>Choose comparison, task overlap, or one model</strong></div>'
        '<label for="view-selector">Dashboard view'
        f'<select id="view-selector">{"".join(options)}</select></label>'
        '<span id="view-status" class="view-status" aria-live="polite">'
        'Showing Harness comparison</span>'
        '</div>'
    )


def build_dashboard(
    paths: list[Path], title: str, names_path: Path | None = None
) -> str:
    if not paths:
        raise DashboardError("at least one run record is required")
    groups = _grouped(paths)
    labels = _infer_names(groups)
    labels.update(
        _resolve_names(
            _load_names(names_path), [manifest for manifest, _, _ in groups]
        )
    )
    versions: list[_Version] = []
    for index, (manifest, group_paths, records) in enumerate(groups, start=1):
        readout = build_readout(group_paths)
        versions.append(
            _Version(index, manifest, labels.get(manifest), readout, records)
        )
    comparison = build_comparison(
        [
            ComparisonGroup(
                manifest_identity=version.manifest,
                label=version.display,
                records=tuple(version.records),
            )
            for version in versions
        ]
    )
    sections = [_comparison_section(comparison), _fusion_section(versions, comparison)]
    sections.extend(_version_section(version) for version in versions)
    links = [
        '<a href="#overview">Overview</a>',
        '<a href="#comparison">Comparison</a>',
        '<a href="#fusion">Task overlap</a>',
    ]
    links.extend(
        f'<a href="#v{version.index}">{html.escape(version.display)}</a>'
        for version in versions
    )
    navigation = '<span class="sep">›</span>'.join(links)
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">'
        f"<title>{html.escape(title)}</title><style>{_STYLE}</style></head><body>"
        f"<nav>{navigation}</nav><main>"
        f"{_hero(title, versions)}"
        f'<div class="callout warn">{html.escape(_BANNER)}</div>'
        f"{_view_switcher(versions)}"
        f"{''.join(sections)}"
        '<footer>schema: harness-comparison/v1 + measurement-readout-v1 · authority: none · comparison: descriptive only</footer>'
        "</main>"
        f"{_INTERACTION}"
        f"{_FUSION_INTERACTION}"
        "</body></html>\n"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="dashboard",
        description="Render sealed Run Records into one static no-claims HTML page.",
    )
    parser.add_argument("records", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--title", default="Functional V1 results")
    parser.add_argument(
        "--names",
        type=Path,
        default=None,
        help="JSON file mapping manifest-identity prefixes to display labels",
    )
    arguments = parser.parse_args(argv)
    try:
        page = build_dashboard(
            list(arguments.records), str(arguments.title), arguments.names
        )
        arguments.output.write_text(page, encoding="utf-8")
    except (DashboardError, ReadoutError, OSError) as error:
        print(f"dashboard: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
