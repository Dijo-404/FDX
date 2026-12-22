#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"
./tools/fetch_models.sh
./tools/verify_models.sh
image_tag="fdx-ml:test"
docker build -f face-processing/service/Dockerfile -t "$image_tag" .
docker run --rm --network none \
  --env PYTHONPATH=/app --env ML_WARMUP_ON_IMPORT=0 \
  --mount "type=bind,source=$repo_root/face-processing/models,target=/app/models,readonly" \
  --mount "type=bind,source=$repo_root/face-processing/service/tests,target=/checks,readonly" \
  "$image_tag" python /checks/smoke.py
