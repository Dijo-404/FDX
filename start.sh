#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$repo_root"

if ! docker compose version >/dev/null 2>&1; then
  echo "Install Docker with the Compose plugin first: https://docs.docker.com/get-docker/" >&2
  echo "On Windows, also enable this distribution in Docker Desktop under Settings > Resources > WSL integration." >&2
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "Docker is not running, or this user cannot access it." >&2
  echo "On Windows, start Docker Desktop and enable this distribution under Settings > Resources > WSL integration." >&2
  exit 1
fi
if [[ ! -f .env ]] && docker volume inspect fdx_postgres_data >/dev/null 2>&1; then
  echo "FDX data from an earlier install exists, but its .env is missing, so new passwords would not match." >&2
  echo "Copy the earlier .env here. To delete that data and start over instead, run:" >&2
  echo "  docker compose --env-file .env.example -p fdx down --volumes" >&2
  exit 1
fi

./tools/setup_env.sh
./tools/fetch_models.sh

docker compose --env-file .env -f compose.local.yml up --build -d
docker compose --env-file .env -f compose.local.yml ps
web_address="$(docker compose --env-file .env -f compose.local.yml port web 80)"
echo "FDX is available at http://$web_address"
echo "Sign in with FDX_SUPER_ADMIN_EMAIL and FDX_SUPER_ADMIN_PASSWORD from .env."
if grep -q '^RESEND_API_KEY=.' .env; then
  echo "A Resend API key is set in .env."
else
  echo "Email stays in the in-app outbox. To send real email, set RESEND_API_KEY in .env and run ./start.sh again."
fi
