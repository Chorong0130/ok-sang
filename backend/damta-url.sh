#!/usr/bin/env bash
# 담타 전용 터널의 공개 주소를 찾아 damta-tunnel-url.txt 에 저장하고 표준출력으로 보여 준다.
# (프론트엔드 index.html 의 PAGES_API_ORIGIN 한 줄과 같은 값)
set -u

ROOT="${DAMTA_ROOT:-$(cd "$(dirname "$0")" && pwd)}"
host=""

for _ in $(seq 1 15); do
    host="$(curl -sS -m 3 http://127.0.0.1:20243/quicktunnel 2>/dev/null \
        | sed -n 's/.*"hostname"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p')"
    [ -n "$host" ] && break
    sleep 2
done

if [ -z "$host" ] && [ -f "$ROOT/damta-tunnel.log" ]; then
    host="$(grep -oE '[a-z0-9-]+\.trycloudflare\.com' "$ROOT/damta-tunnel.log" 2>/dev/null | tail -n 1)"
fi

if [ -n "$host" ]; then
    echo "https://$host" > "$ROOT/damta-tunnel-url.txt"
    echo "https://$host"
else
    exit 1
fi
