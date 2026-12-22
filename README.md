# 온라인 담타 · ok-sang 🌙

> ### ⚠️ 19+ 성인 전용 · 흡연 비권장 안내
> - **만 19세 미만 청소년은 이용할 수 없습니다.** (성인·만 19세 이상 대상)
> - **본 콘텐츠는 흡연을 권장·조장·미화하지 않습니다.**
> - **실제 담배가 아닌, 웹 상의 가상 타이머·인터랙션 실험작**입니다. 담배를 판매·광고·구입하지 않으며 관련 링크를 제공하지 않습니다.
> - 흡연은 건강에 해롭습니다. 국민건강증진법 등 관련 법령을 준수합니다.
> - 금연이 필요하면 **금연상담전화 1544-9030** (보건복지부 금연두드림)으로 연락해 주세요.

**온라인 담타**는 아무 말 없이 옥상에서 같이 한 대 타는 시간을 웹으로 옮긴 작은 인터랙션 실험작입니다.
불을 붙이고 꾹 눌러 한 모금, 손을 떼면 후— 연기가 퍼집니다. KST 시각에 맞춰 낮·노을·밤·새벽으로 바뀌는 옥상과,
5분 뒤 자동으로 사라지는 익명 한 줄 라운지가 함께 있습니다.

- 라이브: **<https://ok-sang.pages.dev/>**
- 프론트엔드: 외부 프레임워크 없는 **단일 HTML 파일** + **Three.js r170**(ESM CDN) 3D 장면 (WebGL 미지원 시 SVG 폴백)
- 백엔드: **Python 표준 라이브러리만** 사용하는 경량 HTTP 서버(`127.0.0.1:8789`) + Cloudflare Quick Tunnel
- 배포 형태: 정적 프론트엔드(Cloudflare Pages) + 자체 서버 API(Cloudflare Quick Tunnel)

| 낮 · 꾹 누르기 | 떼면 후— 내쉬는 연기 | 밤 옥상 |
| --- | --- | --- |
| ![꾹 누르는 중](assets/preview-puff.png) | ![내쉬는 연기](assets/preview-day.png) | ![밤 옥상](assets/preview-night.png) |

---

## ✨ 주요 기능

| 기능 | 설명 |
| --- | --- |
| **3D 옥상 씬** | Three.js r170으로 옥상 난간·도시 창문·달·손·담배를 직접 모델링했습니다. 손과 담배는 팔꿈치 피벗을 중심으로 접히고 펴지는 자체 팔 리그를 씁니다. |
| **꾹 눌러 한 모금 (Hold-to-Puff)** | 버튼을 꾹 누르고 있으면 팔꿈치가 접히며 담배 필터가 얼굴 가까이 다가옵니다. 손을 떼면 팔이 다시 펴지고, 누른 시간만큼 연기가 퍼집니다(짧게 눌러도 최소 400ms 뒤 한 모금으로 셉니다). |
| **필터 정면 반전** | 접힌 손에서 담배 필터가 화면 정면을 향하도록 손목 회전을 보정했습니다. |
| **라이터 · 재 털기** | 불을 붙일 때 부싯돌이 두세 번 찰칵, 불씨가 옮겨 붙습니다. 재 털기는 버튼 또는 `F` 키. |
| **3분 · 5분 타이머** | 담배가 진행률만큼 천천히 타들어갑니다. 타이머는 서버의 `endsAt` 기준이라 새로고침하거나 다른 기기로 열어도 이어집니다. |
| **KST 4단계 옥상** | 한국시간 기준 **낮 06:30–16:30 / 노을 16:30–19:00 / 밤 19:00–04:30 / 새벽 04:30–06:30** 팔레트로 자동 전환합니다. 10초마다 확인하고 바뀔 때만 바뀝니다. (`?preview=day\|sunset\|night\|dawn`은 확인용 강제 테마) |
| **옥상 라운지** | 가입·로그인 없이 한 줄 최대 **80자** 익명 잡담. 같은 세션 3초 쿨다운, **5분(300초) 뒤 자동 삭제**, 동시 60건 상한. |
| **익명 세션** | 브라우저가 `sessionStorage`에 만든 랜덤 세션 토큰만 사용하고, 서버가 `옥상 #XXXX` 닉네임을 붙입니다. IP 주소는 기록하지도, 응답하지도 않습니다. |
| **SVG fallback · 모션 배려** | WebGL2 미지원이거나 3D 모듈 로드에 실패하면 기존 SVG 담배·옥상 그래픽을 그대로 보여 줍니다. `prefers-reduced-motion`도 존중합니다. |
| **익명 문의·오류 제보** | 페이지 하단에서 가입 없이 의견을 보낼 수 있습니다. 내용은 서버의 `data/damta_feedback.json`(0600)에만 저장됩니다. |

