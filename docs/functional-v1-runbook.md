# Functional V1 operator runbook

How to execute Functional V1 benchmark runs in every supported configuration, and what
the worker must provide. The CLI surface is exactly four commands:

```sh
model-benchmark [--home DIR] [--json] {provision|preflight|run|inspect}
```

Every command reads one strict manifest. The committed DeepSeek, MiMo, MiniMax, and Hy3
examples are `functional-v1-manifest.yaml`, `functional-v1-mimo-v2.5.yaml`,
`functional-v1-minimax-m3.yaml`, and `functional-v1-hy3.yaml`; all state lives under
`--home` (default `.model-benchmark`).

## 1. Setup requirements

### Host (preflight fails closed on every row)

| Requirement | Minimum |
|---|---|
| Platform | native Linux/amd64 (no macOS, no other arch) |
| cgroup | v2 |
| CPUs | 8 |
| Memory | 24 GiB |
| Free Docker storage | 50 GiB |
| Storage driver | overlay2 on XFS mounted with `pquota`/`prjquota` |
| Concurrency envelope | 3 simultaneous cells (2 CPUs / 4 GiB / 8 GiB disk each) |

### Software

- Docker Engine + Compose v2 (Harbor 0.18 drives compose), `git`, `uv` (Python 3.12).
- A dedicated Docker daemon is strongly recommended so the benchmark cannot see or
  disturb the system daemon. The committed script provisions one end to end
  (128 GiB XFS loopback with project quotas, private network namespace, veth + NAT
  uplink, transient `containerd`/`dockerd` units):

```sh
sudo bash scripts/functional-v1-worker start    # idempotent; prints DOCKER_HOST
sudo bash scripts/functional-v1-worker status
sudo bash scripts/functional-v1-worker stop
export DOCKER_HOST=unix:///run/model-benchmark-docker/docker.sock
```

  The daemon does not survive reboot; rerun `start` after one. Registry pulls work
  despite a loopback-stub `/etc/resolv.conf` (dockerd falls back to public DNS through
  the NAT); the credential proxy's resolvers are pinned in the sealed cell overlay.

### Credential

Exactly one secret, never in the repo, never in command arguments:

```sh
printf 'MODEL_BENCHMARK_PROVIDER_API_KEY=<key>\n' > .env && chmod 600 .env
```

Conditions only ever receive an opaque per-Trial proxy token; the real key exists in the
operator environment and the per-Trial Credential Proxy.

### Checkout

```sh
git clone <repo> && cd model-benchmarking && uv sync --frozen
```

## 2. The standard run — all conditions, all scenarios

The sixteen-cell matrix (4 Scenario Packages × OMP, OpenCode, Hermes, Raw API) is the
only operator-executable unit. Functional V1 hard-cuts to this contract. Existing sealed
12-cell Run Records remain immutable archival evidence, but the current operator rejects
them; no compatibility layer, alias, or migration shim reinterprets them as current runs.

The one-command wrapper validates the committed inputs, starts the dedicated worker,
provisions, restores the worker uplink even if preflight fails, and executes the run:

```sh
scripts/run-functional-v1
```

The equivalent manual sequence is:

```sh
# 1. Network-enabled provisioning (idempotent, content-addressed; `reused: true` on repeat)
uv run --frozen --env-file .env model-benchmark --home .model-benchmark --json \
  provision functional-v1-manifest.yaml

# 2. Network-disabled preflight: drop the daemon's uplink for the whole window
sudo ip link set mb-host0 down
uv run --frozen --env-file .env model-benchmark --home .model-benchmark --json \
  preflight functional-v1-manifest.yaml            # expect "outcome": "passed"
sudo ip link set mb-host0 up

# 3. The run (provider-enabled). Prints the Run ID; seals a Run Record on completion.
uv run --frozen --env-file .env model-benchmark --home .model-benchmark --json \
  run functional-v1-manifest.yaml                  # expect "outcome": "sealed", "validity": "valid"

# 4. Read-only verification (repeatable, byte-identical)
uv run --frozen model-benchmark --home .model-benchmark --json inspect <RUN_ID>
```

