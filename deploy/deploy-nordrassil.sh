#!/usr/bin/env bash
set -euo pipefail

# Idempotent production deploy script for Mai (web API) on nordrassil.
# Usage: sudo ./deploy/deploy-nordrassil.sh

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROD_DIR="/opt/mai-translator"
SERVICE_USER="mai"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run with sudo: sudo $0" >&2
  exit 1
fi

echo "==> Ensuring system user '${SERVICE_USER}' exists..."
if ! id -u "${SERVICE_USER}" >/dev/null 2>&1; then
  useradd --system --no-create-home --shell /usr/sbin/nologin "${SERVICE_USER}"
fi

echo "==> Syncing application files to ${PROD_DIR}..."
install -d -m 0755 "${PROD_DIR}"
rm -rf "${PROD_DIR}/app"
cp -a "${REPO_DIR}/app" "${PROD_DIR}/app"
install -m 0644 "${REPO_DIR}/requirements.txt" "${PROD_DIR}/requirements.txt"

if [[ ! -f "${PROD_DIR}/.env" ]]; then
  if [[ -f "${REPO_DIR}/.env" ]]; then
    echo "==> Copying initial .env to ${PROD_DIR}/.env (chmod 600)..."
    install -m 0600 "${REPO_DIR}/.env" "${PROD_DIR}/.env"
  else
    echo "ERROR: ${PROD_DIR}/.env does not exist and ${REPO_DIR}/.env was not found." >&2
    exit 1
  fi
fi

echo "==> Updating Python virtualenv in ${PROD_DIR}/.venv..."
if [[ ! -d "${PROD_DIR}/.venv" ]]; then
  python3 -m venv "${PROD_DIR}/.venv"
fi
"${PROD_DIR}/.venv/bin/pip" install --quiet --upgrade pip
"${PROD_DIR}/.venv/bin/pip" install --quiet -r "${PROD_DIR}/requirements.txt"

chown -R "${SERVICE_USER}:${SERVICE_USER}" "${PROD_DIR}"
chmod 0600 "${PROD_DIR}/.env"

echo "==> Installing and enabling mai.service (auto-starts on boot, port 127.0.0.1:8010)..."
install -m 0644 "${REPO_DIR}/mai.service" /etc/systemd/system/mai.service
systemctl daemon-reload
systemctl enable mai.service
systemctl restart mai.service

echo "==> Installing nordrassil nginx vhost (mai.grove + mai.feralas.net)..."
install -m 0644 "${REPO_DIR}/deploy/nginx/nordrassil-mai.conf" /etc/nginx/sites-available/mai.conf
ln -sfn /etc/nginx/sites-available/mai.conf /etc/nginx/sites-enabled/mai.conf
nginx -t
systemctl reload nginx

echo "==> Verifying service health..."
for _ in {1..15}; do
  if curl -fsS http://127.0.0.1:8010/health >/dev/null; then
    break
  fi
  sleep 0.5
done
curl -fsS http://127.0.0.1:8010/health && echo ""
curl -fsS -H "Host: mai.feralas.net" http://127.0.0.1/health && echo ""
echo "Done! mai.service is enabled and running on 127.0.0.1:8010."
