from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.comparison_export import HANDOFF_SCHEMA, main, render_handoff

_CONDITIONS = ("omp", "opencode", "hermes", "raw-api")
_SCENARIOS = (
    "python-sales-by-genre",
    "spring-petvalidator-whitespace",
    "angular-reading-time",
    "react-author-filter",
)


def _write_record(home: Path) -> Path:
    cells = []
    for index, (scenario, condition) in enumerate(
        (
            (scenario, condition)
            for scenario in _SCENARIOS
            for condition in _CONDITIONS
        ),
        start=1,
    ):
        cells.append(
            {
                "cell_id": f"{index:02d}-{scenario}-{condition}",
                "condition": condition,
                "cost_usd": "0.01000000",
                "disposition": "valid_completed",
                "duration_ns": 1_000_000_000,
                "evidence_valid": True,
                "provider_requests": 1,
                "provider_tokens": 100 if condition == "omp" else 50,
                "reason_code": "verifier-completed",
                "result_bundle_identity": "result-bundle:sha256:" + "d" * 64,
                "scenario": scenario,
                "scores": {
                    "acceptance_score": int(condition == "omp"),
                    "regression_score": 1,
                    "task_success": condition == "omp",
                },
            }
        )
    record = {
        "cells": cells,
        "manifest_identity": "functional-v1-manifest:sha256:" + "a" * 64,
        "resolved_manifest_identity": "resolved-v1-manifest:sha256:" + "b" * 64,
        "run_id": "run-a",
        "schema_version": 1,
        "state": "complete",
        "unscheduled_cells": [],
        "validity": "valid",
    }
    path = home / "runs" / "run-a" / "run-record.json"
    path.parent.mkdir(parents=True)
    data = (json.dumps(record, sort_keys=True) + "\n").encode()
    path.write_bytes(data)
    identity = "functional-v1-run-record:sha256:" + hashlib.sha256(data).hexdigest()
    path.with_suffix(".identity").write_text(identity + "\n", encoding="ascii")
    return path


def test_export_discovers_home_and_writes_canonical_handoff(tmp_path: Path) -> None:
    home = tmp_path / "home"
    record = _write_record(home)

    first = render_handoff([record])
    second = render_handoff([record])
    payload = json.loads(first)

    assert first == second
    assert payload["schema"] == HANDOFF_SCHEMA
    assert payload["runs"][0]["run_record"]["run_id"] == "run-a"
    assert payload["comparison"]["overall"]["selection"]["condition"] == "omp"
    baseline = next(
        metric
        for metric in payload["comparison"]["overall"]["harnesses"]
        if metric["condition"] == "raw-api"
    )
    assert baseline["role"] == "baseline"

    assert main(["--home", str(home)]) == 0
    output = home / "reports" / "comparison.json"
    assert output.read_bytes() == first
