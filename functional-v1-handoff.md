# Functional V1 handoff JSON fields

The file is a self-contained view of one sealed benchmark run. It is minified onto one
line for sharing; whitespace has no meaning. Monetary values are decimal strings so they
can be read without floating-point rounding.

## Export

Export one complete, valid run. The default output is
`.model-benchmark/reports/handoff-<RUN_ID>.json`; an existing dashboard in that directory
is linked automatically. Supply `--commit` only when the exact producer checkout is known.

```sh
uv run --frozen scripts/export-functional-v1-session \
  .model-benchmark/runs/<RUN_ID>/run-record.json \
  --commit <FULL_PRODUCER_COMMIT>
```

The reusable Python interface separates construction from I/O:

```python
from pathlib import Path
from scripts.session_export import build_handoff, export_handoff, render_handoff

handoff = build_handoff(Path("<RUN_RECORD>"), dashboard_path=Path("<DASHBOARD>"))
export_handoff(Path("<RUN_RECORD>"), Path("<OUTPUT>"))
```

The exporter verifies the Run Record identity, bound manifest and source digests, header and
cell sidecars, Result Bundle inventories, and credential-proxy evidence before writing. It
fails rather than emitting a partial handoff. Repeating the same export arguments produces
identical bytes.

## Top level

| Field | Meaning |
|---|---|
| `schema` | Handoff format and version. Currently `model-benchmark-session-handoff/v1`. |
| `purpose` | Short description of the file. |
| `source` | Identities and paths that locate the sealed source evidence. |
| `run` | Whole-run status, totals, and grouped aggregates. |
| `manifest` | Exact benchmark configuration used by the run. |
| `provenance` | Provisioning and preflight evidence inherited from the Run Record. |
| `cells` | One entry per scenario × harness execution. |

## `source`

| Field | Meaning |
|---|---|
| `commit` | Git commit of the checkout that produced the run, or `null` if unavailable. |
| `run_id` | Unique identifier of the run. |
| `run_record_identity` | Content identity of the sealed Run Record. |
| `run_record_schema_version` | Schema version of the source Run Record. |
| `manifest_identity` | Content identity of the declared Functional V1 manifest. |
| `resolved_manifest_identity` | Identity after referenced locks and inputs were resolved. |
| `header_sha256` | Digest of the Run Record header. |
| `source_yaml_sha256` | Digest of the source manifest YAML. |
| `run_record_path` | Source `run-record.json` path at export time. |
| `dashboard_path` | Related dashboard path, or `null` when none was supplied. |

## `run`

| Field | Meaning |
|---|---|
| `state` | Lifecycle state, such as `complete` or `incomplete`. |
| `validity` | Overall evidence validity, such as `valid` or `invalid`. |
| `cell_count` | Number of exported cells. |
| `unscheduled_cells` | Expected cells that never entered the schedule. |
| `started_at_utc`, `ended_at_utc` | Earliest cell start and latest cell end. |
| `wall_clock_seconds` | Elapsed time between those two timestamps. |
| `sum_cell_duration_seconds` | Sum of cell durations; may exceed wall time because cells run concurrently. |
| `dispositions` | Count of cells by terminal disposition. |
| `task_successes` | Cells whose score has `task_success: true`. |
| `total_requests` | Provider responses counted by the benchmark. |
| `total_rejected_proxy_requests` | Proxy calls rejected before becoming provider requests. |
| `total_input_tokens`, `total_output_tokens` | Token totals by direction. |
| `total_provider_tokens` | Total input plus output tokens. |
| `total_derived_cost_usd` | Authoritative cost derived from sealed tokens and pricing. |
| `total_provider_reported_cost_usd` | Sum reported by the provider, or `null` when unavailable. |
| `provider_reported_cost_complete` | Whether every provider response included a reported cost. |
| `by_harness` | The same key totals grouped by harness. |
| `by_scenario` | The same key totals grouped by scenario. |

Each `by_harness.<name>` and `by_scenario.<name>` object contains `cells`,
`task_successes`, `requests`, `rejected_proxy_requests`, `input_tokens`,
`output_tokens`, `provider_tokens`, and `derived_cost_usd`.

## `manifest`

This is the exact parsed manifest rather than a summary:

- `schema_version`: manifest format version.
- `provider`: route, model, and pricing record. Pricing includes currency, unit, input
  and output rates, effective dates, source, retrieval time, and identity.
- `limits`: request, token, cost, wall-time, CPU, memory, and disk limits per cell.
- `execution`: concurrency and execution policy.
- `scenarios`: scenario packages and their sealed identities.
- `conditions`: harness configurations and their sealed identities.

## `provenance`