---

## 📁 저장소 구조

```
ok-sang/
├── frontend/
│   └── index.html              # 단일 파일 프론트엔드 (CSS·JS 인라인, Three.js r170 ESM + SVG fallback)
├── backend/
│   ├── damta_server.py         # 담타 전용 API 서버 (127.0.0.1:8789, 표준 라이브러리만)
│   ├── damta-start.sh          # 서버 + cloudflared 퀵 터널 유지 가드 스크립트
│   ├── damta-url.sh            # 퀵 터널의 공개 주소를 파일로 저장
│   └── test_damta_server.py    # 백엔드 단위·경계 테스트 20건
├── assets/                     # README 미리보기 (v3.1 3D 캡처)
├── .gitignore
└── README.md
```

> 실행 시 서버는 자기 폴더 기준으로 `data/`를 만들고, 그 안의 파일은 모두 런타임에 자동 생성되며 **커밋하지 않습니다.** (`.gitignore` 포함)

---

## 🚀 실행 방법

### 1) 로컬에서 빠르게 띄워 보기

Python 3.10 이상이면 별도 패키지 없이 바로 실행됩니다. (표준 라이브러리만 사용)

```bash
# 1. 백엔드 실행 (기본 127.0.0.1:8789)
cd backend
python3 damta_server.py

# 2. 프론트엔드 열기 — 로컬 정적 서버 예시
cd ..
python3 -m http.server 5500 --directory frontend
# 브라우저에서 http://localhost:5500/index.html?api=http://127.0.0.1:8789
```

- `localhost`·`127.0.0.1`에서 열면 `?api=`로 로컬 백엔드를 지정할 수 있습니다. CORS는 `localhost`/`127.0.0.1`과 `ok-sang.pages.dev`(및 하위 미리보기 도메인)를 기본 허용합니다.
- 포트를 바꾸려면 환경 변수 `DAMTA_PORT`, 데이터 폴더는 `DAMTA_DATA_DIR`, 추가 허용 출처는 `DAMTA_ALLOWED_ORIGINS`(쉼표 구분)로 지정하세요.
- 테스트: `cd backend && python3 -m unittest test_damta_server` (20건)

### 2) 프론트엔드를 Cloudflare Pages로 배포할 때

1. `frontend/index.html` 한 파일을 Cloudflare Pages 프로젝트(예: `ok-sang` → `https://ok-sang.pages.dev`)에 Direct Upload 합니다.
2. 파일 안의 `PAGES_API_ORIGIN` 한 줄을 **본인 백엔드가 노출된 터널 주소**로 바꿉니다.

   ```js
   // frontend/index.html — 기본값은 예시 주소이므로 반드시 교체하세요.
   var PAGES_API_ORIGIN = "https://YOUR-TUNNEL-URL.trycloudflare.com";
   ```

3. 다른 오리진에서 프론트를 열어도 API가 호출되도록 `backend/damta_server.py`의 `ALLOWED_PAGES_DOMAIN`(기본 `ok-sang.pages.dev`) 또는 `DAMTA_ALLOWED_ORIGINS`를 실제 도메인에 맞춰 주세요.

### 3) 상시 서버에서 실행할 때 (라즈베리파이 등)

`damta-start.sh`는 `damta_server.py`와 8789 전용 `cloudflared` 퀵 터널이 없을 때만 각각을 다시 띄우는 가드 스크립트입니다. 스크립트는 **자기 폴더**를 기준으로 동작하며(`DAMTA_ROOT`로 변경 가능), `python3`·`cloudflared` 경로는 `command -v`로 찾습니다(`DAMTA_PYTHON`·`DAMTA_CLOUDFLARED`로 지정 가능).

