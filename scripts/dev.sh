#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -f .env ]]; then
  set -a
  . ./.env
  set +a
fi
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_demo
.venv/bin/python manage.py expire_orders --loop &
ticket_expiry_pid=$!
trap 'kill "$ticket_expiry_pid" 2>/dev/null || true' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
.venv/bin/python manage.py runserver "${BIND_ADDRESS:-127.0.0.1:8000}"
