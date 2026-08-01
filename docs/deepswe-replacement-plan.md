# DeepSWE replacement plan

## Executive summary

Replace the active Functional V1 framework completely with a fresh, thin integration repository: [`MihaiA24/coding-agent-benchmarking`](https://github.com/MihaiA24/coding-agent-benchmarking). Preserve this repository and selected sealed Functional V1 Runs only as archives; do not maintain two active benchmark systems.

The new repository will consume two external components without forks:

- the packaged, lockfile-pinned Pier release as the Benchmark substrate;
- one exact DeepSWE Git revision as the external Scenario catalog.

It will own only what the accepted local benchmark requires: local Pier-compatible Scenarios for repositories absent from DeepSWE, OMP and Hermes Pier agents, an OpenCode mapping, one multi-Harness run command, and validation of a small result/accounting record. Pier continues to own containers, agent lifecycle, artifact capture, pristine verification, results, resume, and the viewer.

This is a **full active replacement**, not a partial migration. “Partial” applies only to preservation: old code remains available at the final `functional-v1-archive` tag, and selected sealed Runs and reports remain in the plain local sibling folder `../model-benchmarking-archive/`.

## Decision and evidence

The recommendation follows the closed [Wayfinder map](https://github.com/MihaiA24/model-benchmarking/issues/127) decisions:

- [Capability assessment](https://github.com/MihaiA24/model-benchmarking/issues/128#issuecomment-5145961749): DeepSWE/Pier support authored tasks and verifier-backed outcomes; repository selection, the required Harness set, and mandatory accounting need bounded adaptation.
- [Scenario contract](https://github.com/MihaiA24/model-benchmarking/issues/130#issuecomment-5151311208): a Scenario is a canonical Pier task directory, not another manifest. Its metadata pins the repository URL and full commit; all Harnesses run the same task; binary `reward` is task success.
- [Harness and accounting contract](https://github.com/MihaiA24/model-benchmarking/issues/131#issuecomment-5151357304): external `BaseInstalledAgent` plugins, cached reproducible installs, one Provider Route/model per comparison, native accounting with explicit provenance, and fixture-plus-live qualification.
- [Local prototype](https://github.com/MihaiA24/model-benchmarking/issues/134#issuecomment-5151480064): one no-spend DeepSWE Trial completed on Darwin/arm64 in 2m47s with artifact handoff, separate verification, persisted results, resume, and viewer inspection.
- [Reuse boundary](https://github.com/MihaiA24/model-benchmarking/issues/129#issuecomment-5151511891): create a fresh thin integration repository; do not fork DeepSWE or carry the current coordinator.
- [Cutover strategy](https://github.com/MihaiA24/model-benchmarking/issues/132#issuecomment-5151641892): qualify once, perform a hard cutover, keep a simple local archive, tag the old code, then archive this GitHub repository.

External claims use DeepSWE commit [`e016041a6ccf8da29906afc9a3f5a8df940a1f78`](https://github.com/datacurve-ai/deep-swe/commit/e016041a6ccf8da29906afc9a3f5a8df940a1f78) and Pier commit [`fefa7475a32bb05271abdea378e8083c83eb5c35`](https://github.com/datacurve-ai/pier/commit/fefa7475a32bb05271abdea378e8083c83eb5c35), which reports version 0.3.0. The complete source comparison is in the [capability assessment](https://github.com/MihaiA24/model-benchmarking/blob/60c9bfa6f6718545a3aecc4492a7905590b8ba92/research/deepswe-capability-assessment.md). Current-framework comparisons use baseline [`a581d17609c02383529efd09000b23282abf4b27`](https://github.com/MihaiA24/model-benchmarking/commit/a581d17609c02383529efd09000b23282abf4b27).

## Scope

### Required

1. The operator selects one or more authored Scenario directories. Each Scenario metadata record identifies the Evaluated repository and immutable baseline commit.
2. The operator selects OMP, OpenCode, Hermes, or any subset.
3. Another Harness is addable through Pier’s supported custom-agent import path, without a Pier fork.
4. Every Trial records binary task outcome, provider input/cache/output tokens, USD cost, accounting provenance, timestamps, and any error.
5. One comparison uses the same Scenario set, Provider Route, and exact model for every selected Harness.
6. The path is useful locally and exposes Pier’s existing results, verifier reports, artifacts, resume, and viewer.

### Explicitly not required

- Functional V1 manifests, Condition Locks, fixed 16-cell scheduling, Credential Proxy, sealed Result Bundle, Run Record, proof reuse, paired bootstrap readout, or evidence-grade claim authority.
- A Raw API baseline, hosted leaderboard, public/private suite governance, or formal ranking.
- A configuration-only plugin system, arbitrary Git URL execution, or automatic verifier generation. A repository becomes selectable only after a Pier-compatible Scenario with a meaningful verifier exists.
- DeepSWE or Pier forks, vendored copies of their task catalog, compatibility shims, or two active benchmark frameworks.

## Capability disposition

| Capability | DeepSWE/Pier at reviewed pins | Target action |
| --- | --- | --- |
| Existing evaluated repositories | DeepSWE ships authored task directories whose metadata binds repository and base commit; Pier runs local task paths ([sample task](https://github.com/datacurve-ai/deep-swe/blob/e016041a6ccf8da29906afc9a3f5a8df940a1f78/tasks/abs-module-cache-flags/task.toml), [Pier job config](https://github.com/datacurve-ai/pier/blob/fefa7475a32bb05271abdea378e8083c83eb5c35/src/pier/models/job/config.py)). | Fetch one pinned catalog and select task paths directly. |
| Repositories absent from DeepSWE | Pier does not turn an arbitrary Git URL into a verified task; Git-shaped task fields are not the execution path ([Pier job loader](https://github.com/datacurve-ai/pier/blob/fefa7475a32bb05271abdea378e8083c83eb5c35/src/pier/job.py)). | Store only newly authored Pier-compatible task directories under the new repository’s `tasks/`. |
| OpenCode | Pier includes an installed OpenCode agent ([agent factory](https://github.com/datacurve-ai/pier/blob/fefa7475a32bb05271abdea378e8083c83eb5c35/src/pier/agents/factory.py)). | Reuse it only after native-output and accounting fixtures prove the accepted contract. |
| OMP and Hermes | Neither is a Pier built-in; Pier accepts a custom agent class through `--agent-import-path` ([factory](https://github.com/datacurve-ai/pier/blob/fefa7475a32bb05271abdea378e8083c83eb5c35/src/pier/agents/factory.py), [`BaseAgent`](https://github.com/datacurve-ai/pier/blob/fefa7475a32bb05271abdea378e8083c83eb5c35/src/pier/agents/base.py)). | Implement two small external `BaseInstalledAgent` plugins. |
| New Harness | Pier already defines setup/run/install/network/model hooks for custom agents ([installed-agent base](https://github.com/datacurve-ai/pier/blob/fefa7475a32bb05271abdea378e8083c83eb5c35/src/pier/agents/installed/base.py)). | Copy the smaller of the OMP/Hermes plugin patterns and pass its import path; no registry framework or entry-point discovery. |
| Task outcome | DeepSWE transfers declared artifacts into a pristine verifier and emits binary reward plus diagnostic fractions ([DeepSWE README](https://github.com/datacurve-ai/deep-swe/blob/e016041a6ccf8da29906afc9a3f5a8df940a1f78/README.md), [verifier result](https://github.com/datacurve-ai/pier/blob/fefa7475a32bb05271abdea378e8083c83eb5c35/src/pier/models/verifier/result.py)). | Use `reward == 1` as success and retain other verifier metrics as diagnostics. |
| Tokens and cost | Pier has nullable adapter-populated token and USD fields and aggregates populated values ([AgentContext](https://github.com/datacurve-ai/pier/blob/fefa7475a32bb05271abdea378e8083c83eb5c35/src/pier/models/agent/context.py), [job result](https://github.com/datacurve-ai/pier/blob/fefa7475a32bb05271abdea378e8083c83eb5c35/src/pier/models/job/result.py)). | Require adapters to populate them; reject an accounting-invalid Trial from comparisons. Billed cost wins, otherwise use a marked estimate from a pinned price. |
| Containers, artifacts, verifier, results, resume | Pier already owns the local lifecycle and result tree ([Pier README](https://github.com/datacurve-ai/pier/blob/fefa7475a32bb05271abdea378e8083c83eb5c35/README.md), [trial lifecycle](https://github.com/datacurve-ai/pier/blob/fefa7475a32bb05271abdea378e8083c83eb5c35/src/pier/trial/trial.py)). | Reuse unchanged. Do not wrap or reproduce these modules. |
| Viewer | The prototype found the Git-source install API-only, while exact PyPI `datacurve-pier==0.3.0` included the frontend ([prototype](https://github.com/MihaiA24/model-benchmarking/tree/prototype/deepswe-local-trial/prototypes/deepswe-local-trial)). | Pin the packaged release and its lockfile hashes. |
| Historical Functional V1 evidence | Current master verifies immutable local Run records and generates static reports ([runbook](https://github.com/MihaiA24/model-benchmarking/blob/a581d17609c02383529efd09000b23282abf4b27/docs/functional-v1-runbook.md#5-repeats-resume-and-inspection)). | Keep selected Runs/reports in a plain local sibling Model Home and keep old inspector code at a final tag. Do not migrate the evidence format. |

## Target architecture

```mermaid
flowchart LR
    O[Operator] --> C[one thin run command]
    C --> D[DeepSWE pinned task paths]
    C --> L[local Pier task paths]
    C --> A[OMP / OpenCode / Hermes agent mapping]
    A --> P[packaged Pier]
    D --> P
    L --> P
    P --> E[Docker task + pristine verifier]
    P --> J[Pier jobs and trial results]
    J --> V[required-field validator]
    V --> S[summary.json]
    J --> W[Pier viewer]
```

### External, pinned, unchanged

- `datacurve-pier==0.3.0`, resolved with hashes in `uv.lock`. Pier remains the only Benchmark substrate.
- DeepSWE checkout at `e016041a6ccf8da29906afc9a3f5a8df940a1f78`, stored in a local cache by one bootstrap script. It is not a submodule and no task is copied merely for selection.
- Prebuilt Scenario images referenced by task metadata.

### Owned by `coding-agent-benchmarking`

- `scripts/bootstrap`: install locked dependencies, fetch the exact DeepSWE revision if absent, verify `HEAD`, and print the catalog path.
- `tasks/`: only project-authored Pier task directories for repositories absent from the pinned external catalog.
- `agents/omp.py` and `agents/hermes.py`: reproducible install specification, launch, native artifact parsing, and `AgentContext` population. OpenCode remains a Pier built-in unless qualification disproves its contract.
- One `coding-agent-benchmark` command. Inputs are task paths, repeated `--harness`, one `--provider-route`, one exact `--model`, and `--jobs-dir`. It launches one Pier job per Harness beneath one comparison directory, then validates and writes one summary.
- Native-output fixtures and the smallest deterministic checks that defend adapter accounting and summary validation.

No wrapper Scenario manifest, dependency-injection framework, plugin registry, database, proxy, scheduler service, or custom viewer is introduced.

### Run/output shape

```text
<jobs-dir>/<comparison-id>/
├── omp/                 # ordinary Pier job tree
├── opencode/            # ordinary Pier job tree
├── hermes/              # ordinary Pier job tree
└── summary.json         # required comparison record and Pier paths
```

`comparison-id` may be Pier’s timestamp/identifier; it does not need a new identity protocol. `summary.json` is a diagnostic index, not a sealed Result Bundle.

## Scenario and selection contract

A Scenario is the Pier task directory itself. `task.toml` must bind:

- `metadata.repository_url`;
- `metadata.base_commit_hash` as a full immutable commit;
- task instruction;
- reproducible environment/image and resource limits;
- declared patch/artifact handoff;
- a separate verifier whose `reward` is exactly 0 or 1.

The operator selects paths from the pinned DeepSWE checkout and/or local `tasks/`. Every selected Harness receives the exact same directory. No Harness-specific prompt, patch, verifier, or task variant is allowed. Other verifier rewards and CTRF/test reports remain diagnostics.

“Choose a repository” therefore means “choose an authored Scenario that pins that repository.” A Git repository without a compatible task and verifier is not benchmark-ready and must be authored under `tasks/` first.

## Harness and accounting contract

### Harness installation and execution

- OMP and Hermes subclass Pier’s installed-agent base and use a cached `AgentInstallSpec`.
- The install fingerprint is a checksum-verified release artifact or a deterministic package/source pin. Cache miss setup is identical to the preinstalled/cache path.
- OpenCode uses Pier’s built-in only if its native fixture and capped live smoke satisfy the same fields and token semantics.
- Another Harness is one agent module plus `--agent-import-path`; no central discovery mechanism is needed.

### Provider Route and credential

One comparison fixes a Provider Route and exact model across all selected Harnesses. Initially supported routes are OpenRouter or OpenCode Go subscription routing. Use one dedicated benchmark credential and apply a provider-side cap/restriction when supported. Inject it through Pier’s existing environment mechanism; do not rebuild the current Credential Proxy.

### Required `summary.json` row

Each Trial row must contain:

- Scenario name, task checksum/path, repository URL, and base commit;
- Harness name and exact version/install fingerprint;
- Provider Route name and exact model;
- binary outcome;
- input tokens including cache, cache-read tokens, and output tokens;
- non-null USD cost;
- accounting provenance and cost basis (`billed` or `pinned-price-estimate`);
- Trial start/finish timestamps and Pier result path;
- error type/message or null.

`input_tokens` already includes cached input in Pier semantics; never add `cache_tokens` to it. Preserve cache creation/write tokens as optional extra data when a Harness exposes them.

A Trial with missing required accounting is retained in Pier for diagnosis but marked `accounting_valid: false` and excluded from comparisons. Prefer billed/native USD. If only usage is available, calculate a visibly marked estimate using a pinned provider/model price record.

Useful passthrough extras require no new contract: fail-to-pass/pass-to-pass fractions, partial reward, environment/agent/verifier durations, steps, peak context, summarization count, LLM-call count, trajectory presence, retries, and exception details.

## Current-code disposition

| Current repository area | Disposition | Reason |
| --- | --- | --- |
| `src/model_benchmark/runtime/execution.py`, Functional V1 coordinator and scheduler | Archive only | Pier replaces the local Trial/container/verifier lifecycle. |
| Functional V1 manifests, declarations, Condition Locks, provision/preflight gates | Archive only | The accepted target is operator-selected task paths, not a fixed evidence protocol. |
| Credential Proxy and pricing-record machinery | Archive only | Dedicated local credentials plus native/estimated accounting satisfy the accepted scope. |
| Harbor-specific OMP/OpenCode/Hermes adapters | Reference behavior only; do not copy subclasses | New plugins target Pier’s pinned API directly. |
| Scenario packages | Archive only | DeepSWE catalog plus new Pier task directories replace the fixed four-Scenario suite. |
| Result Bundle, Run Record, sealing, proof, and readout modules | Archive only | Pier output plus `summary.json` is sufficient for fast diagnostics. |
| Prototype and research branches | Link from plan/issues | They are context, not target source. |
| Selected sealed Runs and reports | Copy byte-for-byte to `../model-benchmarking-archive/` | Keeps old evidence inspectable without contaminating the new repository. |

Nothing is deleted from old history. The final tag retains the inspector implementation. No current Python module is migrated into the fresh repository.

## Minimal implementation backlog

Implement in this order; only steps 3–5 may proceed in parallel after bootstrap.

1. **Pin Pier and bootstrap DeepSWE.** Create the locked Python project, `scripts/bootstrap`, the cache path, exact DeepSWE checkout verification, and license/NOTICE preservation required by Apache-2.0 ([DeepSWE license](https://github.com/datacurve-ai/deep-swe/blob/e016041a6ccf8da29906afc9a3f5a8df940a1f78/LICENSE), [Pier NOTICE](https://github.com/datacurve-ai/pier/blob/fefa7475a32bb05271abdea378e8083c83eb5c35/NOTICE)).
2. **Support external and local Scenario paths.** Accept canonical task directories only; validate required repository/commit and binary-verifier metadata before spend.
3. **Implement the OMP Pier agent.** Reproducible cached install, launch, patch/trajectory preservation, native token/cost parsing, and fixtures.
4. **Implement the Hermes Pier agent.** Same contract and fixtures, without a shared speculative adapter superclass.
5. **Qualify Pier’s OpenCode agent.** Prove its native token/cache/cost semantics; wrap it only if the built-in cannot satisfy the required record.
6. **Add the multi-Harness run command and summary.** Launch one Pier job per selected Harness with fixed tasks/route/model; validate required fields; write `summary.json`; return nonzero for setup, execution, verification, or accounting invalidity.
7. **Run the capped qualification.** One Scenario, OMP/OpenCode/Hermes, one Provider Route and exact model; inspect the three Pier outputs and viewer.
8. **Hard cut over.** Copy selected sealed Runs/reports to the local sibling archive, verify them with old code, update this repository’s README, create `functional-v1-archive`, stop old execution, and archive this GitHub repository.

## Acceptance checks

### Bootstrap and substrate

```sh
uv sync --frozen
scripts/bootstrap
uv run pier --version
```

Require Pier `0.3.0`, the exact DeepSWE commit, an unchanged second bootstrap, and no vendored catalog files.

### Deterministic adapter/summary checks

```sh
uv run python -m unittest discover -s tests -p 'test_*.py'
```

Fixtures must use captured native outputs for OMP, OpenCode, and Hermes and prove:

- exact version/install fingerprint;
- input/cache/output token semantics;
- billed cost or marked pinned-price estimate;
- missing accounting is rejected;
- binary outcome and errors are copied from Pier results;
- the summary never combines different Scenario sets, Provider Routes, or models.

### Capped live qualification

```sh
uv run coding-agent-benchmark run \
  --task .cache/deep-swe/tasks/abs-module-cache-flags \
  --harness omp --harness opencode --harness hermes \
  --provider-route openrouter \
  --model <exact-model> \
  --jobs-dir runs/qualification
uv run pier view runs/qualification --jobs
```

Use a dedicated capped benchmark credential. Pass only when:

- all three Harnesses ran the same Scenario against the same route/model;
- three Pier Trials completed without infrastructure error;
- each Trial has a 0/1 reward and valid required accounting;
- `summary.json` has exactly three comparable rows and links to the underlying results;
- the packaged viewer opens every job and Trial.

A model task failure (`reward: 0`) is a valid benchmark result. Infrastructure, verifier, or accounting invalidity fails qualification.

### Archive and retirement

```sh
uv run --frozen model-benchmark --home ../model-benchmarking-archive --json inspect <RUN_ID>
```

Run this from the old repository at the final code for every copied Run. Open the copied static dashboard, update the old README, create annotated tag `functional-v1-archive`, and only then archive the old GitHub repository. The sibling archive is intentionally local and uncompressed; machine-loss risk is accepted.

## Risks and explicit responses

| Risk | Response |
| --- | --- |
| DeepSWE task image is amd64-only on Apple Silicon | Docker emulation is accepted for local diagnostics; record platform. The prototype succeeded, but native Linux/amd64 remains preferable for comparable timing. |
| Cold image storage | The prototype added 2.76GB for one task image. Start with a deliberately small selected task set and let Pier/Docker caches work; add cache management only after storage is measured as a problem. |
| Packaged/source Pier mismatch | Lock packaged `datacurve-pier==0.3.0` with hashes. Do not install the Git source for operators because the prototype found no bundled frontend. |
| Nullable or inconsistent accounting | Native-output fixtures plus required-field validation; exclude accounting-invalid Trials. |
| Resume changes job-level finish time | Use Trial phase timestamps for runtime after resume; retain the job timestamp only as lifecycle metadata. |
| Direct sandbox credential exposure | Use a dedicated capped/restricted credential. Reintroduce a proxy only if a concrete threat model or provider limitation requires it. |
| Repository selection mistaken for arbitrary checkout | Fail before spend unless a selected path is a complete compatible Scenario with a verifier. |
| New adapter drift after Harness updates | Install fingerprints, captured fixtures, and one capped smoke per changed Harness version. |
| Local archive loss | Accepted simplicity tradeoff. The old Git history/tag survives, but local Run bytes require ordinary workstation backup if durability later matters. |
| Upstream licensing | Preserve Apache license/NOTICE obligations and review each evaluated repository/task’s upstream license before redistribution ([DeepSWE provenance](https://github.com/datacurve-ai/deep-swe/blob/e016041a6ccf8da29906afc9a3f5a8df940a1f78/PROVENANCE.md)). |

## Completion criterion

The replacement is ready when steps 1–7 pass and the new repository can produce one valid three-Harness `summary.json` from a clean checkout. The old system is retired only after the local evidence copy verifies. At that point `coding-agent-benchmarking` is the sole active framework, the old repository is tagged and archived, and no compatibility or migration backlog remains.
