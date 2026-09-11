#!/bin/sh
set -efu

proxy_config=/etc/nginx/conf.d/00-fdx-proxy-trust.conf
proxy_cidrs=$(printf '%s' "${TRUSTED_PROXY_CIDRS:-}" | tr ',' ' ')

for proxy_cidr in $proxy_cidrs; do
  case "$proxy_cidr" in
    *[!0-9a-fA-F:./]*)
      echo "TRUSTED_PROXY_CIDRS must contain only IP addresses or CIDRs." >&2
      exit 1
      ;;
  esac
done

{
  printf '%s\n' 'real_ip_header X-Forwarded-For;' 'real_ip_recursive off;'
  for proxy_cidr in $proxy_cidrs; do
    printf 'set_real_ip_from %s;\n' "$proxy_cidr"
  done
  printf '%s\n' "geo \$realip_remote_addr \$fdx_trusted_proxy {" '    default 0;'
  for proxy_cidr in $proxy_cidrs; do
    printf '    %s 1;\n' "$proxy_cidr"
  done
  printf '%s\n' '}'
} > "$proxy_config"
