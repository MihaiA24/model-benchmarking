from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.dashboard import (  # noqa: E402
    DashboardError,
    build_dashboard,
    main,
)


_CONDITIONS = ("omp", "opencode", "hermes", "raw-api")
_SCENARIOS = (
    "python-sales-by-genre",
    "spring-petvalidator-whitespace",
    "angular-reading-time",
    "react-author-filter",
)


def _cell(
    scenario: str,
    condition: str,
    *,
    task_success: object = False,
) -> dict[str, object]:
    index = _SCENARIOS.index(scenario) * len(_CONDITIONS) + _CONDITIONS.index(condition) + 1
    return {
        "cell_id": f"{index:02d}-{scenario}-{condition}",
        "condition": condition,
        "cost_usd": "0.01",
        "disposition": "valid_completed",
        "duration_ns": 5_000_000_000,
        "evidence_valid": True,
        "provider_requests": 3,
        "provider_tokens": 1000,
        "reason_code": "verifier-completed",
        "result_bundle_identity": "result-bundle:sha256:" + "c" * 64,
        "scenario": scenario,
        "scores": {
            "acceptance_score": 1,
            "regression_score": 1,
            "task_success": task_success,
        },
    }


def _record(
    run_id: str,
    *,
    successes: dict[tuple[str, str], object] | None = None,
    manifest: str = "functional-v1-manifest:sha256:" + "a" * 64,
) -> dict[str, object]:
    lookup = successes or {}
    return {
        "cells": [
            _cell(
                scenario,
                condition,
                task_success=lookup.get((scenario, condition), False),
            )
            for scenario in _SCENARIOS
            for condition in _CONDITIONS
        ],
        "manifest_identity": manifest,
        "resolved_manifest_identity": "resolved-v1-manifest:sha256:" + "b" * 64,
        "run_id": run_id,
        "schema_version": 1,
        "state": "complete",
        "unscheduled_cells": [],
        "validity": "valid",
    }


def _write(tmp_path: Path, name: str, record: dict[str, object]) -> Path:
    path = tmp_path / name
    data = (json.dumps(record, sort_keys=True) + "\n").encode()
    path.write_bytes(data)
    identity = "functional-v1-run-record:sha256:" + hashlib.sha256(data).hexdigest()
    path.with_suffix(".identity").write_text(identity + "\n", encoding="ascii")
    return path


def _two_runs(tmp_path: Path, manifest: str | None = None) -> list[Path]:
    keywords = {} if manifest is None else {"manifest": manifest}
    return [
        _write(
            tmp_path,
            f"run-{index}-{(manifest or 'a')[-8:]}.json",
            _record(
                f"0198-{(manifest or 'a')[-8:]}-{index}",
                successes={(_SCENARIOS[0], "omp"): True},
                **keywords,
            ),
        )
        for index in range(2)
    ]


def test_page_carries_banner_runs_matrix_and_harness_comparison(tmp_path: Path) -> None:
    page = build_dashboard(_two_runs(tmp_path), "Results")

    assert "no claims" in page
    assert "0198-a-0" in page and "0198-a-1" in page
    for condition in _CONDITIONS:
        assert f"<th>{condition}</th>" in page
    # omp succeeded on python in both runs: matrix entry 2/2 exists.
    assert ">2/2<" in page
    assert "Harness quality and token comparison" in page
    assert "<summary>All cells</summary>" in page


def test_versions_render_as_one_section_per_manifest(tmp_path: Path) -> None:
    first = _two_runs(tmp_path, "functional-v1-manifest:sha256:" + "a" * 64)
    second = _two_runs(tmp_path, "functional-v1-manifest:sha256:" + "c" * 64)

    page = build_dashboard(first + second, "Results")

    assert "Version 1:" in page and "Version 2:" in page
    assert page.count('id="comparison"') == 1
    assert page.count("data-dashboard-view>") == 4
    assert '<select id="view-selector">' in page
    assert '<option value="comparison">Harness comparison</option>' in page
    assert '<option value="fusion">Task overlap</option>' in page
    assert '<option value="v1">' in page and '<option value="v2">' in page
    assert ("a" * 64) in page and ("c" * 64) in page

    embedded = page.partition(
        '<script type="application/json" id="fusion-data">'
    )[2].partition("</script>")[0]
    fusion = json.loads(embedded)
    assert fusion["schema"] == "dashboard-task-fusion/v1"
    assert [item["task"] for item in fusion["tasks"]] == sorted(_SCENARIOS)
    python_task = next(
        item for item in fusion["tasks"] if item["task"] == _SCENARIOS[0]
    )
    assert python_task["leader_ids"] == ["v1", "v2"]
    assert python_task["leader_quality"] == "2/6 (33.3%)"
    assert fusion["conditions"][-1] == {"baseline": True, "name": "raw-api"}


