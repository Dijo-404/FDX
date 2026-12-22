#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root/face-processing/models"

base_url="https://huggingface.co/Dijo-404/fdx-face-models/resolve/8182e87103fbafdfb0517bf2b131fbf07ed76d1c"

fetch() {
  local target="$1" file partial expected
  file="$(basename "$target")"
  partial="$(dirname "$target")/partial-$file"
  if [[ -f "$target" ]]; then
    return
  fi
  expected="$(awk -v path="face-processing/models/$target" '$2 == path { print $1 }' MANIFEST.sha256)"
  echo "Downloading $file..."
  if ! curl --fail --silent --show-error --location --retry 3 --output "$partial" "$base_url/$file"; then
    rm -f "$partial"
    echo "Could not download $file." >&2
    return 1
  fi
  if ! echo "$expected  $partial" | sha256sum --check --status; then
    rm -f "$partial"
    echo "Checksum mismatch for $file; the download was discarded." >&2
    return 1
  fi
  # The inference container reads the models as another user.
  chmod 0644 "$partial"
  mv "$partial" "$target"
}

fetch detection/retinaface.onnx &
detector=$!
fetch recognition/adaface.onnx &
recognizer=$!
status=0
wait "$detector" || status=1
wait "$recognizer" || status=1
exit "$status"