Valid terminal dispositions are benchmark data: `valid_completed`,
`valid_limit_outcome` (token/cost/wall-time stop), `valid_harness_outcome` (e.g.
`condition-ended-before-provider-response`, `submission-rejected`). Any
`invalid_infrastructure` cell invalidates the run.

Evidence: `.model-benchmark/runs/<RUN_ID>/` — `run-record.json` + `.identity`,
`cells/<cell>/terminal.json`, `cells/<cell>/bundle/` (sealed Result Bundle),
`cells/<cell>/raw/proxy-evidence/proxy.jsonl` (per-response tokens, derived
`provider_cost_usd`, provider-reported `provider_reported_cost_usd`, pricing identity).

### Separate no-spend Dry-launch Qualification

The Dry-launch Qualification is lifecycle evidence, not a Functional V1 Run Record. It
never enters benchmark readouts or dashboards, and task success is irrelevant. Run it on
the exact clean candidate or merge commit before any paid Campaign:

```sh
scripts/qualify-functional-v1-dry-launch
```

The wrapper live-validates all four supported manifests against the `opencode-go`
catalog, provider route, model slugs, exact rates, and effective pricing windows. It starts
the dedicated worker, provisions the DeepSeek manifest as the structural reference, drops
`mb-host0` for preflight and the complete 16-cell execution window, and substitutes a
deterministic loopback provider inside each Credential Proxy. The proxy has only the
internal `proxy-only` network: no external-provider network, DNS, credential, or request is
available. Every cell must start its Condition, observe at least one proxy request, exit,
capture the trusted Submission, complete the Verifier, seal a Result Bundle, and clean up.

After execution, the wrapper restores and verifies `mb-host0` before it seals and inspects:

- `artifacts/qualification/functional-v1/dry-launch-qualification.json`;
- `artifacts/qualification/functional-v1/dry-launch-qualification.identity`; and
- `artifacts/qualification/functional-v1/dry-launch-qualification.sha256`.

Success requires 16 terminal lifecycles, 16 verified bundles, zero external egress, zero
external cost, no infrastructure/integrity invalidity, complete cleanup, and restored
uplink. The command fails rather than overwrite prior evidence. Any source, lock, manifest,
pricing, worker, or qualification change invalidates the record and requires a fresh output
path. No provider key is read and no paid Trial is run.

When a prior qualification already exists, preserve it and seal the changed candidate under
fresh paths. Pass the resulting output to the Campaign coordinator:

```sh
QUALIFICATION_TAG="$(date -u +%Y%m%dT%H%M%SZ)"
QUALIFICATION_HOME="$PWD/.model-benchmark-dry-launch-$QUALIFICATION_TAG"
QUALIFICATION_OUTPUT="$PWD/artifacts/qualification/functional-v1/dry-launch-qualification-$QUALIFICATION_TAG.json"
test ! -e "$QUALIFICATION_HOME"
test ! -e "$QUALIFICATION_OUTPUT"
MODEL_BENCHMARK_QUALIFICATION_HOME="$QUALIFICATION_HOME" \
MODEL_BENCHMARK_QUALIFICATION_OUTPUT="$QUALIFICATION_OUTPUT" \
  scripts/qualify-functional-v1-dry-launch

CAMPAIGN_ID="$(date -u +%Y%m%dT%H%M%SZ)"
CAMPAIGN_HOME="$PWD/.model-benchmark-paid-campaign-$CAMPAIGN_ID"
test ! -e "$CAMPAIGN_HOME"

scripts/run-functional-v1-campaign --home "$CAMPAIGN_HOME" \
  --qualification "$QUALIFICATION_OUTPUT"
```

### Integrated three-model paid Campaign

The integrated Campaign always starts from a new Functional V1 Home and creates exactly
three independent 16-cell Runs in fixed order: DeepSeek V4 Flash, Hy3, then MiniMax M3.
Choose one unique Campaign ID once, retain its Home path for inspection or interruption
recovery, and invoke the dedicated coordinator:

```sh
CAMPAIGN_ID="$(date -u +%Y%m%dT%H%M%SZ)"
CAMPAIGN_HOME="$PWD/.model-benchmark-paid-campaign-$CAMPAIGN_ID"
test ! -e "$CAMPAIGN_HOME"
scripts/run-functional-v1-campaign --home "$CAMPAIGN_HOME"
```

