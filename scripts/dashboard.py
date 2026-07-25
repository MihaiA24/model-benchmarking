"""Static, no-claims results dashboard over sealed Functional V1 Run Records.

One self-contained HTML page from ``run-record.json`` paths (issue #109).
Records are grouped by ``manifest_identity`` — the benchmark's version key —
and every group is validated and analyzed by ``scripts/readout.py``'s
``build_readout`` (same fail-closed rules, same statistics); the dashboard
adds presentation only: a hero summary, tables, inline-SVG charts, and a
display-only cross-version comparison of observed rates. stdlib-only, zero
JavaScript, deterministic output bytes, every record field escaped.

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

try:  # imported as scripts.dashboard (tests) or executed from scripts/
    from scripts.readout import ReadoutError, build_readout, load_sealed_run_record
except ImportError:  # pragma: no cover - script-execution fallback
    from readout import ReadoutError, build_readout, load_sealed_run_record


_BANNER = "Diagnostic readout — no claims. Reference margins are annotation only."
_KNOWN_COLORS = {
    "omp": "#2e86de",
    "opencode": "#d97706",
    "hermes": "#16a34a",
    "raw-api": "#8b5cf6",
}
_VERSION_COLORS = (
    "#2563eb", "#db2777", "#16a34a", "#0ea5e9",
    "#f97316", "#a855f7", "#0f766e", "#dc2626",
    "#1d4ed8", "#ca8a04", "#9333ea", "#0d9488",
)
_EXTRA_COLORS = ("#e15759", "#76b7b2", "#edc948", "#b07aa1")
_AGG_COLOR = "#475569"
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


def _minibar(value: float | int, maximum: float | int) -> str:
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
        "<tr><th>manifest</th>"
        f"<td colspan=\"2\"><code>{html.escape(version.manifest)}</code></td></tr>",
        "<tr><th>resolved manifest</th>"
        f"<td colspan=\"2\"><code>{html.escape(str(version.readout['resolved_manifest_identity']))}</code></td></tr>",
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








def _version_legend(versions: list[_Version]) -> str:
    chips = "".join(
        f'<span class="chip"><i style="background:{_version_color(version)}"></i>'
        f"{html.escape(version.tag)}</span>"
        for version in versions
    )
    return f"<div class=\"legend\">{chips}</div>"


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


def _comparison_mode_harness_token_chart(versions: list[_Version]) -> str:
    conditions = sorted(
        {
            str(condition)
            for version in versions
            for condition in version.readout["conditions"]  # type: ignore[index]
        }
    )
    entries: list[tuple[str, int, str, str]] = []
    for condition in conditions:
        all_models = 0
        for version in versions:
            tokens = version.harness_tokens.get(condition, 0)
            all_models += tokens
            entries.append(
                (
                    f"{condition} · {version.tag}",
                    tokens,
                    _condition_color(condition, conditions),
                    f"{tokens} tok",
                )
            )
        entries.append(
            (f"{condition} · all models", all_models, _AGG_COLOR, f"{all_models} tok")
        )
    max_tokens = max((tokens for _, tokens, _, _ in entries), default=0)
    rows = []
    for label, tokens, color, text in entries:
        rows.append(
            (label, tokens / max_tokens if max_tokens else 0.0, color, text),
        )
    return _svg_hbars(rows)


def _comparison_mode_harness_token_table(versions: list[_Version]) -> str:
    conditions = sorted(
        {
            str(condition)
            for version in versions
            for condition in version.readout["conditions"]  # type: ignore[index]
        }
    )
    header = "".join(f"<th>{html.escape(version.tag)}</th>" for version in versions)
    header += "<th>all models</th>"
    rows = []
    for condition in conditions:
        all_models = 0
        values = []
        for version in versions:
            tokens = version.harness_tokens.get(condition, 0)
            all_models += tokens
            values.append(f"<td>{tokens}</td>")
        values.append(f"<td>{all_models}</td>")
        rows.append(f"<tr><th>{html.escape(condition)}</th>{''.join(values)}</tr>")
    return (
        f'<div class="tbl-wrap"><table><thead><tr><th>condition</th>{header}</tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def _comparison_task_chart(versions: list[_Version]) -> str:
    tasks = sorted({task for version in versions for task in version.scenarios})
    rows = []
    for task in tasks:
        for version in versions:
            successes, runs = version.task_rates.get(task, (0, 0))  # type: ignore[union-attr]
            rate = successes / runs if runs else 0.0
            rows.append(
                (
                    f"{task} · {version.tag}",
                    rate,
                    _version_color(version),
                    f"{successes}/{runs} ({rate * 100:.0f}%)",
                )
            )
    return _svg_hbars(rows)


def _comparison_task_table(versions: list[_Version]) -> str:
    tasks = sorted({task for version in versions for task in version.scenarios})
    header = "".join(f"<th>{html.escape(version.tag)}</th>" for version in versions)
    rows = []
    for task in tasks:
        values = []
        for version in versions:
            successes, runs = version.task_rates.get(task, (0, 0))  # type: ignore[union-attr]
            values.append(
                f'<td style="{_rate_style(successes, runs)}">{successes}/{runs}</td>'
            )
        rows.append(f"<tr><th>{html.escape(task)}</th>{''.join(values)}</tr>")
    return (
        f'<div class="tbl-wrap"><table><thead><tr><th>task</th>{header}</tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def _comparison_task_token_chart(versions: list[_Version]) -> str:
    tasks = sorted({task for version in versions for task in version.scenarios})
    entries: list[tuple[str, int, str, str]] = []
    for task in tasks:
        all_models = 0
        for version in versions:
            tokens = version.task_tokens.get(task, 0)
            all_models += tokens
            entries.append(
                (f"{task} · {version.tag}", tokens, _version_color(version), f"{tokens} tok")
            )
        entries.append((f"{task} · all models", all_models, _AGG_COLOR, f"{all_models} tok"))
    max_tokens = max((tokens for _, tokens, _, _ in entries), default=0)
    rows = []
    for label, tokens, color, text in entries:
        rows.append(
            (label, tokens / max_tokens if max_tokens else 0.0, color, text),
        )
    return _svg_hbars(rows)


def _comparison_task_token_table(versions: list[_Version]) -> str:
    tasks = sorted({task for version in versions for task in version.scenarios})
    header = "".join(f"<th>{html.escape(version.tag)}</th>" for version in versions)
    header += "<th>all models</th>"
    rows = []
    for task in tasks:
        all_models = 0
        values = []
        for version in versions:
            tokens = version.task_tokens.get(task, 0)
            all_models += tokens
            values.append(f"<td>{tokens}</td>")
        values.append(f"<td>{all_models}</td>")
        rows.append(f"<tr><th>{html.escape(task)}</th>{''.join(values)}</tr>")
    return (
        f'<div class="tbl-wrap"><table><thead><tr><th>task</th>{header}</tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def _comparison_task_harness_token_chart(versions: list[_Version]) -> str:
    tasks = sorted({task for version in versions for task in version.scenarios})
    conditions = sorted(
        {
            str(condition)
            for version in versions
            for condition in version.readout["conditions"]  # type: ignore[index]
        }
    )
    entries: list[tuple[str, int, str, str]] = []
    for task in tasks:
        for condition in conditions:
            all_models = 0
            for version in versions:
                tokens = version.task_harness_tokens.get(task, {}).get(condition, 0)
                all_models += tokens
                entries.append(
                    (
                        f"{task} · {condition} · {version.tag}",
                        tokens,
                        _condition_color(condition, conditions),
                        f"{tokens} tok",
                    )
                )
            entries.append(
                (
                    f"{task} · {condition} · all models",
                    all_models,
                    _AGG_COLOR,
                    f"{all_models} tok",
                )
            )
    max_tokens = max((tokens for _, tokens, _, _ in entries), default=0)
    rows = []
    for label, tokens, color, text in entries:
        rows.append(
            (label, tokens / max_tokens if max_tokens else 0.0, color, text),
        )
    return _svg_hbars(rows)


def _comparison_task_harness_token_table(versions: list[_Version]) -> str:
    tasks = sorted({task for version in versions for task in version.scenarios})
    conditions = sorted(
        {
            str(condition)
            for version in versions
            for condition in version.readout["conditions"]  # type: ignore[index]
        }
    )
    header = "".join(f"<th>{html.escape(version.tag)}</th>" for version in versions)
    header += "<th>all models</th>"
    rows = []
    for task in tasks:
        for condition in conditions:
            all_models = 0
            values = []
            for version in versions:
                tokens = version.task_harness_tokens.get(task, {}).get(condition, 0)
                all_models += tokens
                values.append(f"<td>{tokens}</td>")
            values.append(f"<td>{all_models}</td>")
            rows.append(
                f"<tr><th>{html.escape(task)} · {html.escape(condition)}</th>"
                f"{''.join(values)}</tr>"
            )
    return (
        f'<div class="tbl-wrap"><table><thead><tr><th>task × condition</th>{header}</tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def _comparison_section(versions: list[_Version]) -> str:
    conditions = sorted(
        {
            str(condition)
            for version in versions
            for condition in version.readout["conditions"]  # type: ignore[union-attr]
        }
    )
    bar_rows = []
    for condition in conditions:
        color = _condition_color(condition, conditions)
        for version in versions:
            successes, runs = version.condition_rates.get(condition, (0, 0))  # type: ignore[union-attr]
            rate = successes / runs if runs else 0.0
            bar_rows.append(
                (
                    f"{condition} · {version.tag}",
                    rate,
                    color,
                    f"{successes}/{runs} ({rate * 100:.0f}%)",
                )
            )
    header = "".join(
        f"<th>{html.escape(version.tag)}</th>" for version in versions
    )
    condition_rows = []
    for condition in conditions:
        cells = []
        for version in versions:
            successes, runs = version.condition_rates.get(condition, (0, 0))  # type: ignore[union-attr]
            cells.append(
                f'<td style="{_rate_style(successes, runs)}">{successes}/{runs}</td>'
            )
        condition_rows.append(
            f"<tr><th>{html.escape(condition)}</th>{''.join(cells)}</tr>"
        )
    totals_row = "".join(
        f"<td>{version.totals['runs']} runs · {version.totals['tokens']} tok</td>"
        for version in versions
    )
    task_table = _comparison_task_table(versions)
    task_bars = _comparison_task_chart(versions)
    task_token_table = _comparison_task_token_table(versions)
    task_token_bars = _comparison_task_token_chart(versions)
    task_harness_token_table = _comparison_task_harness_token_table(versions)
    task_harness_token_bars = _comparison_task_harness_token_chart(versions)
    harness_token_table = _comparison_mode_harness_token_table(versions)
    harness_token_bars = _comparison_mode_harness_token_chart(versions)
    return (
        '<section id="comparison"><h2>Cross-version comparison</h2>'
        '<div class="callout warn">Observed task-success rates, display-only — '
        'no cross-version statistics or claims.</div>'
        f"{_legend(conditions)}{_svg_hbars(bar_rows)}"
        f'<div class="tbl-wrap"><table><thead><tr><th>condition</th>{header}</tr></thead>'
        f"<tbody>{''.join(condition_rows)}"
        f"<tr><th>totals</th>{totals_row}</tr></tbody></table></div>"
        '<h3>Task-success rate by task/model</h3>'
        f"{_version_legend(versions)}{task_bars}{task_table}"
        '<h3>Provider tokens by task/model</h3>'
        f"{_version_legend(versions)}{task_token_bars}{task_token_table}"
        '<h3>Provider tokens by task × harness/model</h3>'
        f"{_legend(conditions)}{task_harness_token_bars}{task_harness_token_table}"
        '<h3>Provider tokens by mode/harness/model</h3>'
        f"{_legend(conditions)}{harness_token_bars}{harness_token_table}"
        "</section>"
    )
    conditions = sorted(
        {
            str(condition)
            for version in versions
            for condition in version.readout["conditions"]  # type: ignore[union-attr]
        }
    )
    bar_rows = []
    for condition in conditions:
        color = _condition_color(condition, conditions)
        for version in versions:
            successes, runs = version.condition_rates.get(condition, (0, 0))  # type: ignore[union-attr]
            rate = successes / runs if runs else 0.0
            bar_rows.append(
                (
                    f"{condition} · {version.tag}",
                    rate,
                    color,
                    f"{successes}/{runs} ({rate * 100:.0f}%)",
                )
            )
    header = "".join(
        f"<th>{html.escape(version.tag)}</th>" for version in versions
    )
    condition_rows = []
    for condition in conditions:
        cells = []
        for version in versions:
            successes, runs = version.condition_rates.get(condition, (0, 0))  # type: ignore[union-attr]
            cells.append(
                f'<td style="{_rate_style(successes, runs)}">{successes}/{runs}</td>'
            )
        condition_rows.append(
            f"<tr><th>{html.escape(condition)}</th>{''.join(cells)}</tr>"
        )
    totals_row = "".join(
        f"<td>{version.totals['runs']} runs · {version.totals['tokens']} tok</td>"
        for version in versions
    )
    task_table = _comparison_task_table(versions)
    task_bars = _comparison_task_chart(versions)
    task_token_table = _comparison_task_token_table(versions)
    task_token_bars = _comparison_task_token_chart(versions)
    task_harness_token_table = _comparison_task_harness_token_table(versions)
    task_harness_token_bars = _comparison_task_harness_token_chart(versions)
    return (
        '<section id="comparison"><h2>Cross-version comparison</h2>'
        '<div class="callout warn">Observed task-success rates, display-only — '
        "no cross-version statistics or claims.</div>"
        f"{_legend(conditions)}{_svg_hbars(bar_rows)}"
        f'<div class="tbl-wrap"><table><thead><tr><th>condition</th>{header}</tr></thead>'
        f"<tbody>{''.join(condition_rows)}"
        f"<tr><th>totals</th>{totals_row}</tr></tbody></table></div>"
        '<h3>Task-success rate by task/model</h3>'
        f"{_version_legend(versions)}{task_bars}{task_table}"
        '<h3>Provider tokens by task/model</h3>'
        f"{_version_legend(versions)}{task_token_bars}{task_token_table}"
        '<h3>Provider tokens by task × harness/model</h3>'
        f"{_legend(conditions)}{task_harness_token_bars}{task_harness_token_table}"
        "</section>"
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
  --brand: #1e3a5f; --accent: #2e86de; --light: #f4f7fb; --muted: #6b7280;
  --green: #16a34a; --red: #dc2626; --warn: #d97706; --border: #dde3ec;
  --radius: 10px; --shadow: 0 2px 12px rgba(30,58,95,.08);
}
* { box-sizing: border-box; margin: 0; padding: 0; }
body { font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
       background: #eef2f8; color: #1a2535; line-height: 1.6; }
nav { position: fixed; top: 0; left: 0; right: 0; z-index: 100;
      background: var(--brand); display: flex; align-items: center; gap: 8px;
      padding: 0 28px; height: 52px; box-shadow: 0 2px 8px rgba(0,0,0,.25);
      overflow-x: auto; }
nav a { color: rgba(255,255,255,.75); text-decoration: none; font-size: .78rem;
        font-weight: 500; white-space: nowrap; padding: 4px 10px;
        border-radius: 4px; }
nav a:hover { background: rgba(255,255,255,.12); color: #fff; }
nav .sep { color: rgba(255,255,255,.2); user-select: none; }
main { max-width: 1060px; margin: 0 auto; padding: 72px 24px 64px; }
section { background: #fff; border-radius: var(--radius); box-shadow: var(--shadow);
          padding: 40px 44px; margin-bottom: 30px;
          border-top: 4px solid var(--accent); scroll-margin-top: 64px; }
.hero { background: linear-gradient(135deg, var(--brand) 0%, #2557a7 100%);
        color: #fff; border-top: none; text-align: center; padding: 56px 44px; }
.hero .tag { display: inline-block; background: rgba(255,255,255,.15);
             border: 1px solid rgba(255,255,255,.25); border-radius: 20px;
             padding: 4px 16px; font-size: .8rem; letter-spacing: .06em;
             text-transform: uppercase; margin-bottom: 18px; }
.hero h1 { font-size: 2rem; font-weight: 700; line-height: 1.25; margin-bottom: 12px; }
.hero .subtitle { font-size: 1.02rem; opacity: .8; }
.hero .meta { display: flex; justify-content: center; gap: 38px; flex-wrap: wrap;
              border-top: 1px solid rgba(255,255,255,.2); padding-top: 26px;
              margin-top: 26px; }
.hero .meta-item .val { font-size: 1.5rem; font-weight: 700; }
.hero .meta-item .lbl { font-size: .78rem; opacity: .7; }
h2 { font-size: 1.4rem; color: var(--brand); font-weight: 700; margin-bottom: 18px; }
h3 { font-size: 1.05rem; color: var(--brand); font-weight: 600; margin: 26px 0 10px; }
.meta { color: var(--muted); font-size: .88em; margin: .2rem 0 .8rem; }
.callout { border-left: 4px solid var(--accent); background: var(--light);
           border-radius: 0 8px 8px 0; padding: 13px 18px; margin: 14px 0;
           font-size: .92rem; }
.callout.warn { border-color: var(--warn); background: #fffbeb; }
.chip { display: inline-flex; align-items: center; gap: .38rem;
        background: var(--light); border: 1px solid var(--border);
        border-radius: 6px; padding: 2px 10px; font-size: .78rem;
        font-weight: 600; color: var(--brand); margin: 2px; }
.chip i { width: .68rem; height: .68rem; border-radius: 3px; display: inline-block; }
.chip-green { background: #f0fdf4; border-color: #86efac; color: #15803d; }
.chip-red { background: #fef2f2; border-color: #fca5a5; color: #b91c1c; }
.chip-blue { background: #eff6ff; border-color: #93c5fd; color: #1d4ed8; }
.legend { display: flex; gap: .5rem; flex-wrap: wrap; margin: .5rem 0 .8rem; }
.tbl-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: .87rem; margin: .5rem 0; }
th { background: var(--brand); color: #fff; padding: 9px 13px; text-align: left;
     font-weight: 600; }
tbody th { background: #f8fafc; color: var(--brand); border-bottom: 1px solid var(--border); }
td { padding: 8px 13px; border-bottom: 1px solid var(--border); vertical-align: top; }
tr:nth-child(even) td { background: #f8fafc; }
.ok { color: var(--green); font-weight: 700; }
.warn { color: var(--warn); font-weight: 700; }
.fail { color: var(--red); font-weight: 700; }
.na { color: var(--muted); }
code { font-size: .8em; word-break: break-all; }
details { margin: 1rem 0 0; }
summary { cursor: pointer; font-weight: 600; color: var(--brand); }
details.internal summary { color: var(--muted); font-weight: 500; font-size: .85rem; }
.mini { background: #e5e7eb; border-radius: 3px; height: 5px; margin-top: 5px;
        width: 130px; }
.mini i { background: var(--accent); border-radius: 3px; height: 5px; display: block; }
svg .lbl { font: 12px 'Segoe UI', system-ui, sans-serif; fill: #374151; }
svg .val { font: 12px 'Segoe UI', system-ui, sans-serif; fill: var(--muted); }
svg .track { fill: #e8edf5; }
svg .zero { stroke: #9aa7bd; stroke-dasharray: 4 3; }
svg .ci { stroke: var(--accent); stroke-width: 2; }
svg .dot { fill: var(--brand); }
footer { color: var(--muted); font-size: .85em; text-align: center; margin-top: 8px; }
@media print { nav { display: none; } body { background: #fff; }
  section { box-shadow: none; border: 1px solid #ccc; page-break-inside: avoid; }
  main { padding: 0; } }
"""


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
        f'<section id="v{version.index}">'
        f"<h2>Version {version.index}: {version.heading}</h2>"
        f'<div class="legend">'
        f'<span class="chip chip-blue">blocks {readout["block_count"]}</span>'
        f'<span class="chip chip-blue">cells {readout["data_quality"]["cells"]}</span>'  # type: ignore[index]
        f'<span class="chip chip-blue">missing task_success {readout["data_quality"]["missing_task_success"]}</span>'  # type: ignore[index]
        f'<span class="chip">margins (annotation): task_success ±{margins["task_success_worthwhile_pp"]} pp</span>'  # type: ignore[index]
        "</div>"
        f"{_token_warning_callout(readout)}"
        f"<h3>Runs</h3>{_runs_table(version.records)}"
        f"<h3>Provider tokens by run</h3>{_run_token_chart(version)}"
        f"<h3>Provider tokens by task</h3>{_task_token_chart(version)}"
        f"<h3>Provider tokens by task × harness</h3>{_task_harness_token_chart(version)}"
        f"<h3>Provider tokens by mode/harness</h3>{_harness_token_chart(version)}"
        f"<h3>Task-success rate by condition</h3>{_legend(conditions)}{_rate_chart(version)}"
        f"<h3>Task-success rate by task/model</h3>{_task_rate_chart(version)}"
        f"<h3>Task success by scenario</h3>{_matrix_table(readout)}"
        f"<h3>Task-success rate by task × harness</h3>{_legend(conditions)}{_task_harness_chart(version)}"
        f"{_cells_table(version.records)}"
        f"{_internal_identities(version)}"
        "</section>"
    )
    readout = version.readout
    conditions = [str(item) for item in readout["conditions"]]  # type: ignore[index]
    margins = readout["reference_margins"]
    return (
        f'<section id="v{version.index}">'
        f"<h2>Version {version.index}: {version.heading}</h2>"
        f'<div class="legend">'
        f'<span class="chip chip-blue">blocks {readout["block_count"]}</span>'
        f'<span class="chip chip-blue">cells {readout["data_quality"]["cells"]}</span>'  # type: ignore[index]
        f'<span class="chip chip-blue">missing task_success {readout["data_quality"]["missing_task_success"]}</span>'  # type: ignore[index]
        f'<span class="chip">margins (annotation): task_success ±{margins["task_success_worthwhile_pp"]} pp</span>'  # type: ignore[index]
        "</div>"
        f"{_token_warning_callout(readout)}"
        f"<h3>Runs</h3>{_runs_table(version.records)}"
        f'<h3>Provider tokens by run</h3>{_run_token_chart(version)}'
        f'<h3>Provider tokens by task</h3>{_task_token_chart(version)}'
        f'<h3>Provider tokens by task × harness</h3>{_task_harness_token_chart(version)}'
        f'<h3>Task-success rate by condition</h3>{_legend(conditions)}{_rate_chart(version)}'
        f'<h3>Task-success rate by task/model</h3>{_task_rate_chart(version)}'
        f'<h3>Task success by scenario</h3>{_matrix_table(readout)}'
        f'<h3>Task-success rate by task × harness</h3>{_legend(conditions)}{_task_harness_chart(version)}'
        f"{_cells_table(version.records)}"
        f"{_internal_identities(version)}"
        "</section>"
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
    sections = []
    for index, (manifest, group_paths, records) in enumerate(groups, start=1):
        readout = build_readout(group_paths)
        version = _Version(index, manifest, labels.get(manifest), readout, records)
        versions.append(version)
        sections.append(_version_section(version))
    links = ['<a href="#overview">Overview</a>']
    links.extend(
        f'<a href="#v{version.index}">{html.escape(version.display)}</a>'
        for version in versions
    )
    if len(versions) > 1:
        links.append('<a href="#comparison">Comparison</a>')
        sections.append(_comparison_section(versions))
    navigation = '<span class="sep">›</span>'.join(links)
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">'
        f"<title>{html.escape(title)}</title><style>{_STYLE}</style></head><body>"
        f"<nav>{navigation}</nav><main>"
        f"{_hero(title, versions)}"
        f'<div class="callout warn">{html.escape(_BANNER)}</div>'
        f"{''.join(sections)}"
        "<footer>schema: measurement-readout-v1 · authority: none · claims: none</footer>"
        "</main></body></html>\n"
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
