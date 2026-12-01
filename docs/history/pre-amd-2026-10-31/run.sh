#!/usr/bin/env bash
# Start Alan locally: builds the UI if needed, then serves API + UI on http://${HOST:-127.0.0.1}:${PORT:-8100}
set -euo pipefail
cd "$(dirname "$0")"

[ -f .env ] || cp .env.example .env

# ── bind address (roadmap B6) ─────────────────────────────────────────────
# Loopback only unless ALAN_ALLOW_REMOTE=true; never a non-loopback address with
# auth disabled. Values from .env count too (the app re-checks at startup via
# ALAN_BIND_HOST, see backend/alan/main.py:check_bind_safety).
env_value() { # $1 = name: the environment wins, else the last NAME=value in .env
  local v="${!1:-}"
  if [ -z "$v" ] && [ -f .env ]; then
    v="$(grep -E "^[[:space:]]*$1=" .env | tail -n 1 | cut -d= -f2- | tr -d "\"'" | xargs || true)"
  fi
  printf '%s' "$v"
}
is_true() { case "$(printf '%s' "${1:-}" | tr '[:upper:]' '[:lower:]')" in 1|true|yes|on) return 0;; *) return 1;; esac; }

HOST="${HOST:-127.0.0.1}"
case "$HOST" in
  127.*|localhost|::1|"[::1]") LOOPBACK=1 ;;
  *) LOOPBACK=0 ;;
esac
if [ "$LOOPBACK" = "0" ]; then
  AUTH_DISABLED="$(env_value ALAN_AUTH_DISABLED)"
  if [ -z "$AUTH_DISABLED" ] || is_true "$AUTH_DISABLED"; then
    echo "✗ Refusing to listen on $HOST with auth disabled. Set ALAN_AUTH_DISABLED=false (and JWT_SECRET, then run backend/scripts/create_admin.py) or use HOST=127.0.0.1." >&2
    exit 1
  fi
  if ! is_true "$(env_value ALAN_ALLOW_REMOTE)"; then
    echo "✗ Refusing to listen on non-loopback address $HOST. Set ALAN_ALLOW_REMOTE=true to expose Alan beyond this machine." >&2
    exit 1
  fi
fi
export ALAN_BIND_HOST="$HOST"
[ "${ALAN_RUN_CHECK_ONLY:-0}" = "1" ] && { echo "bind ok: $HOST"; exit 0; }

if [ ! -d .venv ]; then
  uv venv .venv --python 3.13 2>/dev/null || python3 -m venv .venv
fi
if command -v uv >/dev/null; then uv pip install -q --python .venv/bin/python -e ".[dev]"; else .venv/bin/pip install -q -e ".[dev]"; fi

if [ ! -d frontend/dist ] || [ "${REBUILD_UI:-0}" = "1" ]; then
  (cd frontend && npm install --silent && npm run build)
fi

if ! curl -sf "${ALAN_LLM_BASE_URL:-http://localhost:11434/v1}/models" >/dev/null; then
  echo "⚠  Local LLM not reachable at ${ALAN_LLM_BASE_URL:-http://localhost:11434/v1} — start it with: ollama serve"
fi

cd backend
exec ../.venv/bin/uvicorn alan.main:app --host "$HOST" --port "${PORT:-8100}" ${RELOAD:+--reload}