`test ! -e` is the always-fresh guard: a Campaign never starts in a Home containing prior
Runs. If execution is interrupted, resume that same Campaign by reusing the exact retained
path; do not generate a new Campaign ID:

```sh
scripts/run-functional-v1-campaign --home "$CAMPAIGN_HOME"
```

The coordinator requires the current sealed Dry-launch Qualification. It rejects unrelated,
duplicate, or out-of-order Runs and emits canonical JSON status before every action. Never
point it at a legacy 12-cell home. Preserve legacy evidence in place or move the complete
home to an archival path; never merge its records into the fresh Campaign Home.

The aggregate Campaign ceiling is $52. Before starting each model, the coordinator combines
sealed prior spend with that model's full qualified worst-case Run bound: $6.64832 for
DeepSeek, $6.73536 for Hy3, and $37.6731648 for MiniMax. It blocks before launch when the
remaining ceiling cannot cover the next bound. An infrastructure-invalid Run also blocks;
after reviewing its evidence, authorize exactly one replacement explicitly:

```sh
scripts/run-functional-v1-campaign --home "$CAMPAIGN_HOME" \
  --approve-infrastructure-retry <FAILED_RUN_ID>
```

A terminal `action: complete` status contains the three Run IDs, Run Record identities, and
actual cumulative cost. Inspect any Run with its emitted ID, then generate diagnostics only
from this Campaign home:

```sh
uv run --frozen model-benchmark --home "$CAMPAIGN_HOME" --json inspect <RUN_ID>
scripts/generate-functional-v1-results \
  "$CAMPAIGN_HOME"/runs/*/run-record.json \
  --output "$CAMPAIGN_HOME/reports"
```

The resulting dashboard remains `authority: none` / `claims: none`; Campaign membership does
not pool model identities or turn Functional V1 into a Production Experiment.

## 3. One model / another provider route

A manifest pins exactly one route and one exact model; benchmarking N models means N
manifests and N Runs. The integrated Campaign in section 2 is the required way to execute
all three with aggregate spend enforcement. To execute exactly one committed model for
diagnostics, give it its own new Functional V1 Home:

```sh
RUN_TAG="$(date -u +%Y%m%dT%H%M%SZ)"

# DeepSeek V4 Flash — one fresh 16-cell Run
DEEPSEEK_HOME="$PWD/.model-benchmark-deepseek-$RUN_TAG"
test ! -e "$DEEPSEEK_HOME"
MODEL_BENCHMARK_MANIFEST="$PWD/functional-v1-manifest.yaml" \
MODEL_BENCHMARK_HOME="$DEEPSEEK_HOME" \
  scripts/run-functional-v1

# Hy3 — one fresh 16-cell Run
HY3_HOME="$PWD/.model-benchmark-hy3-$RUN_TAG"
test ! -e "$HY3_HOME"
MODEL_BENCHMARK_MANIFEST="$PWD/functional-v1-hy3.yaml" \
MODEL_BENCHMARK_HOME="$HY3_HOME" \
  scripts/run-functional-v1

# MiniMax M3 — one fresh 16-cell Run
MINIMAX_HOME="$PWD/.model-benchmark-minimax-$RUN_TAG"
test ! -e "$MINIMAX_HOME"
MODEL_BENCHMARK_MANIFEST="$PWD/functional-v1-minimax-m3.yaml" \
MODEL_BENCHMARK_HOME="$MINIMAX_HOME" \
  scripts/run-functional-v1
```

Each command includes OMP, OpenCode, Hermes, and the Raw API Baseline across all four
Scenarios. Raw API is a comparison condition, not a fourth model, and has no separate Run
command. These standalone commands enforce each manifest's per-Trial limits but not the
three-model $52 aggregate Campaign ceiling.

### Continue to later models after one Run fails

The integrated Campaign stops on an infrastructure-invalid model by design. For diagnostic
coverage when every model must be attempted regardless of an earlier model's exit status,
run each model in a separate fresh Home and aggregate only the operator notifications:

