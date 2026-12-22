#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

if ! command -v openssl >/dev/null 2>&1; then
  echo "OpenSSL is required to generate local development secrets." >&2
  exit 1
fi

if [[ ! -f .env ]]; then
  (umask 077 && cp .env.example .env)
  echo "Created .env with generated local credentials. Keep this file private."
fi

# Add settings introduced since this .env was created, without changing existing values.
if [[ -n "$(tail -c 1 .env)" ]]; then
  echo >> .env
fi
while IFS= read -r line; do
  if [[ "$line" =~ ^[A-Z0-9_]+= ]] && ! grep -q "^${BASH_REMATCH[0]}" .env; then
    printf '%s\n' "$line" >> .env
    echo "Added ${BASH_REMATCH[0]%=} to .env."
  fi
done < .env.example

fill_secret() {
  sed -i "s/^$1=\$/$1=$2$(openssl rand -hex "$3")/" .env
}
fill_secret POSTGRES_PASSWORD "" 24
fill_secret JWT_SECRET "" 48
fill_secret FDX_SUPER_ADMIN_PASSWORD "Fdx-" 20
fill_secret FDX_VERIFICATION_PASSWORD "FdxVerify-" 20
fill_secret EMAIL_WEBHOOK_SECRET "" 48
