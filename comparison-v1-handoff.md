# Harness comparison handoff JSON fields

The export is a self-contained, canonical JSON view of selected sealed Functional V1 Run
Records. It carries the exact source records, their resolved model strata when available, and
a reusable descriptive comparison. Decimal ratios are strings to avoid binary floating-point
rounding.

Generate it from every complete, valid Run Record under the default home:

```sh
scripts/export-functional-v1-comparison
```

Select records or another destination explicitly when required:

```sh
scripts/export-functional-v1-comparison \
  .model-benchmark/runs/<RUN_ID>/run-record.json \
  --dashboard .model-benchmark/reports/dashboard.html \
  --output /tmp/comparison.json
```

## Top level

| Field | Meaning |
|---|---|
| `schema` | Export format. Currently `model-benchmark-comparison-handoff/v1`. |
| `purpose` | Human-readable description of the document. |
| `source` | Selected sealed record identities, paths, and optional dashboard path. |
| `comparison` | Reusable quality/token analysis (`harness-comparison/v1`). |
| `strata` | Exact manifest/model strata represented by the comparison. |
| `runs` | Exact sealed Run Record values and their identities. |

## Comparison method

`task_success` is the primary quality endpoint. The observed selection is lexicographic:

1. maximize strict task-success rate among harness conditions;
2. among exact quality ties only, minimize mean provider tokens per executed cell; and
3. report a tie if both values remain equal.

`raw-api` is a baseline. It remains visible in every metric table but is never eligible for
harness selection. No weighted quality/cost score is created. Missing `task_success` values
count as failures and are disclosed. Every executed cell has one weight.

The result has `authority: descriptive_only`. It is an observed routing aid, not a supported
statistical winner claim; Run Record/readout authority remains `none`.

## `source`

| Field | Meaning |
|---|---|
| `dashboard_path` | Related generated HTML path, or `null`. |
| `run_records[]` | Source `path`, sealed `identity`, and `run_id`. |

## `comparison`

| Field | Meaning |
|---|---|
| `schema` | `harness-comparison/v1`. |
| `authority` | Always `descriptive_only` in v1. |
| `method` | Endpoint, selection, baseline, missing-value, and weighting rules. |
| `overall` | Aggregation across every selected model/test cell. |
| `by_model[]` | One independent manifest/model stratum. |
| `by_scenario[]` | One test aggregated across selected model strata. |

Every scope (`overall`, `by_model[]`, or `by_scenario[]`) contains:

| Field | Meaning |
|---|---|
| `cells` | Number of executed cells in the scope. |
| `harnesses[]` | Condition metrics in fixed neutral order. |
| `pareto_front` | Eligible harnesses not dominated on task success and mean tokens. |
| `selection` | Observed quality-first selection and its exact rule. |

`overall` additionally records selected Run, model, and test counts plus `model_selections`,
the number of model strata led by each harness.

### Harness metrics

| Field | Meaning |
|---|---|
| `condition` | Harness name or baseline arm. |
| `role` | `harness` or `baseline`. |
| `cells` | Denominator for cell-weighted metrics. |
| `task_successes` | Strict successful cells. |
| `task_success_recorded`, `missing_task_success` | Quality-data coverage. |
| `task_success_rate` | Successes divided by cells; decimal string. |
| `provider_requests` | Provider responses across the cells. |
| `provider_tokens` | Total input plus output tokens. |
| `provider_tokens_per_cell` | Mean tokens per executed test cell. |
| `provider_tokens_per_success` | Tokens divided by strict successes, or `null`. |
| `derived_cost_usd`, `derived_cost_usd_per_cell` | Cost from sealed pricing. |
| `mean_duration_seconds` | Mean sealed cell duration. |
| `score_means` | Each non-`task_success` verifier dimension averaged independently. |

### `selection`

| Field | Meaning |
|---|---|
| `status` | `selected`, `tie`, or `unavailable`. |
| `condition` | Unique selected harness, otherwise `null`. |
| `conditions` | Harnesses tied after both selection steps. |
| `quality_leaders` | Harnesses sharing the highest task-success rate. |
| `token_minimum` | Lowest-token harnesses regardless of quality. |
| `rule` | Exact human-readable lexicographic rule. |
| `authority` | `descriptive_only`. |

## `strata[]`

Each stratum records `manifest_identity`, `resolved_manifest_identity`, display `model`,
contributing `run_ids`, and the exact `resolved_manifest`. The resolved document is `null`
only when the selected standalone Run Record has no bound `input/resolved-manifest.json`.
When present, its canonical digest is checked against the Run Record before export.

## `runs[]`

Each entry preserves the source `path`, sealed `run_record_identity`, and exact `run_record`
object. Consumers can recompute the comparison without access to `.model-benchmark`; source
paths are locators and do not replace the embedded evidence.
