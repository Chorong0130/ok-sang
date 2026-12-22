#!/usr/bin/env bash
# 온라인 담타 — 프로세스 보장 스크립트 (sudo 불필요)
#  1) damta_server.py (127.0.0.1:8789) 이 없으면 띄운다
#  2) 이 포트(8789) 전용 cloudflared quick tunnel 이 없으면 띄운다
# crontab(@reboot + 매분 가드)에서 호출된다. 다른 서비스는 건드리지 않는다.
set -u

ROOT="${DAMTA_ROOT:-$(cd "$(dirname "$0")" && pwd)}"
PY="${DAMTA_PYTHON:-$(command -v python3 || echo /usr/bin/python3)}"
CFD="${DAMTA_CLOUDFLARED:-$(command -v cloudflared || echo /usr/local/bin/cloudflared)}"
cd "$ROOT" || exit 1
mkdir -p "$ROOT/data"

if ! pgrep -f "[p]ython3 -u damta_server.py" >/dev/null 2>&1; then
    setsid nohup "$PY" -u damta_server.py >> "$ROOT/damta-server.log" 2>&1 < /dev/null &
fi

if ! pgrep -f "[c]loudflared tunnel --url http://127.0.0.1:8789" >/dev/null 2>&1; then
    setsid nohup "$CFD" tunnel --url http://127.0.0.1:8789 \
        --logfile "$ROOT/damta-tunnel.log" --loglevel info --metrics 127.0.0.1:20243 \
        >> "$ROOT/damta-cloudflared.log" 2>&1 < /dev/null &
fi
