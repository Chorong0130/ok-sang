#!/usr/bin/env python3
"""damta_server.py 단위·경계 테스트 (표준 unittest, 임시 포트 + 가짜 시계)."""

import http.client
import json
import stat
import tempfile
import threading
import unittest
from pathlib import Path

import damta_server as ds


class FakeClock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, sec):
        self.t += sec


class DamtaServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ds.DamtaHTTPServer(("127.0.0.1", 0), ds.Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.clock = FakeClock()
        self._orig_now = ds._now
        ds._now = self.clock
        ds.SESSIONS.clear()
        ds.MESSAGES.clear()
        ds.FEEDBACK.clear()
        ds._FEEDBACK_LOADED = False
        self.tmp = tempfile.TemporaryDirectory()
        self._orig_dir = (ds.DATA_DIR, ds.FEEDBACK_FILE)
        ds.DATA_DIR = Path(self.tmp.name)
        ds.FEEDBACK_FILE = ds.DATA_DIR / "damta_feedback.json"

    def tearDown(self):
        ds._now = self._orig_now
        ds.DATA_DIR, ds.FEEDBACK_FILE = self._orig_dir
        self.tmp.cleanup()

    # ---- helpers ----
    def req(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        hdrs = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=data, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        h = {k.lower(): v for k, v in resp.getheaders()}
        conn.close()
        try:
            js = json.loads(raw.decode("utf-8")) if raw else None
        except Exception:
            js = raw
        return resp.status, h, js

    def post(self, path, body, headers=None):
        return self.req("POST", path, body, headers)

    def state(self, sid=None, headers=None):
        path = "/api/damta/state"
        if sid:
            path += "?session=" + sid
        return self.req("GET", path, None, headers)

    # ---- 테스트 ----
    def test_initial_state(self):
        status, _, js = self.state()
        self.assertEqual(status, 200)
        self.assertEqual(js["online"], 0)
        self.assertEqual(js["smoking"], 0)
        self.assertEqual(js["messages"], [])
        self.assertIsNone(js["you"])
        self.assertEqual(js["messageTtlSec"], 300)
        self.assertEqual(js["heartbeatTtlSec"], 25)
        self.assertEqual(js["maxTextLen"], 80)

    def test_invalid_session_rejected(self):
        for sid in ("short", "../../etc", "a" * 65, "한글세션토큰가나다"):
            status, _, js = self.post("/api/damta/heartbeat", {"session": sid, "smoking": False})
            self.assertEqual(status, 400, sid)
            self.assertEqual(js["error"], "invalid_session")
        status, _, js = self.state(sid="../../etc")
        self.assertEqual(status, 400)

    def test_heartbeat_ttl_25s(self):
        sid = "sess_aaaaaaaaaaaaaaaa"
        status, _, js = self.post("/api/damta/heartbeat", {"session": sid, "smoking": False})
        self.assertEqual(status, 200)
        self.assertEqual(js["online"], 1)
        self.assertTrue(js["you"]["nick"].startswith("옥상 #"))
        self.assertEqual(len(js["you"]["nick"]), len("옥상 #0000"))
        self.clock.advance(24.0)
        _, _, st = self.state(sid)
        self.assertEqual(st["online"], 1)
        self.clock.advance(1.5)  # 25.5초 경과 → 만료
        _, _, st = self.state(sid)
        self.assertEqual(st["online"], 0)
        self.assertEqual(st["smoking"], 0)
        # 세션은 아직 살아 있지만 오프라인
        self.assertIn(sid, ds.SESSIONS)
        # 하트비트를 다시 보내면 곧바로 복귀
        self.post("/api/damta/heartbeat", {"session": sid, "smoking": False})
        _, _, st = self.state(sid)
        self.assertEqual(st["online"], 1)

    def test_nickname_unique_among_active(self):
        sids = ["sess_%016d" % i for i in range(20)]
        nicks = set()
        for sid in sids:
            _, _, js = self.post("/api/damta/heartbeat", {"session": sid, "smoking": False})
            nicks.add(js["you"]["nick"])
        self.assertEqual(len(nicks), len(sids))

    def test_smoke_start_180_and_300(self):
        sid = "sess_smoke_000000001"
        self.post("/api/damta/heartbeat", {"session": sid, "smoking": False})
        status, _, js = self.post("/api/damta/smoke/start", {"session": sid, "durationSec": 180})
        self.assertEqual(status, 200)
        self.assertTrue(js["you"]["smoking"])
        self.assertEqual(js["you"]["durationSec"], 180)
        self.assertEqual(js["smoking"], 1)
        self.assertEqual(js["you"]["endsAt"], int(self.clock.t * 1000) + 180_000)

        _, _, st = self.state(sid)
        self.assertEqual(st["smoking"], 1)
        self.assertTrue(st["you"]["smoking"])

        for bad in (0, 120, 181, 299, 301, "180", None, True):
            status, _, js = self.post("/api/damta/smoke/start", {"session": sid, "durationSec": bad})
            self.assertEqual(status, 400, repr(bad))
            self.assertEqual(js["error"], "invalid_duration")

        status, _, js = self.post("/api/damta/smoke/start", {"session": sid, "durationSec": 300})
        self.assertEqual(status, 200)
        self.assertEqual(js["you"]["durationSec"], 300)
        self.assertEqual(js["you"]["endsAt"], int(self.clock.t * 1000) + 300_000)

    def test_smoke_auto_expires_and_counts_only_fresh(self):
        sid = "sess_smoke_000000002"
        self.post("/api/damta/heartbeat", {"session": sid, "smoking": False})
        self.post("/api/damta/smoke/start", {"session": sid, "durationSec": 180})
        self.clock.advance(178)
        # 아직 2초 남음 + 하트비트 신선도 유지
        self.post("/api/damta/heartbeat", {"session": sid, "smoking": True})
        _, _, st = self.state(sid)
        self.assertEqual(st["online"], 1)
        self.assertEqual(st["smoking"], 1)
        self.assertTrue(st["you"]["smoking"])
        self.clock.advance(3)  # endsAt 경과, 하트비트는 3초 전이라 신선
        _, _, st = self.state(sid)
        self.assertEqual(st["online"], 1)
        self.assertEqual(st["smoking"], 0)
        self.assertFalse(st["you"]["smoking"])
        self.assertIsNone(st["you"]["endsAt"])

        # 하트비트가 오래되면 타이머가 켜져 있어도 '태우는 중'에서 빠진다
        sid2 = "sess_smoke_000000003"
        self.post("/api/damta/smoke/start", {"session": sid2, "durationSec": 300})
        _, _, st = self.state()
        self.assertEqual(st["online"], 2)   # 방금 하트비트한 sid2 + 3초 전 sid
        self.assertEqual(st["smoking"], 1)
        self.clock.advance(26)              # sid2 마지막 하트비트도 26초 경과 → 만료
        _, _, st = self.state()
        self.assertEqual(st["online"], 0)
        self.assertEqual(st["smoking"], 0)   # 타이머는 진행 중이지만 인원에서 빠짐

    def test_smoke_stop(self):
        sid = "sess_smoke_000000004"
        self.post("/api/damta/smoke/start", {"session": sid, "durationSec": 300})
        status, _, js = self.post("/api/damta/smoke/stop", {"session": sid})
        self.assertEqual(status, 200)
        self.assertFalse(js["you"]["smoking"])
        self.assertEqual(js["smoking"], 0)

    def test_heartbeat_restores_after_restart_only_valid_window(self):
        sid = "sess_restore_0000001"
        now_ms = int(self.clock.t * 1000)
        # 서버 상태가 날아간 상황에서 endsAt이 유효 범위(미래 300초 이내)면 복원
        status, _, js = self.post("/api/damta/heartbeat", {"session": sid, "smoking": True, "endsAt": now_ms + 120_000})
        self.assertEqual(status, 200)
        self.assertTrue(js["you"]["smoking"])
        self.assertEqual(js["you"]["endsAt"], now_ms + 120_000)
        self.assertEqual(js["you"]["durationSec"], 180)

        # 이미 지난 endsAt 무시
        sid2 = "sess_restore_0000002"
        status, _, js = self.post("/api/damta/heartbeat", {"session": sid2, "smoking": True, "endsAt": now_ms - 1})
        self.assertEqual(status, 200)
        self.assertFalse(js["you"]["smoking"])
        # 300초를 넘는 endsAt 무시
        status, _, js = self.post("/api/damta/heartbeat", {"session": sid2, "smoking": True, "endsAt": now_ms + 301_000})
        self.assertFalse(js["you"]["smoking"])
        # smoking=False 면 해제
        status, _, js = self.post("/api/damta/heartbeat", {"session": sid, "smoking": False})
        self.assertFalse(js["you"]["smoking"])

    def test_message_ttl_300s(self):
        sid = "sess_msg_00000000001"
        status, _, js = self.post("/api/damta/message", {"session": sid, "text": "후..."})
        self.assertEqual(status, 200)
        msg = js["message"]
        self.assertEqual(msg["text"], "후...")
        self.assertTrue(msg["mine"])
        self.assertEqual(msg["expiresAt"], int(self.clock.t * 1000) + 300_000)

        self.clock.advance(299)
        _, _, st = self.state("other_session_0000001")
        self.assertEqual(len(st["messages"]), 1)
        self.assertFalse(st["messages"][0]["mine"])
        self.clock.advance(2)
        _, _, st = self.state("other_session_0000001")
        self.assertEqual(st["messages"], [])

    def test_message_cooldown_3s_per_session(self):
        sid = "sess_cd_000000000001"
        status, _, js = self.post("/api/damta/message", {"session": sid, "text": "한 줄"})
        self.assertEqual(status, 200)
        status, _, js = self.post("/api/damta/message", {"session": sid, "text": "두 줄"})
        self.assertEqual(status, 429)
        self.assertEqual(js["error"], "cooldown")
        self.assertEqual(js["retryAfterSec"], 3)
        self.clock.advance(2.2)
        status, _, js = self.post("/api/damta/message", {"session": sid, "text": "두 줄"})
        self.assertEqual(status, 429)
        self.assertEqual(js["retryAfterSec"], 1)
        self.clock.advance(0.9)
        status, _, js = self.post("/api/damta/message", {"session": sid, "text": "두 줄"})
        self.assertEqual(status, 200)
        # 다른 세션은 쿨다운 영향 없음
        status, _, js = self.post("/api/damta/message", {"session": "sess_cd_000000000002", "text": "다른 사람"})
        self.assertEqual(status, 200)

    def test_message_length_and_empty(self):
        sid = "sess_len_00000000001"
        ok80 = "가" * 80
        status, _, js = self.post("/api/damta/message", {"session": sid, "text": ok80})
        self.assertEqual(status, 200)
        self.assertEqual(js["message"]["text"], ok80)
        for bad, err in (("가" * 81, "too_long"), ("", "empty"), ("   \n\t  ", "empty"), (None, "invalid_text"), (321, "invalid_text")):
            status, _, js = self.post("/api/damta/message", {"session": "sess_len_00000000002", "text": bad})
            self.assertEqual(status, 400, repr(bad))
            self.assertEqual(js["error"], err)
        # 앞뒤 공백 제거
        status, _, js = self.post("/api/damta/message", {"session": "sess_len_00000000003", "text": "  안녕  "})
        self.assertEqual(js["message"]["text"], "안녕")

    def test_message_cap_60(self):
        sid = "sess_cap_00000000001"
        for i in range(60):
            status, _, _ = self.post("/api/damta/message", {"session": "sess_cap_%011d" % i, "text": "메시지 %d" % i})
            self.assertEqual(status, 200, i)
        status, _, js = self.post("/api/damta/message", {"session": "sess_cap_99999999999", "text": "61번째"})
        self.assertEqual(status, 429)
        self.assertEqual(js["error"], "full")
        self.clock.advance(301)
        status, _, js = self.post("/api/damta/message", {"session": "sess_cap_99999999999", "text": "만료 뒤"})
        self.assertEqual(status, 200)

    def test_xss_payload_kept_as_plain_data(self):
        sid = "sess_xss_00000000001"
        payload = '<script>alert(1)</script><img src=x onerror=alert(1)>'
        status, headers, js = self.post("/api/damta/message", {"session": sid, "text": payload})
        self.assertEqual(status, 200)
        self.assertEqual(js["message"]["text"], payload)
        self.assertIn("application/json", headers["content-type"])
        _, h2, st = self.state("viewer_session_0000001")
        self.assertEqual(st["messages"][0]["text"], payload)
        # 응답은 HTML이 아니라 JSON으로 나간다
        self.assertIn("application/json", h2["content-type"])

    def test_state_does_not_leak_other_session_ids(self):
        s1 = "sess_private_0000001"
        s2 = "sess_private_0000002"
        self.post("/api/damta/message", {"session": s1, "text": "비밀 세션"})
        status, _, st = self.state(s2)
        self.assertEqual(status, 200)
        dumped = json.dumps(st, ensure_ascii=False)
        self.assertNotIn(s1, dumped)
        self.assertNotIn(s2, dumped)
        self.assertEqual(set(st["messages"][0].keys()), {"id", "nick", "text", "createdAt", "expiresAt", "mine"})

    def test_etag_304_when_unchanged(self):
        sid = "sess_etag_0000000001"
        self.post("/api/damta/heartbeat", {"session": sid, "smoking": False})
        status, h1, st = self.state(sid)
        self.assertEqual(status, 200)
        etag = h1["etag"]
        self.assertTrue(etag.startswith('"'))
        self.assertEqual(h1["x-server-now"], str(int(self.clock.t * 1000)))
        status, h2, body = self.state(sid, headers={"If-None-Match": etag})
        self.assertEqual(status, 304)
        self.assertIsNone(body)
        self.assertEqual(h2["etag"], etag)
        self.assertIn("x-server-now", h2)
        # 시간이 흘러도(남은 시간 필드가 없으므로) 그대로 304
        self.clock.advance(10)
        self.post("/api/damta/heartbeat", {"session": sid, "smoking": False})
        status, h3, body = self.state(sid, headers={"If-None-Match": etag})
        self.assertEqual(status, 304)
        # 상태 변화( smoking start ) → 새 ETag 로 200
        self.post("/api/damta/smoke/start", {"session": sid, "durationSec": 180})
        status, h4, body = self.state(sid, headers={"If-None-Match": etag})
        self.assertEqual(status, 200)
        self.assertNotEqual(h4["etag"], etag)
        # 약한 ETag(W/)도 매칭
        status, _, _ = self.state(sid, headers={"If-None-Match": "W/" + h4["etag"]})
        self.assertEqual(status, 304)

    def test_unknown_paths_404(self):
        for path in ("/", "/api/status", "/api/dash", "/api/shell", "/api/other",
                     "/api/other/feedback", "/api/private", "/api/pc/status", "/health", "/api/damta", "/api/damta/"):
            status, headers, js = self.req("GET", path)
            self.assertEqual(status, 404, path)
            self.assertEqual(js["error"], "not_found")
        status, _, js = self.post("/api/shell", {"command": "id"})
        self.assertEqual(status, 404)
        status, _, js = self.post("/api/damta/state", {"session": "sess_x_000000000001"})
        self.assertEqual(status, 404)
        for method in ("PUT", "DELETE", "PATCH"):
            status, _, js = self.req(method, "/api/damta/state")
            self.assertEqual(status, 404, method)

    def test_cors(self):
        ok_origin = "https://ok-sang.pages.dev"
        status, h, _ = self.req("OPTIONS", "/api/damta/state", None, {"Origin": ok_origin})
        self.assertEqual(status, 204)
        self.assertEqual(h["access-control-allow-origin"], ok_origin)
        self.assertIn("If-None-Match", h["access-control-allow-headers"])
        self.assertIn("ETag", h["access-control-expose-headers"])
        # 미리보기 서브도메인도 허용
        preview = "https://a1b2c3.ok-sang.pages.dev"
        status, h, _ = self.req("OPTIONS", "/api/damta/state", None, {"Origin": preview})
        self.assertEqual(status, 204)
        self.assertEqual(h["access-control-allow-origin"], preview)
        # 로컬 미리보기 허용
        status, h, _ = self.req("OPTIONS", "/api/damta/state", None, {"Origin": "http://127.0.0.1:8080"})
        self.assertEqual(status, 204)
        # 허용되지 않은 출처는 403 + CORS 헤더 없음
        status, h, _ = self.req("OPTIONS", "/api/damta/state", None, {"Origin": "https://evil.example"})
        self.assertEqual(status, 403)
        self.assertNotIn("access-control-allow-origin", h)
        status, h, _ = self.req("GET", "/api/damta/state", None, {"Origin": "https://evil.example"})
        self.assertEqual(status, 403)
        # Origin 없으면 CORS 헤더 없이 200
        status, h, _ = self.req("GET", "/api/damta/state")
        self.assertEqual(status, 200)
        self.assertNotIn("access-control-allow-origin", h)
        # 허용 출처 GET 에는 헤더와 Vary
        status, h, _ = self.req("GET", "/api/damta/state", None, {"Origin": ok_origin})
        self.assertEqual(status, 200)
        self.assertEqual(h["access-control-allow-origin"], ok_origin)
        self.assertEqual(h.get("vary"), "Origin")

    def test_oversized_and_bad_json(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        big = b'{"session":"sess_big_0000000001","text":"' + b"a" * 9000 + b'"}'
        conn.request("POST", "/api/damta/message", body=big, headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        resp.read()
        self.assertEqual(resp.status, 413)
        conn.close()

        status, _, js = self.req("POST", "/api/damta/message", None, {"Content-Type": "application/json"})
        # 본문 없음 → session 없음 → 400 invalid_session
        self.assertEqual(status, 400)

        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("POST", "/api/damta/heartbeat", body=b"{not json",
                     headers={"Content-Type": "application/json", "Content-Length": "9"})
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        self.assertEqual(resp.status, 400)
        self.assertEqual(json.loads(raw)["error"], "bad_json")

    def test_feedback_saved_separately_with_cooldown(self):
        sid = "sess_fb_000000000001"
        status, _, js = self.post("/api/damta/feedback", {"session": sid, "text": "버튼이 안 눌려요"})
        self.assertEqual(status, 200)
        self.assertTrue(ds.FEEDBACK_FILE.exists())
        saved = json.loads(ds.FEEDBACK_FILE.read_text(encoding="utf-8"))
        self.assertEqual(saved[-1]["text"], "버튼이 안 눌려요")
        self.assertEqual(set(saved[-1].keys()), {"id", "createdAt", "text"})
        self.assertEqual(stat.S_IMODE(ds.FEEDBACK_FILE.stat().st_mode), 0o600)

        status, _, js = self.post("/api/damta/feedback", {"session": sid, "text": "또 보냄"})
        self.assertEqual(status, 429)
        self.assertEqual(js["error"], "cooldown")
        self.clock.advance(15.1)
        status, _, _ = self.post("/api/damta/feedback", {"session": sid, "text": "또 보냄"})
        self.assertEqual(status, 200)

        status, _, js = self.post("/api/damta/feedback", {"session": "sess_fb_000000000002", "text": ""})
        self.assertEqual(status, 400)
        status, _, js = self.post("/api/damta/feedback", {"session": "sess_fb_000000000002", "text": "x" * 501})
        self.assertEqual(status, 400)
        status, _, _ = self.post("/api/damta/feedback", {"session": "sess_fb_000000000002", "text": "x" * 500})
        self.assertEqual(status, 200)

    def test_log_line_has_no_ip_or_session(self):
        import io
        from contextlib import redirect_stdout

        class FakeHandler(ds.Handler):
            def __init__(self):  # noqa: D401 - log_message만 확인
                self.headers = {}

        fh = FakeHandler.__new__(FakeHandler)
        buf = io.StringIO()
        with redirect_stdout(buf):
            fh.log_message('"%s" %s %s', "GET /api/damta/state?session=sess_secret_00000001 HTTP/1.1", "200", "321")
        line = buf.getvalue()
        self.assertIn("/api/damta/state", line)
        self.assertNotIn("sess_secret", line)
        self.assertNotIn("127.0.0.1", line)
        self.assertNotIn("192.168.", line)


if __name__ == "__main__":
    unittest.main(verbosity=2)
