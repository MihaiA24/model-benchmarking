from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from model_benchmark.declarations.canonical import canonical_json_bytes
from scripts.session_export import (
    HANDOFF_SCHEMA,
    SessionExportError,
    build_handoff,
    main,
    render_handoff,
)

_CONDITIONS = ("omp", "opencode", "hermes", "raw-api")
_SCENARIOS = (
    "python-sales-by-genre",
    "spring-petvalidator-whitespace",
    "angular-reading-time",
    "react-author-filter",
)


def _write_canonical(path: Path, value: object) -> bytes:
    data = canonical_json_bytes(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return data


def _sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _write_run(home: Path) -> Path:
    run_id = "019f0000-0000-7000-8000-000000000001"
    run_dir = home / "runs" / run_id
    pricing_identity = "pricing-record:sha256:" + "9" * 64
    manifest = {
        "conditions": {condition: {"path": f"{condition}.json"} for condition in _CONDITIONS},
        "execution": {"concurrency": 4},
        "limits": {"provider_tokens_per_trial": 1000},
        "provider": {
            "model": "fixture-model",
            "pricing": {
                "currency": "USD",
                "identity": pricing_identity,
                "input_usd_per_million_tokens": "1",
                "output_usd_per_million_tokens": "1",
                "schema_version": 1,
                "unit": "usd-per-million-tokens",
            },
        },
        "scenarios": {scenario: {"path": f"{scenario}.json"} for scenario in _SCENARIOS},
        "schema_version": 1,
    }
    manifest_data = _write_canonical(run_dir / "input" / "manifest.json", manifest)
    manifest_identity = "functional-v1-manifest:sha256:" + hashlib.sha256(manifest_data).hexdigest()
    resolved = {
        "condition_locks": {},
        "manifest": manifest,
        "manifest_identity": manifest_identity,
        "scenario_locks": {},
        "schema_version": 1,
    }
    resolved_data = _write_canonical(
        run_dir / "input" / "resolved-manifest.json", resolved
    )
    resolved_identity = "resolved-v1-manifest:sha256:" + hashlib.sha256(resolved_data).hexdigest()
    source_data = b"schema_version: 1\n"
    (run_dir / "input" / "source.yaml").write_bytes(source_data)
    source_sha256 = _sha256(source_data)
    provenance = {
        "preflight_report_sha256": "sha256:" + "2" * 64,
        "provisioning_manifest_identity": "provisioning-v1-manifest:sha256:" + "3" * 64,
        "schema_version": 1,
    }
    _write_canonical(run_dir / "provenance.json", provenance)

    schedule = []
    cells = []
    for index, (scenario, condition) in enumerate(
        ((scenario, condition) for scenario in _SCENARIOS for condition in _CONDITIONS),
        start=1,
    ):
        cell_id = f"{index:02d}-{scenario}-{condition}"
        cell_dir = run_dir / "cells" / cell_id
        started_at = f"2026-01-01T00:00:{index:02d}Z"
        ended_at = f"2026-01-01T00:00:{index + 1:02d}Z"
        start = {
            "cell_id": cell_id,
            "details": {"condition": condition, "scenario": scenario},
            "manifest_identity": manifest_identity,
            "run_id": run_id,
            "schema_version": 1,
            "started_at_utc": started_at,
        }
        start_data = _write_canonical(cell_dir / "start.json", start)
        task_success = index % 3 != 0
        response = {
            "budget_events": [],
            "cache_creation_input_tokens": 2,
            "cache_read_input_tokens": 3,
            "cost_components_usd": {
                "cache_read": "0.0002",
                "input": "0.0010",
                "output": "0.0003",
            },
            "cost_overshoot_usd": "0",
            "duration_ns": 100,
            "event": "provider-response",
            "input_tokens": 10,
            "output_tokens": 5,
            "pricing_record_identity": pricing_identity,
            "provider_cost_usd": "0.0015",
            "provider_model": "fixture-model",
            "provider_reported_cost_usd": None if index == 16 else "0.0014",
            "provider_tokens": 20,
            "reason_code": None,
            "request_index": 1,
            "schema_version": 1,
            "status": 200,
            "token_overshoot": 0,
        }
        proxy_events = []
        if index == 1:
            proxy_events.append(
                {
                    "event": "request-rejected",
                    "reason_code": "request-limit-reached",
                    "request_index": 0,
                    "schema_version": 1,
                }
            )
        proxy_events.append(response)
        proxy_data = b"".join(canonical_json_bytes(event) + b"\n" for event in proxy_events)
        proxy_path = cell_dir / "bundle" / "proxy" / "proxy.jsonl"
        proxy_path.parent.mkdir(parents=True, exist_ok=True)
        proxy_path.write_bytes(proxy_data)
        inventory = {
            "artifacts": [
                {
                    "bytes": len(proxy_data),
                    "media_type": "application/x-ndjson",
                    "path": "proxy/proxy.jsonl",
                    "reason": None,
                    "role": "credential-proxy-events",
                    "sensitivity": "diagnostic",
                    "sha256": _sha256(proxy_data),
                    "source": "credential-proxy",
                    "status": "present",
                }
            ],
            "cell_id": cell_id,
            "run_id": run_id,
            "schema_version": 1,
        }
        inventory_data = _write_canonical(
            cell_dir / "bundle" / "inventory.json", inventory
        )
        result_bundle_identity = (
            "result-bundle:sha256:" + hashlib.sha256(inventory_data).hexdigest()
        )
        (cell_dir / "bundle.identity").write_text(
            result_bundle_identity + "\n", encoding="ascii"
        )
        details = {
            "budget_events": [],
            "bundle_artifact_count": 1,
            "bundle_total_bytes": len(proxy_data),
            "cleanup_after": [],
            "cleanup_before": [],
            "cost_overshoot_explicit": True,
            "cost_overshoot_usd": "0",
            "cost_usd": "0.0015",
            "handoff": "patch",
            "handoff_rejection": None,
            "harbor_exception": None,
            "harbor_exit_code": 0,
            "harbor_stderr": "",
            "harbor_stdout": "complete",
            "harbor_trial_name": cell_id,
            "infrastructure_events": [],
            "integrity_events": [],
            "limitations": [],
            "limits": {
                "cpu_cores": 2,
                "memory_mib": 4096,
                "pids": 256,
                "requests": 64,
                "wall_time_seconds": 1800,
                "writable_disk_mib": 8192,
            },
            "provider_requests": 1,
            "provider_tokens": 20,
            "quarantined": False,
            "score_vector": {
                "acceptance_score": 1,
                "regression_score": 1,
                "task_success": task_success,
            },
            "token_overshoot": 0,
            "token_overshoot_explicit": True,
        }
        terminal = {
            "cell_id": cell_id,
            "details": details,
            "disposition": "valid_completed",
            "duration_ns": 1_000_000_000,
            "ended_at_utc": ended_at,
            "evidence_valid": True,
            "manifest_identity": manifest_identity,
            "reason_code": "verifier-completed",
            "result_bundle_identity": result_bundle_identity,
            "run_id": run_id,
            "schema_version": 1,
            "terminal_phase": "verification",
        }
        terminal_data = _write_canonical(cell_dir / "terminal.json", terminal)
        cells.append(
            {
                "cell_id": cell_id,
                "condition": condition,
                "cost_usd": "0.0015",
                "disposition": "valid_completed",
                "duration_ns": 1_000_000_000,
                "ended_at_utc": ended_at,
                "evidence_valid": True,
                "limitations": [],
                "provider_requests": 1,
                "provider_tokens": 20,
                "reason_code": "verifier-completed",
                "result_bundle_identity": result_bundle_identity,
                "scenario": scenario,
                "score_vector": details["score_vector"],
                "scores": details["score_vector"],
                "start_sha256": _sha256(start_data),
                "started_at_utc": started_at,
                "terminal_phase": "verification",
                "terminal_sha256": _sha256(terminal_data),
            }
        )
        schedule.append(
            {
                "cell_id": cell_id,
                "condition": condition,
                "index": index,
                "scenario": scenario,
            }
        )

    header = {
        "manifest_identity": manifest_identity,
        "resolved_manifest_identity": resolved_identity,
        "run_id": run_id,
        "schedule": schedule,
        "schema_version": 1,
        "source_yaml_sha256": source_sha256,
    }
    header_data = _write_canonical(run_dir / "header.json", header)
    record = {
        "cells": cells,
        "header_sha256": _sha256(header_data),
        "manifest_identity": manifest_identity,
        "provenance": provenance,
        "resolved_manifest_identity": resolved_identity,
        "run_id": run_id,
        "schema_version": 1,
        "source_yaml_sha256": source_sha256,
        "state": "complete",
        "unscheduled_cells": [],
        "validity": "valid",
    }
    path = run_dir / "run-record.json"
    record_data = _write_canonical(path, record)
    (run_dir / "run-record.identity").write_text(
        "functional-v1-run-record:sha256:" + hashlib.sha256(record_data).hexdigest() + "\n",
        encoding="ascii",
    )
    return path


def test_builds_documented_session_handoff_deterministically(tmp_path: Path) -> None:
    record = _write_run(tmp_path / "home")
    dashboard = tmp_path / "home" / "reports" / "dashboard.html"
    dashboard.parent.mkdir(parents=True)
    dashboard.write_text("<!doctype html>", encoding="utf-8")

    first = build_handoff(record, dashboard_path=dashboard, commit="a" * 40)
    second = build_handoff(record, dashboard_path=dashboard, commit="a" * 40)

    assert first == second
    assert set(first) == {"cells", "manifest", "provenance", "purpose", "run", "schema", "source"}
    assert first["schema"] == HANDOFF_SCHEMA
    assert first["source"]["commit"] == "a" * 40
    assert first["source"]["dashboard_path"] == str(dashboard)
    assert first["manifest"]["provider"]["model"] == "fixture-model"
    assert len(first["cells"]) == 16
    run = first["run"]
    assert run["cell_count"] == 16
    assert run["total_requests"] == 16
    assert run["total_rejected_proxy_requests"] == 1
    assert run["total_input_tokens"] == 240
    assert run["total_output_tokens"] == 80
    assert run["total_provider_tokens"] == 320
    assert run["total_derived_cost_usd"] == "0.0240"
    assert run["provider_reported_cost_complete"] is False
    assert run["total_provider_reported_cost_usd"] is None
    assert run["by_harness"]["omp"]["cells"] == 4
    assert run["by_scenario"]["python-sales-by-genre"]["cells"] == 4
    first_cell = first["cells"][0]
    assert first_cell["harness"] == "omp"
    assert first_cell["usage"]["input_tokens"] == 15
    assert first_cell["usage"]["output_tokens"] == 5
    assert first_cell["usage"]["input_cost_usd"] == "0.0012"
    assert first_cell["usage"]["output_cost_usd"] == "0.0003"
    assert first_cell["usage"]["derived_cost_usd"] == "0.0015"
    assert first_cell["usage"]["rejected_proxy_requests"] == 1
    assert len(first_cell["events"]["proxy_non_response"]) == 1
    rendered = render_handoff(record, dashboard_path=dashboard, commit="a" * 40)
    assert rendered == render_handoff(record, dashboard_path=dashboard, commit="a" * 40)
    assert rendered.count(b"\n") == 1 and rendered.endswith(b"\n")
    assert json.loads(rendered) == first


def test_command_defaults_to_handoff_beside_dashboard(tmp_path: Path) -> None:
    home = tmp_path / "home"
    record = _write_run(home)
    dashboard = home / "reports" / "dashboard.html"
    dashboard.parent.mkdir(parents=True)
    dashboard.write_text("<!doctype html>", encoding="utf-8")

    assert main([str(record)]) == 0

    output = home / "reports" / f"handoff-{record.parent.name}.json"
    payload = json.loads(output.read_bytes())
    assert payload["schema"] == HANDOFF_SCHEMA
    assert payload["source"]["dashboard_path"] == str(dashboard)
    assert payload["source"]["commit"] is None


def test_rejects_abbreviated_producer_commit(tmp_path: Path) -> None:
    record = _write_run(tmp_path / "home")

    with pytest.raises(SessionExportError, match="full 40- or 64-character"):
        build_handoff(record, commit="abc123")


def test_rejects_tampered_proxy_evidence(tmp_path: Path) -> None:
    record = _write_run(tmp_path / "home")
    proxy = record.parent / "cells" / "01-python-sales-by-genre-omp" / "bundle" / "proxy" / "proxy.jsonl"
    proxy.write_bytes(proxy.read_bytes() + b"{}\n")

    with pytest.raises(SessionExportError, match="byte count does not match inventory"):
        build_handoff(record)
