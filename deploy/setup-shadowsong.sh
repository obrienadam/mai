#!/usr/bin/env bash
set -euo pipefail

# One-time nginx + standalone Certbot SSL setup for mai.feralas.net on shadowsong.
# Does NOT modify existing feralas.net, cenarius.feralas.net, or starfall.feralas.net certs.
#
# Run on shadowsong after copying deploy/nginx/shadowsong-* into the current directory:
#   sudo ./setup-shadowsong.sh

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run with sudo: sudo $0" >&2
  exit 1
fi

RATELIMIT_SRC="${SCRIPT_DIR}/shadowsong-mai-ratelimit.conf"
VHOST_SRC="${SCRIPT_DIR}/shadowsong-mai.feralas.net.conf"

if [[ ! -f "${RATELIMIT_SRC}" || ! -f "${VHOST_SRC}" ]]; then
  echo "ERROR: Expected shadowsong-mai-ratelimit.conf and shadowsong-mai.feralas.net.conf in ${SCRIPT_DIR}" >&2
  exit 1
fi

echo "==> Installing rate-limit zone config (/etc/nginx/conf.d/mai-ratelimit.conf)..."
install -m 0644 "${RATELIMIT_SRC}" /etc/nginx/conf.d/mai-ratelimit.conf

echo "==> Installing mai.feralas.net vhost..."
install -m 0644 "${VHOST_SRC}" /etc/nginx/sites-available/mai.feralas.net.conf
ln -sfn /etc/nginx/sites-available/mai.feralas.net.conf /etc/nginx/sites-enabled/mai.feralas.net.conf

echo "==> Testing and reloading nginx..."
nginx -t
systemctl reload nginx

echo "==> Requesting standalone Let's Encrypt cert for mai.feralas.net..."
certbot --nginx -d mai.feralas.net --cert-name mai.feralas.net --redirect

echo "==> Verifying nginx config and all certificates..."
nginx -t
certbot certificates
curl -fsS https://mai.feralas.net/health && echo ""
echo "Done! https://mai.feralas.net is live."