def test_charts_render_as_inline_svg_per_version(tmp_path: Path) -> None:
    page = build_dashboard(_two_runs(tmp_path), "Results")

    # One tradeoff plot plus the per-version rate/token charts; no external script.
    assert page.count("<svg ") == 8
    assert 'aria-label="Task success versus mean provider tokens"' in page
    assert "Provider tokens by run" in page
    assert "Provider tokens by test" in page
    assert "Provider tokens by test × harness" in page
    assert "Provider tokens by harness" in page
    assert "Task-success rate by test" in page
    assert "Task-success rate by test × harness" in page
    assert "Task-success rate by condition" in page
    assert '<script src=' not in page

def test_harness_comparison_appears_with_one_or_many_models(
    tmp_path: Path,
) -> None:
    first = _two_runs(tmp_path, "functional-v1-manifest:sha256:" + "a" * 64)

    single = build_dashboard(first, "Results")
    assert "Harness quality and token comparison" in single
    assert "Observed leader" in single
    assert "Quality first" in single
    assert "raw-api" in single and "baseline" in single
    assert "2/8" in single

    second = _two_runs(tmp_path, "functional-v1-manifest:sha256:" + "c" * 64)
    page = build_dashboard(first + second, "Results")

    assert page.count("Harness quality and token comparison") == 1
    assert "By model" in page and "By test" in page
    assert "v1" in page and "v2" in page
    assert "4/16" in page
    assert '<a href="#comparison">Comparison</a>' in page
    assert "Descriptive result, not a benchmark claim." in page


def test_presentation_template_elements_render(tmp_path: Path) -> None:
    page = build_dashboard(_two_runs(tmp_path), "Results")

    # Fixed brand nav with breadcrumb separators and an overview hero.
    assert "<nav>" in page and '<span class="sep">›</span>' in page
    assert 'class="hero"' in page and 'href="#overview"' in page
    assert '<div class="tag">Diagnostic · no claims</div>' in page
    # Hero stat strip totals: 2 runs × 16 cells, 96 requests, 32000 tokens.
    assert ">sealed runs<" in page and ">32000<" in page
    # Sealed runs wear green state chips; dispositions are class-colored.
    assert 'class="chip chip-green">complete/valid' in page
    assert 'class="ok">valid_completed' in page
    # The banner is a warn callout; viewport meta present for mobile.
    assert 'class="callout warn"' in page
    assert 'name="viewport"' in page


def test_token_advisory_is_visible_in_dashboard(tmp_path: Path) -> None:
    record = _record("0198-warning")
    record["cells"][0]["provider_tokens"] = 400_001
    path = _write(tmp_path, "warning.json", record)

    page = build_dashboard([path], "Results")

    assert "Token warnings" in page
    assert "provider-token-advisory-threshold-exceeded" in page
    assert "400001 &gt; 400000" in page


def test_hostile_record_fields_are_escaped(tmp_path: Path) -> None:
    record = _record("0198-a", manifest="functional-v1-manifest:sha256:" + "a" * 64)
    record["cells"][0]["reason_code"] = "<script>alert(1)</script>"  # type: ignore[index]
    path = _write(tmp_path, "hostile.json", record)

    page = build_dashboard([path], "<Results>")

    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "<title>&lt;Results&gt;</title>" in page


def test_output_bytes_are_deterministic(tmp_path: Path) -> None:
    paths = _two_runs(tmp_path)

    assert build_dashboard(paths, "Results") == build_dashboard(paths, "Results")


def test_invalid_records_are_refused_without_output(tmp_path: Path) -> None:
    record = _record("0198-a")
    record["validity"] = "invalid"
    path = _write(tmp_path, "invalid.json", record)
    output = tmp_path / "dashboard.html"

    assert main([str(path), "--output", str(output)]) == 2
    assert not output.exists()