```bash
chmod +x backend/damta-start.sh backend/damta-url.sh

# crontab 예시: 부팅 뒤 1회 + 매분 가드
@reboot sleep 35 && /path/to/ok-sang/backend/damta-start.sh
* * * * * /path/to/ok-sang/backend/damta-start.sh

# 터널 주소 확인 (damta-tunnel-url.txt 에도 저장됨)
/path/to/ok-sang/backend/damta-url.sh
```

- 퀵 터널 주소는 재시작할 때마다 바뀔 수 있습니다. 주소가 바뀌면 `frontend/index.html`의 `PAGES_API_ORIGIN`도 함께 갱신해 다시 배포하세요.
- `damta-start.sh`는 `--metrics 127.0.0.1:20243`으로 퀵 터널 상태를 노출하고, `damta-url.sh`가 그 주소(`/quicktunnel`)를 읽어 공개 URL을 얻습니다.

---

## 🌐 API 요약

모든 응답은 JSON이며 실패 시 `{"ok": false, "error": "<코드>", "message": "<안내>"}` 형태입니다. `/api/damta/*` 외의 경로는 모두 404를 돌려줍니다.

| 메서드 | 경로 | 본문 | 설명 |
| --- | --- | --- | --- |
| `GET` | `/api/damta/state?session=<sid>` | — | 옥상 인원·태우는 중 인원·5분 미만 메시지·내 상태. `ETag`/`If-None-Match` → 변경 없으면 `304` |
| `POST` | `/api/damta/heartbeat` | `{session, smoking, endsAt?}` | 하트비트(25초 TTL). 서버 재시작 뒤에도 미래 300초 이내의 유효한 `endsAt`이면 타이머 복원 |
| `POST` | `/api/damta/smoke/start` | `{session, durationSec: 180 \| 300}` | 담타 시작 (3분·5분) |
| `POST` | `/api/damta/smoke/stop` | `{session}` | 담타 끄기 |
| `POST` | `/api/damta/message` | `{session, text}` (≤80자) | 5분(300초) 뒤 자동 삭제, 같은 세션 3초 쿨다운, 동시 60건 상한 |
| `POST` | `/api/damta/feedback` | `{session, text}` (≤500자) | 익명 제보 → `data/damta_feedback.json`(0600)에만 저장, 15초 쿨다운 |
| `OPTIONS` | `/api/damta/*` | — | CORS 사전 요청 `204` |

---

## 🔒 보안 · 프라이버시 설계

- **가입·로그인 없음**: 이메일·전화번호·실명·비밀번호를 받지 않습니다.
- **익명 세션**: 브라우저 `sessionStorage`에서 만든 32자 hex 세션 토큰만 사용하며, 서버는 `옥상 #XXXX` 임의 닉네임을 붙입니다.
- **IP 미기록**: IP 주소는 저장하지도, 응답하지도 않으며 접근 로그에도 세션 ID·IP를 남기지 않습니다.
- **메모리 우선**: 세션·메시지는 서버 메모리에만 있고, 메시지는 5분 뒤 자동 삭제됩니다. (익명 제보만 `data/damta_feedback.json`에 0600 권한으로 저장)
- **출력 안전**: 메시지 본문은 HTML로 해석·변환하지 않고 저장하며, 화면에는 `textContent`로만 출력합니다.
- **요청 제한**: 본문 8KB 상한, 메시지 80자, 제보 500자, 세션 ID 형식(`^[A-Za-z0-9_-]{8,64}$`) 검증, 메시지 3초·제보 15초 쿨다운.
- **CORS 제한**: `ok-sang.pages.dev`(및 하위 도메인)와 로컬 미리보기만 기본 허용하고, 나머지는 `DAMTA_ALLOWED_ORIGINS`로만 확장됩니다.

---

## ⚠️ 고지 (Disclaimer)

- 본 저장소와 라이브 페이지는 **가상 웹 인터랙션 실험작**이며 실제 담배·흡연 행위를 대신하지 않습니다.
- **흡연을 권장·조장·미화하지 않습니다.** 만 19세 미만 청소년은 이용할 수 없습니다.
- 흡연은 건강에 해롭습니다. 금연상담전화 **1544-9030** · 보건복지부 금연두드림.