| Field | Meaning |
|---|---|
| `schema_version` | Provenance format version. |
| `provisioning_manifest_identity` | Identity of the inputs actually provisioned. |
| `preflight_report_sha256` | Digest of the preflight report accepted before execution. |

## `cells[]`

| Field | Meaning |
|---|---|
| `cell_id` | Stable schedule identifier. |
| `scenario` | Scenario package executed by the cell. |
| `harness` | Condition under evaluation: `omp`, `opencode`, `hermes`, or `raw-api`. |
| `model` | Provider model used for every request in the cell. |
| `outcome` | Terminal status and evidence validity. |
| `scores` | Verifier score vector, including `task_success`. |
| `usage` | Cell-level request, token, and cost accounting. |
| `timing` | Start, end, and duration. |
| `limits` | Resource and budget limits enforced for the cell. |
| `execution` | Handoff and Harbor execution details. |
| `evidence` | Bundle identities, sizes, and source digests. |
| `events` | Budget, infrastructure, integrity, cleanup, and rejected proxy events. |
| `requests` | One entry per provider response. |

### `cells[].outcome`

| Field | Meaning |
|---|---|
| `disposition` | Protocol terminal result, for example `valid_completed` or `valid_limit_outcome`. |
| `reason_code` | Machine-readable explanation for the disposition. |
| `terminal_phase` | Lifecycle phase where the cell ended. |
| `evidence_valid` | Whether the cell evidence passed integrity checks. |
| `quarantined` | Whether the result was isolated from normal analysis. |
| `limitations` | Diagnostic limitations that do not necessarily invalidate the cell. |

### `cells[].usage`

| Field | Meaning |
|---|---|
| `requests` | Number of successful provider-response evidence entries. |
| `rejected_proxy_requests` | Calls rejected by the proxy and excluded from provider accounting. |
| `input_tokens`, `output_tokens` | Tokens by direction. |
| `provider_tokens` | Input plus output tokens. |
| `derived_cost_usd` | Cost calculated from tokens and sealed rates. |
| `recorded_cost_usd` | Derived cost sealed in the Run Record; it must match `derived_cost_usd`. |
| `input_cost_usd`, `output_cost_usd` | Derived cost split by token direction. |
| `provider_reported_cost_usd` | Provider-reported sum, or `null` when unavailable. |
| `provider_reported_cost_complete` | Whether all responses supplied that value. |
| `pricing_record_identity` | Sealed pricing record used for derived cost. |
| `token_overshoot`, `cost_overshoot_usd` | Amount beyond a stop threshold caused by an in-flight response. |
| `token_overshoot_explicit`, `cost_overshoot_explicit` | Whether the corresponding overshoot was explicitly evidenced. |

### `cells[].timing`

`started_at_utc` and `ended_at_utc` are UTC timestamps. `duration_ns` is the sealed
integer duration; `duration_seconds` is its convenient numeric conversion.

### `cells[].execution`

| Field | Meaning |
|---|---|
| `handoff` | Submitted artifact type, such as `patch`. |
| `handoff_rejection` | Rejection detail, or `null`. |
| `harbor_trial_name` | Harbor trial identifier. |
| `harbor_exit_code` | Harbor process exit code. |
| `harbor_exception` | Captured exception, or `null`. |
| `harbor_stdout`, `harbor_stderr` | Captured trial output. |

### `cells[].evidence`

| Field | Meaning |
|---|---|
| `result_bundle_identity` | Content identity of the sealed Result Bundle. |
| `bundle_artifact_count` | Number of files in the bundle. |
| `bundle_total_bytes` | Total bundle size. |
| `start_sha256`, `terminal_sha256` | Digests of cell start and terminal records. |

### `cells[].events`

`budget`, `infrastructure`, and `integrity` contain protocol events of those classes.
`cleanup_before` and `cleanup_after` list leaked resources observed at each boundary.
`proxy_non_response` preserves rejected proxy calls; these are not provider responses and
may have no token or cost fields.

### `cells[].requests[]`

| Field | Meaning |
|---|---|
| `index` | Provider request sequence number within the cell. |
| `status` | Provider HTTP status. |
| `input_tokens`, `output_tokens`, `provider_tokens` | Per-response token accounting. |
| `derived_cost_usd` | Per-response cost from sealed pricing. |
| `provider_reported_cost_usd` | Provider's value, or `null`. |
| `input_cost_usd`, `output_cost_usd` | Derived directional cost components. |
| `duration_ns` | Provider-response latency in nanoseconds. |
| `reason_code` | Budget or protocol reason, or `null`. |
| `budget_events` | Budget transitions caused by this response. |
| `token_overshoot`, `cost_overshoot_usd` | Threshold overshoot attributed to this response. |

Use derived cost for benchmark accounting. Provider-reported cost is retained only as
provenance and may differ because the provider applies a different billing policy.
