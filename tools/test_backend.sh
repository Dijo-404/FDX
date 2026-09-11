#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"
python_bin="${PYTHON:-python}"
command -v docker >/dev/null
"$python_bin" -c 'import alembic, pytest, psycopg'

test_directory="$(mktemp -d "${TMPDIR:-/tmp}/fdx-tests.XXXXXXXX")"
container_name="fdx-tests-$("$python_bin" -c 'import secrets; print(secrets.token_hex(8))')"
cleanup() {
  docker rm -f "$container_name" >/dev/null 2>&1 || true
  rm -rf -- "$test_directory"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

export POSTGRES_PASSWORD
POSTGRES_PASSWORD="$("$python_bin" -c 'import secrets; print(secrets.token_hex(24))')"
docker run --detach --rm --name "$container_name" \
  --publish 127.0.0.1::5432 \
  --env POSTGRES_DB=fdx_tests --env POSTGRES_USER=fdx --env POSTGRES_PASSWORD \
  pgvector/pgvector:0.8.6-pg17 >/dev/null

ready=false
for _ in {1..60}; do
  if docker exec "$container_name" pg_isready -h 127.0.0.1 -U fdx -d fdx_tests >/dev/null 2>&1; then
    ready=true
    break
  fi
  sleep 1
done
if [[ "$ready" != true ]]; then
  docker logs "$container_name" >&2
  exit 1
fi

database_address="$(docker port "$container_name" 5432/tcp)"
export DATABASE_URL="postgresql+psycopg://fdx:${POSTGRES_PASSWORD}@${database_address}/fdx_tests"
unset POSTGRES_PASSWORD
export JWT_SECRET FDX_SUPER_ADMIN_PASSWORD EMAIL_WEBHOOK_SECRET
JWT_SECRET="$("$python_bin" -c 'import secrets; print(secrets.token_hex(48))')"
FDX_SUPER_ADMIN_PASSWORD="$("$python_bin" -c 'import secrets; print("FdxTest-" + secrets.token_hex(24))')"
EMAIL_WEBHOOK_SECRET="$("$python_bin" -c 'import secrets; print(secrets.token_hex(48))')"
export FDX_ENVIRONMENT=test
export PYTHONPATH="$repo_root/backend"
export STORAGE_BACKEND=local STORAGE_ROOT="$test_directory/storage"
export EMAIL_PROVIDER=outbox RETENTION_SCHEDULER_ENABLED=false
export REDIS_URL=redis://127.0.0.1:1/0 KAFKA_BOOTSTRAP_SERVERS=127.0.0.1:1
export ML_SERVICE_URL=http://127.0.0.1:1 FRONTEND_URL=http://127.0.0.1:8080

"$python_bin" -m alembic -c backend/alembic.ini upgrade head
"$python_bin" -m alembic -c backend/alembic.ini check
"$python_bin" -m pytest -q backend/tests "$@"