```sh
#!/usr/bin/env bash
set -u

BATCH_TAG="$(date -u +%Y%m%dT%H%M%SZ)"
BATCH_ROOT="$PWD/.model-benchmark-diagnostic-batch-$BATCH_TAG"
failures=0

run_model() {
  local name="$1"
  local manifest="$2"
  local home="$BATCH_ROOT/$name"

  if [[ -e "$home" ]]; then
    printf 'FAIL: %s — Home already exists: %s\n' "$name" "$home" >&2
    failures=$((failures + 1))
    return
  fi

  if MODEL_BENCHMARK_MANIFEST="$PWD/$manifest" \
     MODEL_BENCHMARK_HOME="$home" \
     scripts/run-functional-v1; then
    printf 'PASS: %s — %s\n' "$name" "$home"
  else
    printf 'FAIL: %s — inspect %s\n' "$name" "$home" >&2
    failures=$((failures + 1))
  fi
}

run_model deepseek functional-v1-manifest.yaml
run_model hy3 functional-v1-hy3.yaml
run_model minimax functional-v1-minimax-m3.yaml

printf 'Diagnostic batch completed with %d failed model Run(s).\n' "$failures"
(( failures == 0 ))
```

Do not add `set -e`: continuing after a model exits nonzero is the purpose of this diagnostic
batch. Every valid or invalid Run Record remains sealed in its model Home. This is not one
Campaign, does not enforce the aggregate $52 Campaign ceiling, and cannot make a partial Run
valid. A shared provider fault may still stop later cells within the affected model Run.

### Run only a missing MiniMax model

After a Campaign stops before MiniMax, execute MiniMax as a separate fresh diagnostic Run:

```sh
RUN_TAG="$(date -u +%Y%m%dT%H%M%SZ)"
MINIMAX_HOME="$PWD/.model-benchmark-minimax-$RUN_TAG"
test ! -e "$MINIMAX_HOME"
MODEL_BENCHMARK_MANIFEST="$PWD/functional-v1-minimax-m3.yaml" \
MODEL_BENCHMARK_HOME="$MINIMAX_HOME" \
  scripts/run-functional-v1
```

Retain the printed Run ID and `MINIMAX_HOME`. This Run is independently inspectable but does
not repair or continue the earlier failed Campaign.

To add a different model or provider route:

1. Copy the manifest; edit `provider.base_url` (must be canonical HTTPS, no trailing
   slash) and `provider.model`.
2. Reseal the pricing record — rates from an authoritative source, identity recomputed:

```sh
uv run --frozen python - <<'EOF'
from model_benchmark.declarations.canonical import canonical_json_bytes
from model_benchmark.declarations.identities import DigestKind, TypedDigest
payload = {
    "schema_version": 1, "currency": "USD", "unit": "usd-per-million-tokens",
    "input_usd_per_million_tokens": "<rate>", "output_usd_per_million_tokens": "<rate>",
    "effective_from_utc": "<YYYY-MM-DDT00:00:00Z>", "effective_until_utc": "<...>",
    "source_url": "<https source>", "retrieved_at_utc": "<actual retrieval time>",
}
print(TypedDigest.from_bytes(DigestKind.PRICING_RECORD, canonical_json_bytes(payload)))
EOF
```

   Paste rates, window, source, `retrieved_at_utc`, and the printed identity into
   `provider.pricing`. `retrieved_at_utc` must fall inside the effective window; the
   window must cover the run date. Manifest load rejects any drift
   (`pricing-record-mismatch`).
3. Run section 2 against the new manifest. Limits are manifest-bound: 64 requests,
   600,000 tokens, $5.00 stop-after-cost, and 1800 s per Trial in every committed
   manifest. Provider-token use above 400,000 emits an advisory warning in inspect and
   every derived report without changing cell validity.

If the provider reports no monetary cost (flat-rate plans), enforcement and totals use
the exact Decimal cost derived from token usage at the sealed rates; any
provider-reported figure is recorded alongside as provenance.

## 4. One harness or one scenario — not operator-selectable

The matrix is fixed by design: a valid current Run Record always proves all sixteen cells, so
records are comparable and a partial run can never masquerade as an acceptance. There is
no CLI flag to run a single condition or scenario. (Single-condition schedules exist
only as `INTERNAL_QUALIFICATION_STAGES` on the runtime API for maintainer
qualification/tests — deliberately not reachable from the CLI.)

