#!/usr/bin/env python3
"""
온라인 담타 — 옥상 라운지 + 비대면 담배 타이머 전용 경량 서버 (127.0.0.1:8789)

이 프로세스는 「온라인 담타」 전용 격리 서버다. 표준 라이브러리만 사용하며
다른 서비스와 포트·상태를 공유하지 않는다.

  - GET  /api/damta/state?session=<sid>   → 옥상 인원·태우는 중 인원·5분 미만 메시지·내 상태
                                            (ETag / If-None-Match 로 변경 없으면 304)
  - POST /api/damta/heartbeat             → {session, smoking, endsAt?} 접속·타이머 하트비트
  - POST /api/damta/smoke/start           → {session, durationSec: 180 | 300}
  - POST /api/damta/smoke/stop            → {session}
  - POST /api/damta/message               → {session, text<=80} 3초 쿨다운, 5분 뒤 자동 삭제
  - POST /api/damta/feedback              → {session, text<=500} 익명 제보 (data/damta_feedback.json)
  - OPTIONS                               → CORS 사전 요청 204

그 밖의 모든 경로(/api/status, /api/dash, /api/shell, / 등)는 404로 막는다.
세션·메시지는 메모리에만 있고, IP 주소는 기록하지도 응답하지도 않는다.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HOST = "127.0.0.1"
PORT = int(os.environ.get("DAMTA_PORT", "8789"))

ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DAMTA_DATA_DIR", str(ROOT / "data")))
FEEDBACK_FILE = DATA_DIR / "damta_feedback.json"

# ── 동작 상수 (프론트엔드 index.html과 같은 값 유지) ──────────────────────────
HEARTBEAT_TTL_SEC = 25.0      # 마지막 하트비트가 이보다 오래되면 옥상 인원에서 제외
SESSION_IDLE_SEC = 900.0      # 이 시간 동안 조용한 세션은 메모리에서 정리
MESSAGE_TTL_SEC = 300.0       # 메시지는 서버 기준 5분 뒤 자동 삭제
MAX_TEXT_LEN = 80             # 라운지 한 줄 최대 길이(유니코드 문자 기준)
MAX_MESSAGES = 60             # 동시에 살아 있는 메시지 상한
MESSAGE_COOLDOWN_SEC = 3.0    # 같은 세션 연속 전송 쿨다운
ALLOWED_DURATIONS = (180, 300)
MAX_SMOKE_MS = max(ALLOWED_DURATIONS) * 1000
FEEDBACK_MAX_LEN = 500
FEEDBACK_COOLDOWN_SEC = 15.0
MAX_FEEDBACK = 500
MAX_BODY_BYTES = 8 * 1024

SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

# CORS — Cloudflare Pages(ok-sang.pages.dev)와 그 미리보기 주소, 로컬 미리보기만 허용.
# DAMTA_ALLOWED_ORIGINS 환경변수에 쉼표로 구분된 주소나 '*'를 넣어 확장할 수 있다.
ALLOWED_PAGES_DOMAIN = "ok-sang.pages.dev"
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def _now() -> float:
    """현재 시각(에포크 초). 테스트에서 갈아끼울 수 있도록 함수로 분리."""
    return time.time()


def _clean_text(raw, max_len):
    """입력 문자열을 정리한다. HTML은 해석·변환하지 않고 그대로 보관하며,
    클라이언트가 textContent로만 출력한다."""
    if not isinstance(raw, str):
        return None, "invalid"
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(ch for ch in text if ch == "\n" or (ord(ch) >= 32 and ord(ch) != 127))
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    text = text.strip()
    if not text:
        return None, "empty"
    if len(text) > max_len:
        return None, "too_long"
    return text, None


def _origin_allowed(origin: str) -> bool:
    if not origin:
        return False
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    if parts.scheme not in ("http", "https"):
        return False
    host = (parts.hostname or "").lower()
    if host in LOCAL_HOSTS:
        return True
    extra = [o.strip().rstrip("/") for o in os.environ.get("DAMTA_ALLOWED_ORIGINS", "").split(",") if o.strip()]
    if "*" in extra:
        return True
    if origin.rstrip("/") in extra:
        return True
    if parts.scheme == "https" and (host == ALLOWED_PAGES_DOMAIN or host.endswith("." + ALLOWED_PAGES_DOMAIN)):
        return True
    return False


# ── 메모리 상태 ───────────────────────────────────────────────────────────────
LOCK = threading.RLock()
SESSIONS = {}   # sid -> {last_seen, nick, smoke: {endsAt, durationSec} | None, last_message_at, last_feedback_at}
MESSAGES = []   # [{id, sid, nick, text, createdAt, expiresAt}]
FEEDBACK = []   # [{id, createdAt, text}]
_FEEDBACK_LOADED = False


def _load_feedback_locked():
    global _FEEDBACK_LOADED
    if _FEEDBACK_LOADED:
        return
    _FEEDBACK_LOADED = True
    try:
        if FEEDBACK_FILE.exists():
            data = json.loads(FEEDBACK_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                FEEDBACK[:] = [x for x in data if isinstance(x, dict)]
    except Exception:
        pass


def _save_feedback_locked():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = FEEDBACK_FILE.with_name(FEEDBACK_FILE.name + ".tmp")
    tmp.write_text(json.dumps(FEEDBACK, ensure_ascii=False, indent=1), encoding="utf-8")
    for p in (tmp, FEEDBACK_FILE):
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
    os.replace(tmp, FEEDBACK_FILE)


def _nick_taken_locked(nick, now_s):
    for s in SESSIONS.values():
        if s["nick"] == nick and now_s - s["last_seen"] <= SESSION_IDLE_SEC:
            return True
    return False


def _new_nick_locked(now_s):
    for _ in range(50):
        nick = "옥상 #%04d" % (secrets.randbelow(9000) + 1000)
        if not _nick_taken_locked(nick, now_s):
            return nick
    return "옥상 #%04d" % (secrets.randbelow(9000) + 1000)


def _new_session_locked(now_s):
    return {
        "last_seen": 0.0,
        "nick": _new_nick_locked(now_s),
        "smoke": None,
        "last_message_at": -1e9,
        "last_feedback_at": -1e9,
    }


def _touch_session_locked(sid, now_s):
    sess = SESSIONS.get(sid)
    if sess is None:
        sess = _new_session_locked(now_s)
        SESSIONS[sid] = sess
    sess["last_seen"] = now_s
    return sess


def _prune_locked(now_s):
    now_ms = int(now_s * 1000)
    if MESSAGES:
        MESSAGES[:] = [m for m in MESSAGES if m["expiresAt"] > now_ms]
    stale = []
    for sid, s in SESSIONS.items():
        if s["smoke"] and s["smoke"]["endsAt"] <= now_ms:
            s["smoke"] = None
        if now_s - s["last_seen"] > SESSION_IDLE_SEC and not s["smoke"]:
            stale.append(sid)
    for sid in stale:
        SESSIONS.pop(sid, None)


def _counts_locked(now_s):
    now_ms = int(now_s * 1000)
    online = 0
    smoking = 0
    for s in SESSIONS.values():
        if now_s - s["last_seen"] <= HEARTBEAT_TTL_SEC:
            online += 1
            if s["smoke"] and s["smoke"]["endsAt"] > now_ms:
                smoking += 1
    return online, smoking


def _you_locked(sid, now_s):
    s = SESSIONS.get(sid)
    if s is None:
        return None
    now_ms = int(now_s * 1000)
    active = bool(s["smoke"] and s["smoke"]["endsAt"] > now_ms)
    return {
        "nick": s["nick"],
        "smoking": active,
        "endsAt": s["smoke"]["endsAt"] if active else None,
        "durationSec": s["smoke"]["durationSec"] if active else None,
    }


def build_state_core(sid=None):
    """ETag 계산에 쓰는, 시각에 따라 변하지 않는 상태 본문."""
    with LOCK:
        now_s = _now()
        _prune_locked(now_s)
        online, smoking = _counts_locked(now_s)
        messages = [
            {
                "id": m["id"],
                "nick": m["nick"],
                "text": m["text"],
                "createdAt": m["createdAt"],
                "expiresAt": m["expiresAt"],
                "mine": bool(sid) and m["sid"] == sid,
            }
            for m in MESSAGES
        ]
        return {
            "ok": True,
            "online": online,
            "smoking": smoking,
            "messages": messages,
            "you": _you_locked(sid, now_s) if sid else None,
            "heartbeatTtlSec": int(HEARTBEAT_TTL_SEC),
            "messageTtlSec": int(MESSAGE_TTL_SEC),
            "maxTextLen": MAX_TEXT_LEN,
            "maxMessages": MAX_MESSAGES,
            "cooldownSec": int(MESSAGE_COOLDOWN_SEC),
            "maxSmokeSec": int(MAX_SMOKE_MS / 1000),
        }


# ── 동작 함수 (HTTP 핸들러와 테스트가 함께 사용) ────────────────────────────
def act_heartbeat(sid, smoking, ends_at=None):
    with LOCK:
        now_s = _now()
        now_ms = int(now_s * 1000)
        _prune_locked(now_s)
        s = _touch_session_locked(sid, now_s)
        if smoking:
            cur = s.get("smoke")
            if not (cur and cur["endsAt"] > now_ms):
                restored = False
                if isinstance(ends_at, (int, float)) and not isinstance(ends_at, bool):
                    ea = int(ends_at)
                    if now_ms < ea <= now_ms + MAX_SMOKE_MS:
                        dur = 180 if (ea - now_ms) <= 180000 else 300
                        s["smoke"] = {"endsAt": ea, "durationSec": dur}
                        restored = True
                if not restored:
                    s["smoke"] = None
        else:
            s["smoke"] = None
        online, smoking_n = _counts_locked(now_s)
        return {
            "ok": True,
            "serverNow": now_ms,
            "online": online,
            "smoking": smoking_n,
            "you": _you_locked(sid, now_s),
        }


def act_smoke_start(sid, duration):
    with LOCK:
        now_s = _now()
        now_ms = int(now_s * 1000)
        _prune_locked(now_s)
        s = _touch_session_locked(sid, now_s)
        s["smoke"] = {"endsAt": now_ms + duration * 1000, "durationSec": duration}
        online, smoking_n = _counts_locked(now_s)
        return {
            "ok": True,
            "serverNow": now_ms,
            "online": online,
            "smoking": smoking_n,
            "you": _you_locked(sid, now_s),
        }


def act_smoke_stop(sid):
    with LOCK:
        now_s = _now()
        now_ms = int(now_s * 1000)
        _prune_locked(now_s)
        s = _touch_session_locked(sid, now_s)
        s["smoke"] = None
        online, smoking_n = _counts_locked(now_s)
        return {
            "ok": True,
            "serverNow": now_ms,
            "online": online,
            "smoking": smoking_n,
            "you": _you_locked(sid, now_s),
        }


def act_message(sid, raw_text):
    text, err = _clean_text(raw_text, MAX_TEXT_LEN)
    if err == "empty":
        return 400, {"ok": False, "error": "empty", "message": "빈 메시지는 보낼 수 없어요."}
    if err == "too_long":
        return 400, {"ok": False, "error": "too_long", "message": "최대 %d자까지 보낼 수 있어요." % MAX_TEXT_LEN}
    if err:
        return 400, {"ok": False, "error": "invalid_text"}
    with LOCK:
        now_s = _now()
        now_ms = int(now_s * 1000)
        _prune_locked(now_s)
        s = _touch_session_locked(sid, now_s)
        elapsed = now_s - s["last_message_at"]
        if elapsed < MESSAGE_COOLDOWN_SEC:
            retry = max(1, int(math.ceil(MESSAGE_COOLDOWN_SEC - elapsed)))
            return 429, {
                "ok": False,
                "error": "cooldown",
                "retryAfterSec": retry,
                "message": "%d초 뒤에 다시 보내 주세요." % retry,
            }
        if len(MESSAGES) >= MAX_MESSAGES:
            return 429, {"ok": False, "error": "full", "message": "지금 라운지가 가득 찼어요. 잠시 뒤에 다시 보내 주세요."}
        msg = {
            "id": secrets.token_hex(6),
            "sid": sid,
            "nick": s["nick"],
            "text": text,
            "createdAt": now_ms,
            "expiresAt": now_ms + int(MESSAGE_TTL_SEC * 1000),
        }
        MESSAGES.append(msg)
        s["last_message_at"] = now_s
        online, smoking_n = _counts_locked(now_s)
        pub = {
            "id": msg["id"],
            "nick": msg["nick"],
            "text": msg["text"],
            "createdAt": msg["createdAt"],
            "expiresAt": msg["expiresAt"],
            "mine": True,
        }
        return 200, {
            "ok": True,
            "serverNow": now_ms,
            "message": pub,
            "cooldownSec": int(MESSAGE_COOLDOWN_SEC),
            "online": online,
            "smoking": smoking_n,
        }


def act_feedback(sid, raw_text):
    text, err = _clean_text(raw_text, FEEDBACK_MAX_LEN)
    if err == "empty":
        return 400, {"ok": False, "error": "empty", "message": "내용을 적어 주세요."}
    if err == "too_long":
        return 400, {"ok": False, "error": "too_long", "message": "최대 %d자까지 적을 수 있어요." % FEEDBACK_MAX_LEN}
    if err:
        return 400, {"ok": False, "error": "invalid_text"}
    with LOCK:
        _load_feedback_locked()
        now_s = _now()
        now_ms = int(now_s * 1000)
        s = _touch_session_locked(sid, now_s)
        elapsed = now_s - s["last_feedback_at"]
        if elapsed < FEEDBACK_COOLDOWN_SEC:
            retry = max(1, int(math.ceil(FEEDBACK_COOLDOWN_SEC - elapsed)))
            return 429, {"ok": False, "error": "cooldown", "retryAfterSec": retry}
        if len(FEEDBACK) >= MAX_FEEDBACK:
            return 429, {"ok": False, "error": "full"}
        FEEDBACK.append({"id": secrets.token_hex(6), "createdAt": now_ms, "text": text})
        s["last_feedback_at"] = now_s
        _save_feedback_locked()
        return 200, {"ok": True, "serverNow": now_ms}


# ── HTTP ─────────────────────────────────────────────────────────────────────
def _etag_for(core):
    raw = json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return '"' + hashlib.sha256(raw).hexdigest()[:20] + '"'


def _etag_matches(header_value, etag):
    if not header_value:
        return False
    for part in header_value.split(","):
        p = part.strip()
        if p == "*":
            return True
        if p.startswith("W/"):
            p = p[2:]
        if p == etag:
            return True
    return False


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "damta"
    sys_version = "1.0"
    timeout = 25

    # ---- 공통 도구 ----
    def _origin(self):
        return self.headers.get("Origin") or ""

    def _origin_ok(self):
        o = self._origin()
        return (not o) or _origin_allowed(o)

    def _send_cors_headers(self):
        o = self._origin()
        if not o or not _origin_allowed(o):
            return
        self.send_header("Access-Control-Allow-Origin", o)
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, If-None-Match")
        self.send_header("Access-Control-Expose-Headers", "ETag, X-Server-Now")
        self.send_header("Access-Control-Max-Age", "3600")

    def _send_json(self, status, payload, extra=None):
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self._send_cors_headers()
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _not_found(self):
        self.close_connection = True
        self._send_json(404, {"ok": False, "error": "not_found"})

    def _forbid_origin(self):
        self.close_connection = True
        self._send_json(403, {"ok": False, "error": "forbidden_origin"})

    def _fail(self, exc):
        try:
            print("[damta] error: %s" % type(exc).__name__, flush=True)
            self.close_connection = True
            self._send_json(500, {"ok": False, "error": "server_error"})
        except Exception:
            pass

    def _read_json(self):
        raw_len = self.headers.get("Content-Length")
        try:
            length = int(raw_len) if raw_len is not None else 0
        except ValueError:
            self.close_connection = True
            return None, (400, "bad_length")
        if length < 0 or length > MAX_BODY_BYTES:
            self.close_connection = True
            return None, (413, "too_large")
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}, None
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            return None, (400, "bad_json")
        if not isinstance(data, dict):
            return None, (400, "bad_json")
        return data, None

    def _session_from(self, data):
        sid = data.get("session")
        if not isinstance(sid, str) or not SESSION_RE.match(sid):
            self._send_json(400, {"ok": False, "error": "invalid_session"})
            return None
        return sid

    # ---- 라우팅 ----
    def do_OPTIONS(self):
        if self._origin() and not _origin_allowed(self._origin()):
            self._forbid_origin()
            return
        self.send_response(204)
        self._send_cors_headers()
        self.end_headers()

    def do_GET(self):
        try:
            if not self._origin_ok():
                self._forbid_origin()
                return
            parts = urlsplit(self.path)
            if parts.path != "/api/damta/state":
                self._not_found()
                return
            qs = parse_qs(parts.query)
            sid = (qs.get("session") or [""])[0].strip()
            if sid and not SESSION_RE.match(sid):
                self._send_json(400, {"ok": False, "error": "invalid_session"})
                return
            core = build_state_core(sid or None)
            etag = _etag_for(core)
            now_ms = int(_now() * 1000)
            if _etag_matches(self.headers.get("If-None-Match", ""), etag):
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("X-Server-Now", str(now_ms))
                self.send_header("Cache-Control", "no-store")
                self._send_cors_headers()
                self.end_headers()
                return
            body = dict(core)
            body["serverNow"] = now_ms
            self._send_json(200, body, {"ETag": etag, "X-Server-Now": str(now_ms)})
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)

    def do_POST(self):
        try:
            if not self._origin_ok():
                self._forbid_origin()
                return
            path = urlsplit(self.path).path
            routes = {
                "/api/damta/heartbeat": self._post_heartbeat,
                "/api/damta/smoke/start": self._post_smoke_start,
                "/api/damta/smoke/stop": self._post_smoke_stop,
                "/api/damta/message": self._post_message,
                "/api/damta/feedback": self._post_feedback,
            }
            route = routes.get(path)
            if route is None:
                self._not_found()
                return
            data, err = self._read_json()
            if err:
                self._send_json(err[0], {"ok": False, "error": err[1]})
                return
            route(data)
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)

    def _other(self):
        try:
            if not self._origin_ok():
                self._forbid_origin()
                return
            self._not_found()
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)

    do_PUT = do_PATCH = do_DELETE = do_HEAD = _other

    # ---- POST 핸들러 ----
    def _post_heartbeat(self, data):
        sid = self._session_from(data)
        if sid is None:
            return
        smoking = bool(data.get("smoking", False))
        ends_at = data.get("endsAt")
        if isinstance(ends_at, bool) or not isinstance(ends_at, (int, float)):
            ends_at = None
        self._send_json(200, act_heartbeat(sid, smoking, ends_at))

    def _post_smoke_start(self, data):
        sid = self._session_from(data)
        if sid is None:
            return
        dur = data.get("durationSec")
        ok = (
            not isinstance(dur, bool)
            and isinstance(dur, (int, float))
            and float(dur).is_integer()
            and int(dur) in ALLOWED_DURATIONS
        )
        if not ok:
            self._send_json(400, {
                "ok": False,
                "error": "invalid_duration",
                "message": "durationSec는 180 또는 300만 가능해요.",
            })
            return
        self._send_json(200, act_smoke_start(sid, int(dur)))

    def _post_smoke_stop(self, data):
        sid = self._session_from(data)
        if sid is None:
            return
        self._send_json(200, act_smoke_stop(sid))

    def _post_message(self, data):
        sid = self._session_from(data)
        if sid is None:
            return
        status, payload = act_message(sid, data.get("text"))
        self._send_json(status, payload)

    def _post_feedback(self, data):
        sid = self._session_from(data)
        if sid is None:
            return
        status, payload = act_feedback(sid, data.get("text"))
        self._send_json(status, payload)

    # ---- 로그: IP·세션 토큰을 남기지 않는다 ----
    def log_message(self, fmt, *args):
        try:
            line = fmt % args
        except Exception:
            line = str(fmt)
        line = re.sub(r"\?[^\s\"]*", "", line)
        print("[damta] %s %s" % (time.strftime("%m-%d %H:%M:%S"), line), flush=True)


class DamtaHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    server = DamtaHTTPServer((HOST, PORT), Handler)
    print("[damta] 온라인 담타 서버 시작 http://%s:%d" % (HOST, PORT), flush=True)
    try:
        server.serve_forever(poll_interval=0.4)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
