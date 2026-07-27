"""Export one sealed Functional V1 run as a self-contained session handoff."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from model_benchmark.declarations.canonical import (
    CanonicalizationError,
    load_canonical_json,
)

try:
    from scripts.readout import ReadoutError, load_sealed_run_record
except ImportError:  # pragma: no cover - direct execution from scripts/
    from readout import ReadoutError, load_sealed_run_record


HANDOFF_SCHEMA = "model-benchmark-session-handoff/v1"
_PURPOSE = "Self-contained compact handoff of one sealed Functional V1 benchmark run."
_HEX_64 = re.compile(r"[0-9a-f]{64}")
_GIT_COMMIT = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


class SessionExportError(ValueError):
    """Sealed evidence cannot produce a session handoff."""


def _object(value: object, label: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise SessionExportError(f"{label} is not an object")
    return value


def _required_str(value: dict[str, object], key: str, label: str) -> str:
    item = value.get(key)
    if not isinstance(item, str):
        raise SessionExportError(f"{label}.{key} is not a string")
    return item


def _required_int(value: dict[str, object], key: str, label: str) -> int:
    item = value.get(key)
    if isinstance(item, bool) or not isinstance(item, int):
        raise SessionExportError(f"{label}.{key} is not an integer")
    return item


def _required_bool(value: dict[str, object], key: str, label: str) -> bool:
    item = value.get(key)
    if not isinstance(item, bool):
        raise SessionExportError(f"{label}.{key} is not a boolean")
    return item


def _list(value: object, label: str) -> list[object]:
    if not isinstance(value, list):
        raise SessionExportError(f"{label} is not an array")
    return value


def _read_canonical_object(path: Path, label: str) -> tuple[bytes, dict[str, object]]:
    try:
        data = path.read_bytes()
        value = load_canonical_json(data)
    except (OSError, CanonicalizationError) as error:
        raise SessionExportError(f"cannot read {label} {path}: {error}") from error
    return data, _object(value, label)


def _verify_digest(data: bytes, identity: str, label: str) -> None:
    digest = identity.rsplit(":", 1)[-1]
    if _HEX_64.fullmatch(digest) is None or hashlib.sha256(data).hexdigest() != digest:
        raise SessionExportError(f"{label} identity does not match its bytes")


def _read_verified_object(
    path: Path, identity: str, label: str
) -> dict[str, object]:
    data, value = _read_canonical_object(path, label)
    _verify_digest(data, identity, label)
    return value


def _read_json_lines(path: Path, label: str) -> list[dict[str, object]]:
    try:
        data = path.read_bytes()
    except OSError as error:
        raise SessionExportError(f"cannot read {label} {path}: {error}") from error
    events: list[dict[str, object]] = []
    for number, line in enumerate(data.splitlines(), start=1):
        if not line:
            continue
        try:
            value = load_canonical_json(line)
        except CanonicalizationError as error:
            raise SessionExportError(
                f"{label} {path}:{number} is not canonical JSON: {error}"
            ) from error
        events.append(_object(value, f"{label} line {number}"))
    return events


def _decimal(value: object, label: str) -> Decimal:
    if not isinstance(value, str):
        raise SessionExportError(f"{label} is not a decimal string")
    try:
        parsed = Decimal(value)
    except InvalidOperation as error:
        raise SessionExportError(f"{label} is not a decimal string") from error
    if not parsed.is_finite():
        raise SessionExportError(f"{label} is not finite")
    return parsed


def _decimal_text(value: Decimal) -> str:
    return format(value, "f")


def _seconds(nanoseconds: int) -> float:
    return float(Decimal(nanoseconds) / Decimal(1_000_000_000))


def _timestamp(value: str, label: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise SessionExportError(f"{label} is not an ISO-8601 timestamp") from error
    if parsed.utcoffset() is None:
        raise SessionExportError(f"{label} has no UTC offset")
    return parsed


def _request_handoff(event: dict[str, object], label: str) -> dict[str, object]:
    input_tokens = sum(
        _required_int(event, key, label) if key in event else 0
        for key in (
            "input_tokens",
            "cache_creation_input_tokens",
            "cache_read_input_tokens",
        )
    )
    output_tokens = _required_int(event, "output_tokens", label)
    provider_tokens = _required_int(event, "provider_tokens", label)
    if input_tokens + output_tokens != provider_tokens:
        raise SessionExportError(f"{label} directional tokens do not match provider_tokens")

    components = _object(event.get("cost_components_usd"), f"{label}.cost_components_usd")
    output_cost = _decimal(components.get("output"), f"{label}.cost_components_usd.output")
    input_cost = sum(
        (
            _decimal(component, f"{label}.cost_components_usd.{name}")
            for name, component in components.items()
            if name != "output"
        ),
        Decimal(0),
    )
    derived_cost = _decimal(event.get("provider_cost_usd"), f"{label}.provider_cost_usd")
    if input_cost + output_cost != derived_cost:
        raise SessionExportError(f"{label} cost components do not match provider_cost_usd")

    reported = event.get("provider_reported_cost_usd")
    if reported is not None:
        _decimal(reported, f"{label}.provider_reported_cost_usd")
    _required_str(event, "pricing_record_identity", label)
    return {
        "budget_events": _list(event.get("budget_events"), f"{label}.budget_events"),
        "cost_overshoot_usd": _required_str(event, "cost_overshoot_usd", label),
        "derived_cost_usd": _decimal_text(derived_cost),
        "duration_ns": _required_int(event, "duration_ns", label),
        "index": _required_int(event, "request_index", label),
        "input_cost_usd": _decimal_text(input_cost),
        "input_tokens": input_tokens,
        "output_cost_usd": _decimal_text(output_cost),
        "output_tokens": output_tokens,
        "provider_reported_cost_usd": reported,
        "provider_tokens": provider_tokens,
        "reason_code": event.get("reason_code"),
        "status": _required_int(event, "status", label),
        "token_overshoot": _required_int(event, "token_overshoot", label),
    }


def _verified_proxy_events(
    cell_dir: Path,
    result_bundle_identity: str,
    terminal_details: dict[str, object],
) -> list[dict[str, object]]:
    bundle = cell_dir / "bundle"
    inventory_data, inventory = _read_canonical_object(
        bundle / "inventory.json", "Result Bundle inventory"
    )
    _verify_digest(inventory_data, result_bundle_identity, "Result Bundle")
    try:
        identity_text = (cell_dir / "bundle.identity").read_text(encoding="ascii")
    except OSError as error:
        raise SessionExportError(f"cannot read Result Bundle identity: {error}") from error
    if identity_text != result_bundle_identity + "\n":
        raise SessionExportError("Result Bundle identity file does not match Run Record")

    entries = _list(inventory.get("artifacts"), "Result Bundle inventory.artifacts")
    present = [
        _object(entry, "Result Bundle artifact")
        for entry in entries
        if isinstance(entry, dict) and entry.get("status") == "present"
    ]
    if terminal_details.get("bundle_artifact_count") != len(present):
        raise SessionExportError("Result Bundle artifact count does not match terminal evidence")
    total_bytes = sum(
        _required_int(entry, "bytes", "Result Bundle artifact") for entry in present
    )
    if terminal_details.get("bundle_total_bytes") != total_bytes:
        raise SessionExportError("Result Bundle byte total does not match terminal evidence")

    proxy_entry = next(
        (entry for entry in present if entry.get("path") == "proxy/proxy.jsonl"),
        None,
    )
    if proxy_entry is None:
        raise SessionExportError("Result Bundle has no credential-proxy evidence")
    proxy_path = bundle / "proxy" / "proxy.jsonl"
    try:
        proxy_data = proxy_path.read_bytes()
    except OSError as error:
        raise SessionExportError(f"cannot read credential-proxy evidence: {error}") from error
    if proxy_entry.get("bytes") != len(proxy_data):
        raise SessionExportError("credential-proxy evidence byte count does not match inventory")
    proxy_digest = _required_str(proxy_entry, "sha256", "credential-proxy artifact")
    _verify_digest(proxy_data, proxy_digest, "credential-proxy evidence")
    return _read_json_lines(proxy_path, "credential-proxy evidence")


def _cell_handoff(
    run_dir: Path,
    record: dict[str, object],
    *,
    run_id: str,
    manifest_identity: str,
    model: str,
    pricing_identity: str,
) -> dict[str, object]:
    cell_id = _required_str(record, "cell_id", "Run Record cell")
    label = f"cell {cell_id}"
    cell_dir = run_dir / "cells" / cell_id
    start = _read_verified_object(
        cell_dir / "start.json",
        _required_str(record, "start_sha256", label),
        f"{label} start record",
    )
    terminal = _read_verified_object(
        cell_dir / "terminal.json",
        _required_str(record, "terminal_sha256", label),
        f"{label} terminal record",
    )
    for sidecar_name, sidecar in (("start", start), ("terminal", terminal)):
        if (
            sidecar.get("cell_id") != cell_id
            or sidecar.get("run_id") != run_id
            or sidecar.get("manifest_identity") != manifest_identity
        ):
            raise SessionExportError(f"{label} {sidecar_name} identity mismatch")
    if start.get("started_at_utc") != record.get("started_at_utc"):
        raise SessionExportError(f"{label} start time mismatch")
    for key in (
        "disposition",
        "duration_ns",
        "ended_at_utc",
        "evidence_valid",
        "reason_code",
        "result_bundle_identity",
        "terminal_phase",
    ):
        if terminal.get(key) != record.get(key):
            raise SessionExportError(f"{label} terminal {key} mismatch")

    details = _object(terminal.get("details"), f"{label} terminal.details")
    result_bundle_identity = _required_str(record, "result_bundle_identity", label)
    events = _verified_proxy_events(cell_dir, result_bundle_identity, details)
    responses = [event for event in events if event.get("event") == "provider-response"]
    requests = [
        _request_handoff(event, f"{label} response {index}")
        for index, event in enumerate(responses, start=1)
    ]
    if [request["index"] for request in requests] != list(range(1, len(requests) + 1)):
        raise SessionExportError(f"{label} provider request indexes are not contiguous")

    request_count = len(requests)
    provider_tokens = sum(int(request["provider_tokens"]) for request in requests)
    if record.get("provider_requests") != request_count or details.get("provider_requests") != request_count:
        raise SessionExportError(f"{label} provider request total mismatch")
    if record.get("provider_tokens") != provider_tokens or details.get("provider_tokens") != provider_tokens:
        raise SessionExportError(f"{label} provider token total mismatch")

    input_tokens = sum(int(request["input_tokens"]) for request in requests)
    output_tokens = sum(int(request["output_tokens"]) for request in requests)
    input_cost = sum(
        (_decimal(request["input_cost_usd"], f"{label} input cost") for request in requests),
        Decimal(0),
    )
    output_cost = sum(
        (_decimal(request["output_cost_usd"], f"{label} output cost") for request in requests),
        Decimal(0),
    )
    derived_cost = input_cost + output_cost
    recorded_cost = _decimal(record.get("cost_usd"), f"{label}.cost_usd")
    if derived_cost != recorded_cost or _decimal(details.get("cost_usd"), f"{label} terminal cost") != recorded_cost:
        raise SessionExportError(f"{label} derived cost does not match Run Record")

    pricing_identities = {request_event.get("pricing_record_identity") for request_event in responses}
    if pricing_identities and pricing_identities != {pricing_identity}:
        raise SessionExportError(f"{label} pricing identity mismatch")
    reported_values = [request["provider_reported_cost_usd"] for request in requests]
    reported_complete = all(value is not None for value in reported_values)
    reported_cost = (
        _decimal_text(
            sum(
                (_decimal(value, f"{label} reported cost") for value in reported_values),
                Decimal(0),
            )
        )
        if reported_complete
        else None
    )
    rejected = sum(1 for event in events if event.get("event") == "request-rejected")
    scores = _object(details.get("score_vector"), f"{label} score_vector")
    limits = _object(details.get("limits"), f"{label} limits")
    started_at = _required_str(record, "started_at_utc", label)
    ended_at = _required_str(record, "ended_at_utc", label)
    duration_ns = _required_int(record, "duration_ns", label)
    _timestamp(started_at, f"{label}.started_at_utc")
    _timestamp(ended_at, f"{label}.ended_at_utc")

    return {
        "cell_id": cell_id,
        "events": {
            "budget": _list(details.get("budget_events"), f"{label} budget events"),
            "cleanup_after": _list(details.get("cleanup_after"), f"{label} cleanup_after"),
            "cleanup_before": _list(details.get("cleanup_before"), f"{label} cleanup_before"),
            "infrastructure": _list(details.get("infrastructure_events"), f"{label} infrastructure events"),
            "integrity": _list(details.get("integrity_events"), f"{label} integrity events"),
            "proxy_non_response": [
                event for event in events if event.get("event") != "provider-response"
            ],
        },
        "evidence": {
            "bundle_artifact_count": _required_int(details, "bundle_artifact_count", label),
            "bundle_total_bytes": _required_int(details, "bundle_total_bytes", label),
            "result_bundle_identity": result_bundle_identity,
            "start_sha256": _required_str(record, "start_sha256", label),
            "terminal_sha256": _required_str(record, "terminal_sha256", label),
        },
        "execution": {
            "handoff": details.get("handoff"),
            "handoff_rejection": details.get("handoff_rejection"),
            "harbor_exception": details.get("harbor_exception"),
            "harbor_exit_code": details.get("harbor_exit_code"),
            "harbor_stderr": details.get("harbor_stderr"),
            "harbor_stdout": details.get("harbor_stdout"),
            "harbor_trial_name": details.get("harbor_trial_name"),
        },
        "harness": _required_str(record, "condition", label),
        "limits": limits,
        "model": model,
        "outcome": {
            "disposition": _required_str(record, "disposition", label),
            "evidence_valid": _required_bool(record, "evidence_valid", label),
            "limitations": _list(details.get("limitations"), f"{label} limitations"),
            "quarantined": _required_bool(details, "quarantined", label),
            "reason_code": record.get("reason_code"),
            "terminal_phase": _required_str(record, "terminal_phase", label),
        },
        "requests": requests,
        "scenario": _required_str(record, "scenario", label),
        "scores": scores,
        "timing": {
            "duration_ns": duration_ns,
            "duration_seconds": _seconds(duration_ns),
            "ended_at_utc": ended_at,
            "started_at_utc": started_at,
        },
        "usage": {
            "cost_overshoot_explicit": _required_bool(details, "cost_overshoot_explicit", label),
            "cost_overshoot_usd": _required_str(details, "cost_overshoot_usd", label),
            "derived_cost_usd": _decimal_text(derived_cost),
            "input_cost_usd": _decimal_text(input_cost),
            "input_tokens": input_tokens,
            "output_cost_usd": _decimal_text(output_cost),
            "output_tokens": output_tokens,
            "pricing_record_identity": pricing_identity,
            "provider_reported_cost_complete": reported_complete,
            "provider_reported_cost_usd": reported_cost,
            "provider_tokens": provider_tokens,
            "recorded_cost_usd": _decimal_text(recorded_cost),
            "rejected_proxy_requests": rejected,
            "requests": request_count,
            "token_overshoot": _required_int(details, "token_overshoot", label),
            "token_overshoot_explicit": _required_bool(details, "token_overshoot_explicit", label),
        },
    }


def _grouped_totals(cells: list[dict[str, object]], field: str) -> dict[str, object]:
    groups: dict[str, list[dict[str, object]]] = {}
    for cell in cells:
        groups.setdefault(str(cell[field]), []).append(cell)
    result: dict[str, object] = {}
    for name, grouped_cells in sorted(groups.items()):
        usages = [_object(cell["usage"], f"{field} usage") for cell in grouped_cells]
        scores = [_object(cell["scores"], f"{field} scores") for cell in grouped_cells]
        result[name] = {
            "cells": len(grouped_cells),
            "derived_cost_usd": _decimal_text(
                sum(
                    (_decimal(usage["derived_cost_usd"], "derived cost") for usage in usages),
                    Decimal(0),
                )
            ),
            "input_tokens": sum(int(usage["input_tokens"]) for usage in usages),
            "output_tokens": sum(int(usage["output_tokens"]) for usage in usages),
            "provider_tokens": sum(int(usage["provider_tokens"]) for usage in usages),
            "rejected_proxy_requests": sum(
                int(usage["rejected_proxy_requests"]) for usage in usages
            ),
            "requests": sum(int(usage["requests"]) for usage in usages),
            "task_successes": sum(score.get("task_success") is True for score in scores),
        }
    return result


def _run_summary(record: dict[str, object], cells: list[dict[str, object]]) -> dict[str, object]:
    usages = [_object(cell["usage"], "cell usage") for cell in cells]
    starts = [str(_object(cell["timing"], "cell timing")["started_at_utc"]) for cell in cells]
    ends = [str(_object(cell["timing"], "cell timing")["ended_at_utc"]) for cell in cells]
    started_at = min(starts, key=lambda value: _timestamp(value, "started_at_utc"))
    ended_at = max(ends, key=lambda value: _timestamp(value, "ended_at_utc"))
    reported_complete = all(usage["provider_reported_cost_complete"] is True for usage in usages)
    reported_values = [usage["provider_reported_cost_usd"] for usage in usages]
    dispositions: dict[str, int] = {}
    for cell in cells:
        disposition = str(_object(cell["outcome"], "cell outcome")["disposition"])
        dispositions[disposition] = dispositions.get(disposition, 0) + 1
    return {
        "by_harness": _grouped_totals(cells, "harness"),
        "by_scenario": _grouped_totals(cells, "scenario"),
        "cell_count": len(cells),
        "dispositions": dict(sorted(dispositions.items())),
        "ended_at_utc": ended_at,
        "provider_reported_cost_complete": reported_complete,
        "started_at_utc": started_at,
        "state": record["state"],
        "sum_cell_duration_seconds": _seconds(
            sum(int(_object(cell["timing"], "cell timing")["duration_ns"]) for cell in cells)
        ),
        "task_successes": sum(
            _object(cell["scores"], "cell scores").get("task_success") is True
            for cell in cells
        ),
        "total_derived_cost_usd": _decimal_text(
            sum(
                (_decimal(usage["derived_cost_usd"], "derived cost") for usage in usages),
                Decimal(0),
            )
        ),
        "total_input_tokens": sum(int(usage["input_tokens"]) for usage in usages),
        "total_output_tokens": sum(int(usage["output_tokens"]) for usage in usages),
        "total_provider_reported_cost_usd": (
            _decimal_text(
                sum(
                    (_decimal(value, "provider-reported cost") for value in reported_values),
                    Decimal(0),
                )
            )
            if reported_complete
            else None
        ),
        "total_provider_tokens": sum(int(usage["provider_tokens"]) for usage in usages),
        "total_rejected_proxy_requests": sum(
            int(usage["rejected_proxy_requests"]) for usage in usages
        ),
        "total_requests": sum(int(usage["requests"]) for usage in usages),
        "unscheduled_cells": record["unscheduled_cells"],
        "validity": record["validity"],
        "wall_clock_seconds": (
            _timestamp(ended_at, "ended_at_utc")
            - _timestamp(started_at, "started_at_utc")
        ).total_seconds(),
    }


def _run_inputs(
    path: Path, record: dict[str, object]
) -> tuple[dict[str, object], dict[str, object]]:
    run_dir = path.parent
    header = _read_verified_object(
        run_dir / "header.json",
        _required_str(record, "header_sha256", "Run Record"),
        "Run header",
    )
    manifest_data, manifest = _read_canonical_object(
        run_dir / "input" / "manifest.json", "bound manifest"
    )
    _verify_digest(
        manifest_data,
        _required_str(record, "manifest_identity", "Run Record"),
        "bound manifest",
    )
    resolved_data, resolved = _read_canonical_object(
        run_dir / "input" / "resolved-manifest.json", "resolved manifest"
    )
    _verify_digest(
        resolved_data,
        _required_str(record, "resolved_manifest_identity", "Run Record"),
        "resolved manifest",
    )
    try:
        source_data = (run_dir / "input" / "source.yaml").read_bytes()
    except OSError as error:
        raise SessionExportError(f"cannot read bound source manifest: {error}") from error
    _verify_digest(
        source_data,
        _required_str(record, "source_yaml_sha256", "Run Record"),
        "bound source manifest",
    )
    _, provenance = _read_canonical_object(run_dir / "provenance.json", "provenance")
    if provenance != record.get("provenance"):
        raise SessionExportError("provenance does not match Run Record")
    if resolved.get("manifest") != manifest:
        raise SessionExportError("resolved manifest does not contain the bound manifest")
    for key in (
        "manifest_identity",
        "resolved_manifest_identity",
        "run_id",
        "schema_version",
        "source_yaml_sha256",
    ):
        if header.get(key) != record.get(key):
            raise SessionExportError(f"Run header {key} does not match Run Record")
    cells = _list(record.get("cells"), "Run Record.cells")
    schedule = [
        {
            "cell_id": cell.get("cell_id"),
            "condition": cell.get("condition"),
            "index": index,
            "scenario": cell.get("scenario"),
        }
        for index, cell in enumerate(
            (_object(value, "Run Record cell") for value in cells), start=1
        )
    ]
    if header.get("schedule") != schedule:
        raise SessionExportError("Run header schedule does not match Run Record")
    return manifest, provenance


def build_handoff(
    path: Path,
    *,
    dashboard_path: Path | None = None,
    commit: str | None = None,
) -> dict[str, object]:
    """Build one deterministic session handoff from a sealed Run Record and its evidence."""

    if commit is not None and _GIT_COMMIT.fullmatch(commit) is None:
        raise SessionExportError("commit must be a full 40- or 64-character hexadecimal object ID")

    sealed = load_sealed_run_record(path)
    record = _object(sealed["value"], "Run Record")
    manifest, provenance = _run_inputs(path, record)
    provider = _object(manifest.get("provider"), "manifest.provider")
    model = _required_str(provider, "model", "manifest.provider")
    pricing = _object(provider.get("pricing"), "manifest.provider.pricing")
    pricing_identity = _required_str(pricing, "identity", "manifest.provider.pricing")
    run_id = _required_str(record, "run_id", "Run Record")
    manifest_identity = _required_str(record, "manifest_identity", "Run Record")
    cells = [
        _cell_handoff(
            path.parent,
            _object(cell, "Run Record cell"),
            run_id=run_id,
            manifest_identity=manifest_identity,
            model=model,
            pricing_identity=pricing_identity,
        )
        for cell in _list(record.get("cells"), "Run Record.cells")
    ]
    return {
        "cells": cells,
        "manifest": manifest,
        "provenance": provenance,
        "purpose": _PURPOSE,
        "run": _run_summary(record, cells),
        "schema": HANDOFF_SCHEMA,
        "source": {
            "commit": commit,
            "dashboard_path": str(dashboard_path) if dashboard_path is not None else None,
            "header_sha256": record["header_sha256"],
            "manifest_identity": manifest_identity,
            "resolved_manifest_identity": record["resolved_manifest_identity"],
            "run_id": run_id,
            "run_record_identity": sealed["digest"],
            "run_record_path": sealed["path"],
            "run_record_schema_version": record["schema_version"],
            "source_yaml_sha256": record["source_yaml_sha256"],
        },
    }


def render_handoff(
    path: Path,
    *,
    dashboard_path: Path | None = None,
    commit: str | None = None,
) -> bytes:
    """Render a minified, deterministic UTF-8 session handoff."""

    handoff = build_handoff(path, dashboard_path=dashboard_path, commit=commit)
    return (
        json.dumps(
            handoff,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        + b"\n"
    )


def export_handoff(
    path: Path,
    output: Path,
    *,
    dashboard_path: Path | None = None,
    commit: str | None = None,
) -> None:
    """Write one session handoff, creating only its output directory."""

    data = render_handoff(path, dashboard_path=dashboard_path, commit=commit)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(data)


def _default_home(record: Path) -> Path:
    if record.name == "run-record.json" and record.parent.parent.name == "runs":
        return record.parent.parent.parent
    return record.parent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="export-functional-v1-session",
        description=(
            "Export one complete sealed Functional V1 run as a self-contained "
            "model-benchmark-session-handoff/v1 JSON document."
        ),
    )
    parser.add_argument("record", type=Path)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--dashboard", type=Path, default=None)
    parser.add_argument("--commit", default=None)
    arguments = parser.parse_args(argv)
    home = _default_home(arguments.record)
    output = arguments.output or home / "reports" / f"handoff-{arguments.record.parent.name}.json"
    dashboard = arguments.dashboard
    if dashboard is None:
        candidate = home / "reports" / "dashboard.html"
        dashboard = candidate if candidate.is_file() else None
    try:
        export_handoff(
            arguments.record,
            output,
            dashboard_path=dashboard,
            commit=arguments.commit,
        )
    except (SessionExportError, ReadoutError, OSError, ValueError) as error:
        print(f"session export: {error}", file=sys.stderr)
        return 2
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
