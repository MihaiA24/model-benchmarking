#!/usr/bin/env bash
set -uo pipefail

readonly PIER_REF=fefa7475a32bb05271abdea378e8083c83eb5c35
readonly DEEPSWE_REF=e016041a6ccf8da29906afc9a3f5a8df940a1f78
readonly TASK_NAME=abs-module-cache-flags
readonly CACHE_ROOT=${TMPDIR:-/tmp}/model-benchmarking-deepswe-prototype
readonly DEEPSWE=$CACHE_ROOT/deep-swe
readonly JOBS=$CACHE_ROOT/jobs
readonly JOB_NAME=local-nop-$(date -u +%Y%m%dT%H%M%SZ)
readonly JOB=$JOBS/$JOB_NAME
readonly LOG=$CACHE_ROOT/$JOB_NAME.log

mkdir -p "$CACHE_ROOT" "$JOBS"
if [[ ! -d $DEEPSWE/.git ]]; then
  git clone --filter=blob:none https://github.com/datacurve-ai/deep-swe.git "$DEEPSWE"
fi
git -C "$DEEPSWE" fetch --depth=1 origin "$DEEPSWE_REF"
git -C "$DEEPSWE" checkout --detach "$DEEPSWE_REF"

printf 'host=%s/%s\n' "$(uname -s)" "$(uname -m)"
printf 'docker=%s/%s\n' "$(docker info --format '{{.OSType}}')" "$(docker info --format '{{.Architecture}}')"
printf 'pier_ref=%s\ndeepswe_ref=%s\ntask=%s\njob=%s\n' "$PIER_REF" "$DEEPSWE_REF" "$TASK_NAME" "$JOB"
printf '%s\n' '--- docker disk before ---'
docker system df

set +e
{
  /usr/bin/time -p uvx --from "git+https://github.com/datacurve-ai/pier.git@$PIER_REF" pier run \
    --path "$DEEPSWE/tasks/$TASK_NAME" \
    --agent nop \
    --job-name "$JOB_NAME" \
    --jobs-dir "$JOBS" \
    --n-concurrent 1 \
    --yes
} 2>&1 | tee "$LOG"
status=${PIPESTATUS[0]}
set -e

printf '%s\n' '--- docker disk after ---'
docker system df
docker image inspect \
  public.ecr.aws/d3j8x8q7/swe-bench-202605:kh75679ajj3b8dtd7se3h7z0a1833y6r-v1.1 \
  --format 'task_image={{.Os}}/{{.Architecture}} size={{.Size}}' 2>/dev/null || true
printf 'status=%s\njob=%s\nlog=%s\n' "$status" "$JOB" "$LOG"
exit "$status"
