#!/usr/bin/env bash
# Run the real backend for the app's live end-to-end test, and stop/start it on request
# so the test can check automatic reconnection. Control file: write stop | start | quit.
#   STUDIO_DATABASE_URL=... STUDIO_REDIS_URL=... scripts/live_backend.sh /tmp/live_ctl 8765
set -euo pipefail
CTL=${1:-/tmp/live_ctl}
PORT=${2:-8765}
cd "$(dirname "$0")/../backend"
export STUDIO_JWT_SECRET=${STUDIO_JWT_SECRET:-live-test-$(openssl rand -hex 24)}
export STUDIO_ENCRYPTION_KEY=${STUDIO_ENCRYPTION_KEY:-$(python3 -c "import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())")}
export STUDIO_EXECUTION_INLINE=true
uv run alembic upgrade head
PID=
start() {
  uv run uvicorn app.main:app --host 127.0.0.1 --port "$PORT" &
  PID=$!
  for _ in $(seq 100); do curl -sf "http://127.0.0.1:$PORT/api/v1/admin/health" >/dev/null && return; sleep 0.2; done
  echo "backend did not start" >&2; exit 1
}
start
echo ready > "$CTL"
while true; do
  case "$(cat "$CTL")" in
    stop) kill "$PID"; wait "$PID" || true; echo stopped > "$CTL" ;;
    start) start; echo started > "$CTL" ;;
    quit) kill "$PID"; exit 0 ;;
  esac
  sleep 0.2
done
