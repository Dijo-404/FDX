#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON:-python}"
image_tag="${FDX_WEB_IMAGE:-fdx-web:test}"
command -v docker >/dev/null
command -v "$python_bin" >/dev/null
if [[ -z "${FDX_WEB_IMAGE:-}" ]]; then
  docker build --file "$repo_root/webapp/Dockerfile" --tag "$image_tag" "$repo_root"
elif ! docker image inspect "$image_tag" >/dev/null 2>&1; then
  echo "FDX_WEB_IMAGE must name an available image." >&2
  exit 1
fi

test_directory="$(mktemp -d "${TMPDIR:-/tmp}/fdx-proxy-test.XXXXXXXX")"
test_id="${test_directory##*/}"
network_name="$test_id"
api_container="$test_id-api"
proxy_container="$test_id-proxy"
invalid_container="$test_id-invalid"
cleanup() {
  docker rm -f "$proxy_container" "$api_container" "$invalid_container" >/dev/null 2>&1 || true
  docker network rm "$network_name" >/dev/null 2>&1 || true
  rm -rf -- "$test_directory"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

cat >"$test_directory/api.conf" <<'NGINX'
server {
    listen 8000;
    location / {
        default_type application/json;
        return 200 '{"real_ip":"$http_x_real_ip","forwarded_for":"$http_x_forwarded_for","forwarded_proto":"$http_x_forwarded_proto","forwarded":"$http_forwarded"}';
    }
}
NGINX

docker network create "$network_name" >/dev/null
trusted_subnet="$(docker network inspect --format '{{(index .IPAM.Config 0).Subnet}}' "$network_name")"
docker run --detach --name "$api_container" --network "$network_name" --network-alias api \
  --mount "type=bind,source=$test_directory/api.conf,target=/etc/nginx/conf.d/default.conf,readonly" \
  --entrypoint nginx "$image_tag" -g 'daemon off;' >/dev/null

check_proxy() {
  local mode="$1"
  local trusted_cidrs="$2"
  docker run --detach --name "$proxy_container" --network "$network_name" \
    --publish 127.0.0.1::80 --env "TRUSTED_PROXY_CIDRS=$trusted_cidrs" \
    "$image_tag" >/dev/null
  local address
  address="$(docker port "$proxy_container" 80/tcp)"
  if ! "$python_bin" - "$address" "$mode" <<'PY'
import json
import sys
import time
import urllib.error
import urllib.request

address, mode = sys.argv[1:]
base = f"http://{address}"


def request(path, headers=None):
    req = urllib.request.Request(base + path, headers=headers or {})
    with urllib.request.urlopen(req, timeout=2) as response:
        return json.load(response)


deadline = time.monotonic() + 20
while True:
    try:
        baseline = request("/api/proxy-test")
        break
    except (urllib.error.URLError, TimeoutError):
        if time.monotonic() >= deadline:
            raise
        time.sleep(0.2)

assert baseline["real_ip"], baseline
assert baseline["forwarded_for"] == baseline["real_ip"], baseline
assert baseline["forwarded_proto"] == "http", baseline
assert baseline["forwarded"] == "", baseline

headers = {
    "X-Real-IP": "192.0.2.99",
    "X-Forwarded-For": "198.51.100.7, 203.0.113.23",
    "X-Forwarded-Proto": "https",
    "Forwarded": "for=192.0.2.55;proto=https",
}
for path in (
    "/api/proxy-test",
    "/api/auth/login",
    "/api/v2/auth/login",
    "/api/v2/events/event/upload-batches/batch/objects/photo",
    "/health/ready",
    "/metrics",
):
    result = request(path, headers)
    expected_ip = "203.0.113.23" if mode == "trusted" else baseline["real_ip"]
    expected_proto = "https" if mode == "trusted" else "http"
    assert result == {
        "real_ip": expected_ip,
        "forwarded_for": expected_ip,
        "forwarded_proto": expected_proto,
        "forwarded": "",
    }, (mode, path, result)

malformed_proto = request("/api/proxy-test", {**headers, "X-Forwarded-Proto": "https,http"})
assert malformed_proto["forwarded_proto"] == "http", malformed_proto
print(f"Proxy integration passed: {mode} client IP and protocol handling across all API routes")
PY
  then
    docker logs "$proxy_container" >&2
    return 1
  fi
  docker rm -f "$proxy_container" >/dev/null
}

check_proxy untrusted ""
check_proxy trusted "$trusted_subnet"

for invalid_cidrs in '127.0.0.1/32;return 200;' '127.0.0.1/32 include /tmp/injected.conf'; do
  if docker run --name "$invalid_container" --network "$network_name" \
    --env "TRUSTED_PROXY_CIDRS=$invalid_cidrs" "$image_tag" nginx -t \
    >"$test_directory/invalid.log" 2>&1; then
    cat "$test_directory/invalid.log" >&2
    echo 'Invalid TRUSTED_PROXY_CIDRS was accepted' >&2
    exit 1
  fi
  docker rm -f "$invalid_container" >/dev/null
done
echo 'Proxy integration passed: invalid trusted proxy configuration rejected'