A cheaper-than-full-run signal: `preflight` exercises provisioning integrity, resource
enforcement, and proxy isolation for all four conditions without any provider spend.

The root `run_*.py` / `poc_harness.py` scripts are the pre-V1 exploratory PoC (legacy,
Windows-oriented); they are not part of the sealed V1 protocol.

## 5. Repeats, resume, and inspection

- Each `run` mints a fresh Run ID; sealed Run Records are immutable. Repetition = run
  again (same manifest, same provisioned inputs).
- `run --resume <RUN_ID>` (no manifest argument): resumes only an interrupted run; on a
  sealed Run ID it is a no-op that returns exactly the `inspect` payload.
- `inspect <RUN_ID>` is read-only, deterministic, and byte-identical across calls; it
  re-verifies record and bundle digests on every read.
- After completion nothing Run-owned remains: no containers, networks, volumes, or
  `/tmp` scratch. `docker ps --all` / `docker network ls` should show only defaults.

### Replace one infrastructure-invalid diagnostic Run

A sealed infrastructure-invalid Run Record is immutable evidence: never delete, rewrite, or
resume it. To repeat exactly one model in the same Functional V1 Home, run the same manifest
again. The replacement receives a fresh Run ID:

```sh
HOME="$PWD/.model-benchmark"
MANIFEST="$PWD/functional-v1-hy3.yaml"
MODEL_BENCHMARK_MANIFEST="$MANIFEST" MODEL_BENCHMARK_HOME="$HOME" \
  scripts/run-functional-v1
uv run --frozen model-benchmark --home "$HOME" --json inspect <REPLACEMENT_RUN_ID>
```

Require the replacement inspection to report `outcome: complete`, `state: complete`, and
`validity: valid`. Then pass only the intended complete, valid records to reporting; the
zero-argument generator still discovers the preserved invalid record and therefore fails
closed:

```sh
scripts/generate-functional-v1-results \
  "$HOME/runs/<VALID_RUN_ID_1>/run-record.json" \
  "$HOME/runs/<REPLACEMENT_RUN_ID>/run-record.json" \
  "$HOME/runs/<VALID_RUN_ID_2>/run-record.json" \
  --output "$HOME/reports"
```

This is a diagnostic repetition plus explicit record selection. It does not repair an
integrated Campaign whose coordinator reports invalid run order, and the excluded invalid
record is never converted into a model failure.

## 6. Generate results and dashboards

Reporting is read-only: it consumes sealed `run-record.json` files and needs no Docker,
provider credential, or network access. The generated JSON and Markdown are paired
diagnostic readouts. The self-contained HTML selector switches between the campaign
comparison, a task-overlap view across every model, and one complete model view. Task
overlap renders strict success as a binary Yes/No matrix and provider tokens as model lines
across the same harnesses; its quality-first task leader excludes the raw-api baseline. Small
functions only switch views and draw the embedded values: no external request or
client-side statistical calculation occurs. All outputs retain the `authority: none` /
no-claims boundary of the source records.

Generate reports for every sealed run under `.model-benchmark/runs/`:

```sh
scripts/generate-functional-v1-results
```

The default output directory is `.model-benchmark/reports/`. It contains
`dashboard.html` plus one `readout-<manifest-sha256>.json` and
`readout-<manifest-sha256>.md` pair per manifest identity. Records from different
manifests become separate dashboard versions and separate readouts; records sharing a
manifest are analyzed together as paired repetitions. The script prints every written
path.
Each invocation replaces prior generated dashboard/readout files in that directory while
preserving unrelated files.

The dashboard starts with a harness comparison across every selected model and test. Strict
`task_success` is the quality endpoint; provider tokens break exact quality ties only. The
`raw-api` condition remains visible as a baseline but is excluded from harness selection.
Per-model and per-test matrices retain the denominators and mean tokens behind the observed
leader. This comparison is descriptive and does not change the no-claims boundary.

Export the same comparison plus exact source Run Records as reusable canonical JSON:

```sh
scripts/export-functional-v1-comparison
```

