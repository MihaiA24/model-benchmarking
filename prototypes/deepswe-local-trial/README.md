# DeepSWE local trial prototype

Issue: [#134](https://github.com/MihaiA24/model-benchmarking/issues/134)

## Question

Can the current Apple Silicon workstation run one pinned DeepSWE task through Pier's local setup, no-spend agent lifecycle, artifact handoff, separate verification, persisted results, resume, and viewer flow quickly enough for the replacement plan?

## Run

```bash
./prototypes/deepswe-local-trial/run.sh
```

The script pins:

- DeepSWE: [`e016041a6ccf8da29906afc9a3f5a8df940a1f78`](https://github.com/datacurve-ai/deep-swe/tree/e016041a6ccf8da29906afc9a3f5a8df940a1f78)
- Pier: [`fefa7475a32bb05271abdea378e8083c83eb5c35`](https://github.com/datacurve-ai/pier/tree/fefa7475a32bb05271abdea378e8083c83eb5c35), version 0.3.0
- Task: [`abs-module-cache-flags`](https://github.com/datacurve-ai/deep-swe/tree/e016041a6ccf8da29906afc9a3f5a8df940a1f78/tasks/abs-module-cache-flags)
- Agent: Pier's `nop`; no model or provider credentials

## Observed result

Run on 2026-08-01 from Darwin/arm64 with Docker Desktop linux/aarch64:

| Check | Result |
| --- | --- |
| Pier job | 1/1 trial completed; 0 errors |
| Trial wall time | 2m 47s in Pier; 170.60s around `pier run` |
| Environment setup | 36.31s |
| Agent setup and execution | <1ms with `nop` |
| Artifact handoff | `model.patch` captured successfully; empty as expected |
| Separate verifier | 120.18s; pristine tests 3/3; target tests 0/20; reward 0 as expected |
| Provider use | None; model, tokens, and cost are null |
| Result record | Job and trial JSON, logs, verifier reports, reward, and artifact manifest persisted |
| Resume | Completed job reopened in 3.90s without rerunning the trial |
| Viewer | Exact PyPI `datacurve-pier==0.3.0` rendered the job, task, and trial detail |
| Task image | linux/amd64, 2,760,595,023 bytes; ran through Docker emulation |
| Cold image delta | Docker images grew from 15.48GB to 18.24GB: +2.76GB |

Resume preserves the completed trial but rewrites the job's `finished_at`; the viewer's job duration changed from 2m 47s to 3m 49s. Trial timestamps remain the reliable runtime source.

Installing Pier 0.3.0 directly from the pinned Git commit runs jobs and serves the viewer API, but its source distribution does not contain the built viewer frontend. The exact PyPI 0.3.0 package contains it:

```bash
uvx --from 'datacurve-pier==0.3.0' pier view "$TMPDIR/model-benchmarking-deepswe-prototype/jobs" --jobs
```

## Verdict

**Yes.** The current workstation completed the full no-spend Pier lifecycle in under three minutes. Reuse Pier's runner, environment, artifact, verifier, result, resume, and viewer path rather than rebuilding them.

Plan around three observed constraints:

1. DeepSWE's tested image is amd64-only; Apple Silicon depends on Docker emulation.
2. A single cold task image added 2.76GB, so task selection and cache storage matter locally.
3. Pin the packaged Pier release for the viewer; pinning the Git source alone yields an API-only viewer.

This prototype does not validate a paid model, custom Harness plugin, or accounting fields; those remain behind the previously chosen capped live-smoke qualification gate.