def test_unreadable_input_is_a_dashboard_error(tmp_path: Path) -> None:
    path = tmp_path / "not-json.json"
    path.write_text("not json", encoding="utf-8")

    with pytest.raises(DashboardError):
        build_dashboard([path], "Results")


def test_cli_writes_the_page(tmp_path: Path) -> None:
    paths = _two_runs(tmp_path)
    output = tmp_path / "dashboard.html"

    assert main([*map(str, paths), "--output", str(output)]) == 0
    page = output.read_text(encoding="utf-8")
    assert page.startswith("<!doctype html>")
    assert "authority: none" in page


def _names(tmp_path: Path, mapping: dict[str, str]) -> Path:
    path = tmp_path / "names.json"
    path.write_text(json.dumps(mapping), encoding="utf-8")
    return path


def test_bound_model_names_versions_without_manual_mapping(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    record = _record("0198-a")
    path = _write(run_dir, "run-record.json", record)
    input_dir = run_dir / "input"
    input_dir.mkdir()
    (input_dir / "resolved-manifest.json").write_text(
        json.dumps(
            {
                "manifest_identity": record["manifest_identity"],
                "manifest": {"provider": {"model": "deepseek-v4-flash"}},
            }
        ),
        encoding="utf-8",
    )

    page = build_dashboard([path], "Results")

    assert "Version 1: deepseek-v4-flash" in page
    assert '<a href="#v1">deepseek-v4-flash</a>' in page


def test_named_versions_replace_hashes_in_headings_and_nav(tmp_path: Path) -> None:
    first = _two_runs(tmp_path, "functional-v1-manifest:sha256:" + "a" * 64)
    second = _two_runs(tmp_path, "functional-v1-manifest:sha256:" + "c" * 64)
    names = _names(
        tmp_path,
        {"a" * 8: "Production baseline", "c" * 8: "Candidate v2"},
    )

    page = build_dashboard(first + second, "Results", names)

    assert "Version 1: Production baseline" in page
    assert "Version 2: Candidate v2" in page
    assert '<a href="#v1">Production baseline</a>' in page
    # The by-model comparison carries labels, not digests.
    assert "<th>Production baseline</th>" in page
    assert "<th>Candidate v2</th>" in page
    # The sealed identities stay reachable in the internal drawer.
    assert "Internal identities" in page
    assert ("a" * 64) in page and ("c" * 64) in page


def test_hostile_names_are_escaped(tmp_path: Path) -> None:
    paths = _two_runs(tmp_path)
    names = _names(tmp_path, {"a" * 8: '<img src=x onerror="1">'})

    page = build_dashboard(paths, "Results", names)

    assert '<img src=x' not in page
    assert "&lt;img src=x" in page


@pytest.mark.parametrize(
    "mapping",
    [
        {"f" * 8: "matches nothing"},
        {"aaaa": "too short"},
        {"a" * 8: ""},
    ],
)
def test_bad_names_files_are_refused(
    tmp_path: Path, mapping: dict[str, str]
) -> None:
    from scripts.dashboard import DashboardError as Error

    paths = _two_runs(tmp_path)
    names = _names(tmp_path, mapping)

    with pytest.raises(Error):
        build_dashboard(paths, "Results", names)


def test_ambiguous_names_key_is_refused(tmp_path: Path) -> None:
    first = _two_runs(tmp_path, "functional-v1-manifest:sha256:" + "a" * 64)
    second = _two_runs(
        tmp_path, "functional-v1-manifest:sha256:" + "a" * 8 + "b" * 56
    )
    names = _names(tmp_path, {"a" * 8: "which one?"})

    with pytest.raises(DashboardError):
        build_dashboard(first + second, "Results", names)


def test_runs_render_as_ordinals_with_start_dates(tmp_path: Path) -> None:
    record = _record("0198-a")
    for cell in record["cells"]:  # type: ignore[union-attr]
        cell["started_at_utc"] = "2026-07-19T13:21:02.786559Z"
    path = _write(tmp_path, "dated.json", record)

    page = build_dashboard([path], "Results")

    assert "<strong>Run 1</strong>" in page
    assert "2026-07-19" in page
    # Raw run ids stay out of the runs table; the drawer keeps them.
    assert page.count("0198-a") >= 1
    assert "Internal identities" in page