The default output is `.model-benchmark/reports/comparison.json`. Pass record paths,
`--output`, or `--dashboard` to control the self-contained handoff. Its fields and selection
rule are documented in [`comparison-v1-handoff.md`](../comparison-v1-handoff.md).

Export one run with its complete per-cell evidence in the documented session format:

```sh
uv run --frozen scripts/export-functional-v1-session \
  .model-benchmark/runs/<RUN_ID>/run-record.json
```

The default `handoff-<RUN_ID>.json` is written beside `dashboard.html` and links that
dashboard when it exists. Unlike readout generation, this export requires the complete Run
directory because it verifies and includes terminal, Result Bundle, and provider-response
evidence. See [`functional-v1-handoff.md`](../functional-v1-handoff.md) for every field.

To report only selected runs or choose another destination, pass their sealed records:

```sh
scripts/generate-functional-v1-results \
  .model-benchmark/runs/<RUN_ID_1>/run-record.json \
  .model-benchmark/runs/<RUN_ID_2>/run-record.json \
  --output /tmp/functional-v1-results \
  --title 'Functional V1 — July campaign'
xdg-open /tmp/functional-v1-results/dashboard.html
```

The dashboard automatically labels each version with the exact provider model from the
Run's bound `input/resolved-manifest.json`; a standalone record without that bound input
falls back to its manifest digest. To override a display label, map an identity prefix of at
least eight hexadecimal characters to a label and pass `--names`. Display labels never alter
sealed identities:

```json
{"57e2ba7a": "deepseek-v4-flash — July campaign"}
```

```sh
scripts/generate-functional-v1-results --names manifest-names.json
```

Generation fails closed if any selected record is incomplete, invalid, malformed, or
inconsistent with the other records in its manifest group. Given the same records,
title, and names map, output bytes are deterministic.

## 7. After changing runtime code

Condition-image identities embed the runtime tree (`src/model_benchmark/**`); any change
there stales the four condition locks and every manifest that pins them:

```sh
uv run --frozen python - <<'EOF'
import json
from pathlib import Path
from model_benchmark.declarations.identities import DigestKind, TypedDigest
from model_benchmark.runtime.execution import condition_image_content_digest, _runtime_source_root

locks = {c: f"profiles/functional-v1/{n}.condition.json" for c, n in [
    ("omp", "omp-v16.4.0"), ("opencode", "opencode-v1.17.18"),
    ("hermes", "hermes-v0.18.2"), ("raw-api", "raw-api-v1")]}
for condition, relative in locks.items():           # 1. reseal each lock's image pin
    path = Path(relative); data = path.read_bytes(); lock = json.loads(data)
    new = condition_image_content_digest(condition, lock, _runtime_source_root())
    path.write_bytes(data.replace(lock["image"]["content_digest"].encode(), new.encode()))
    print(condition, "->", str(TypedDigest.from_bytes(      # 2. re-pin this in the manifest
        DigestKind.FUNCTIONAL_V1_CONDITION, path.read_bytes())))
EOF
```

Update every affected manifest's `conditions.<name>.digest` with the printed
`functional-v1-condition:` identities, then re-run `provision` (it will build fresh
sealed images). The dev gate (`uv run python scripts/verify.py run-development
--base origin/master --head HEAD`) must stay green.

## 8. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `unsupported-native-platform` before any Docker call | not native Linux/amd64 |
| provision/preflight can't reach the daemon | reboot cleared the transient units or an interrupted preflight left the uplink down — `sudo bash scripts/functional-v1-worker start` restores both |
| `condition-image-pin-mismatch` / `reference-digest-mismatch` | runtime tree changed — section 7 |
| `invalid-pricing-record` / `pricing-record-mismatch` | pricing fields edited without resealing — section 3 |
| `pricing-record-expired` at `run` start | the sealed record's `effective_until_utc` has passed — re-retrieve and reseal per section 3; `inspect` and sealed-run `run --resume` are unaffected |
| preflight isolation probe fails on proxy name | proxy container died at start — check its env is complete; the proxy import closure must stay stdlib-only (guarded by `tests/architecture`) |
| provider unreachable during `run` only | unexpected after the wrapper's uplink restore — rerun `sudo bash scripts/functional-v1-worker start`; inspect host routing if it persists |
