#!/usr/bin/env bash
# Install Docker Engine when it is missing, start it, and give this user access.
set -euo pipefail

if [[ "$(uname -s)" != Linux ]]; then
  echo "Install and start Docker Desktop first: https://docs.docker.com/get-docker/" >&2
  exit 1
fi

as_root() {
  if [[ "$(id -u)" == 0 ]]; then "$@"; else sudo "$@"; fi
}

docker_path="$(command -v docker || true)"
if [[ -n "$docker_path" ]] && ! docker compose version >/dev/null 2>&1; then
  if [[ "$(readlink -f "$docker_path")" == /mnt/* ]]; then
    echo "Docker Desktop is installed, but not enabled for this distribution." >&2
    echo "Enable it under Settings > Resources > WSL integration, then run ./start.sh again." >&2
  else
    echo "Docker is installed without the Compose plugin: https://docs.docker.com/compose/install/linux/" >&2
  fi
  exit 1
fi

if [[ -z "$docker_path" ]]; then
  echo "Installing Docker Engine. You may be asked for your password."
  installer="$(mktemp)"
  trap 'rm -f "$installer"' EXIT
  curl --fail --silent --show-error --location --retry 3 --output "$installer" https://get.docker.com
  as_root sh "$installer"
fi

if ! as_root docker info >/dev/null 2>&1; then
  echo "Starting Docker..."
  if [[ -d /run/systemd/system ]]; then
    as_root systemctl enable --now docker
  else
    as_root service docker start
  fi
  for _ in {1..30}; do
    if as_root docker info >/dev/null 2>&1; then
      break
    fi
    sleep 1
  done
  as_root docker info >/dev/null
fi

if ! docker info >/dev/null 2>&1; then
  echo "Giving $(id -un) access to Docker. Members of the docker group have root-level access to this machine."
  echo "Open a new terminal before running other docker commands or ./stop.sh."
  as_root usermod -aG docker "$(id -un)"
fi
