"""Self-contained comparison handoff over sealed Functional V1 Run Records."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from model_benchmark.analysis.comparison import ComparisonGroup, build_comparison
from model_benchmark.declarations.canonical import canonical_json_bytes
from model_benchmark.declarations.identities import DigestKind, TypedDigest

try:
    from scripts.readout import ReadoutError, build_readout, load_sealed_run_record
except ImportError:  # pragma: no cover - direct execution from scripts/
    from readout import ReadoutError, build_readout, load_sealed_run_record


HANDOFF_SCHEMA = "model-benchmark-comparison-handoff/v1"


class ComparisonExportError(ValueError):
    """Selected evidence cannot produce a comparison handoff."""


def _bound_resolved_manifest(
    path: Path, record: dict[str, object]
) -> dict[str, object] | None:
    resolved_path = path.parent / "input" / "resolved-manifest.json"
    try:
        value = json.loads(resolved_path.read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise ComparisonExportError(
            f"cannot read bound resolved manifest {resolved_path}: {error}"
        ) from error
    if not isinstance(value, dict):
        raise ComparisonExportError(f"{resolved_path} is not an object")
    if value.get("manifest_identity") != record.get("manifest_identity"):
        raise ComparisonExportError(
            f"{resolved_path} does not match its Run Record manifest"
        )
    expected_identity = str(
        TypedDigest.from_bytes(
            DigestKind.RESOLVED_V1_MANIFEST, canonical_json_bytes(value)
        )
    )
    if expected_identity != record.get("resolved_manifest_identity"):
        raise ComparisonExportError(
            f"{resolved_path} does not match its Run Record resolved identity"
        )
    return value


def _model_label(
    manifest_identity: str, resolved: dict[str, object] | None
) -> str:
    manifest = resolved.get("manifest") if resolved is not None else None
    provider = manifest.get("provider") if isinstance(manifest, dict) else None
    model = provider.get("model") if isinstance(provider, dict) else None
    if isinstance(model, str) and model.strip():
        return model.strip()
    return "manifest-" + manifest_identity.rsplit(":", 1)[-1][:12]


def build_handoff(
    paths: list[Path], dashboard_path: Path | None = None
) -> dict[str, object]:
    """Build one deterministic, self-contained campaign comparison document."""

    if not paths:
        raise ComparisonExportError("at least one run record is required")
    loaded = [load_sealed_run_record(path) for path in sorted(paths)]
    grouped: dict[str, list[dict[str, object]]] = {}
    grouped_paths: dict[str, list[Path]] = {}
    for path, sealed in zip(sorted(paths), loaded, strict=True):
        record = sealed["value"]
        if not isinstance(record, dict):
            raise ComparisonExportError(f"{path} is not a Run Record object")
        manifest_identity = str(record["manifest_identity"])
        grouped.setdefault(manifest_identity, []).append(sealed)
        grouped_paths.setdefault(manifest_identity, []).append(path)

    strata = []
    comparison_groups = []
    for manifest_identity in sorted(grouped):
        group_paths = grouped_paths[manifest_identity]
        build_readout(group_paths)  # same fail-closed comparability checks as reporting
        records = [sealed["value"] for sealed in grouped[manifest_identity]]
        if not all(isinstance(record, dict) for record in records):
            raise ComparisonExportError("Run Record group contains a non-object")
        typed_records = [record for record in records if isinstance(record, dict)]
        resolved_values = [
            value
            for path, record in zip(group_paths, typed_records, strict=True)
            if (value := _bound_resolved_manifest(path, record)) is not None
        ]
        resolved_bytes = {canonical_json_bytes(value) for value in resolved_values}
        if len(resolved_bytes) > 1:
            raise ComparisonExportError(
                f"manifest {manifest_identity} has conflicting bound resolved manifests"
            )
        resolved = resolved_values[0] if resolved_values else None
        label = _model_label(manifest_identity, resolved)
        comparison_groups.append(
            ComparisonGroup(
                manifest_identity=manifest_identity,
                label=label,
                records=tuple(typed_records),
            )
        )
        strata.append(
            {
                "manifest_identity": manifest_identity,
                "resolved_manifest_identity": typed_records[0][
                    "resolved_manifest_identity"
                ],
                "model": label,
                "run_ids": [record["run_id"] for record in typed_records],
                "resolved_manifest": resolved,
            }
        )

    runs = []
    for sealed in loaded:
        value = sealed["value"]
        if not isinstance(value, dict):
            continue
        runs.append(
            {
                "path": sealed["path"],
                "run_record_identity": sealed["digest"],
                "run_record": value,
            }
        )
    return {
        "schema": HANDOFF_SCHEMA,
        "purpose": (
            "Self-contained descriptive quality and token comparison of sealed "
            "Functional V1 harness runs."
        ),
        "source": {
            "dashboard_path": str(dashboard_path) if dashboard_path is not None else None,
            "run_records": [
                {
                    "path": sealed["path"],
                    "identity": sealed["digest"],
                    "run_id": sealed["value"]["run_id"],
                }
                for sealed in loaded
            ],
        },
        "comparison": build_comparison(comparison_groups),
        "strata": strata,
        "runs": runs,
    }


def render_handoff(
    paths: list[Path], dashboard_path: Path | None = None
) -> bytes:
    return canonical_json_bytes(build_handoff(paths, dashboard_path)) + b"\n"


def export_handoff(
    paths: list[Path], output: Path, dashboard_path: Path | None = None
) -> None:
    data = render_handoff(paths, dashboard_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="export-functional-v1-comparison",
        description=(
            "Export sealed Functional V1 runs and their descriptive harness "
            "quality/token comparison as canonical JSON."
        ),
    )
    parser.add_argument("records", nargs="*", type=Path)
    parser.add_argument("--home", type=Path, default=Path(".model-benchmark"))
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--dashboard", type=Path, default=None)
    arguments = parser.parse_args(argv)
    records = list(arguments.records)
    if not records:
        records = sorted((arguments.home / "runs").glob("*/run-record.json"))
    output = arguments.output or arguments.home / "reports" / "comparison.json"
    dashboard = arguments.dashboard
    if dashboard is None:
        candidate = arguments.home / "reports" / "dashboard.html"
        dashboard = candidate if candidate.is_file() else None
    try:
        export_handoff(records, output, dashboard)
    except (ComparisonExportError, ReadoutError, OSError, ValueError) as error:
        print(f"comparison export: {error}", file=sys.stderr)
        return 2
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
