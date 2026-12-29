# API 구조

PLAN 5장을 서버에 옮긴 결과. 서버를 띄우면 `/api/docs`에서 같은 내용을 직접 호출해 볼 수 있다(OpenAPI).

```
cd server
TC_DOMAIN=localhost TC_DB_PATH=./dev.db uv run python -m app.cli init-db
TC_DOMAIN=localhost TC_DB_PATH=./dev.db uv run uvicorn --factory app.main:create_app --port 8000 --workers 1
# → http://127.0.0.1:8000/api/docs
```

## 전체 구조

```mermaid
flowchart LR
  subgraph 기기
    SW[학생 웹<br/>student_web · 쿠키]
    KI[복도 Toss Front 2<br/>kiosk · 쿠키]
    BD[교무실 StanbyME<br/>board · 쿠키]
    TA[교사 노트북 트레이<br/>teacher_agent · Bearer]
    TW[교사 휴대폰 웹<br/>teacher_web · 쿠키]
    AP[교사 앱<br/>teacher_app · Bearer]
  end
  subgraph 서버["FastAPI (워커 1개)"]
    AUTH[api/auth.py<br/>토큰 확인 · Origin 검사 · 종류별 권한]
    R1[devices · students<br/>등록]
    R2[teachers<br/>현황 · 교사 설정]
    R3[calls<br/>호출]
    R4[appointments<br/>예약]
    R5[stream<br/>SSE · snapshot]
    SVC[services<br/>presence · calls · escalation · push]
    DB[(SQLite WAL)]
  end
  SW & KI & BD & TA & TW & AP -->|HTTPS| AUTH
  AUTH --> R1 & R2 & R3 & R4 & R5
  R1 & R2 & R3 & R4 & R5 --> SVC --> DB
  R5 -. SSE .-> SW & KI & BD & TA & TW & AP
```

## 인증

| 방식 | 기기 | 규칙 |
| --- | --- | --- |
| `__Host-device` 쿠키 (Secure, HttpOnly, SameSite=Lax) | 학생 웹, 복도, 교무실 표시, 교사 휴대폰 웹 | 쓰기 요청은 `Origin: https://DOMAIN`만 허용. 개인 기기 180일, 공용 컴퓨터는 세션 쿠키 + 서버 1시간 만료 |
| `Authorization: Bearer` | 트레이 앱, 교사 앱, (Pi 모니터) | Origin이 있으면 사이트 또는 교사 앱 출처여야 함. CORS는 교사 앱 출처만 |

토큰은 32바이트 난수이고 DB에는 SHA-256만 저장한다. 등록 코드는 8자리(0, O, 1, I 제외), 1회용이다.

등록 코드와 기기 종류(`POST /devices/pair`의 `client`):

| 코드 | 발급 | client → 기기 종류 |
| --- | --- | --- |
| `teacher` | `cli pair-code teacher "이름"` (24시간) | agent → teacher_agent, web → teacher_web, app → teacher_app |
| `teacher_phone` | 트레이 "휴대폰 등록" (10분, M5) | web → teacher_web, app → teacher_app |
| `kiosk` / `board` | `cli pair-code kiosk|board "교무실"` | web → kiosk / board |
| `office_monitor` | `cli pair-code monitor "교무실"` | device → office_monitor |
| `admin` | `cli pair-code admin` | web → admin (자리 배치 편집) |

## 경로와 구현 상태

✅ 동작 · ⏳ 경로·형식만 있음(501 `not_implemented`, 괄호는 구현 단계)

| 경로 | 허용 기기 | 상태 |
| --- | --- | --- |
| `GET /api/healthz` | 누구나 | ✅ `{ok, db, scheduler}`. 이상하면 503 |
| `GET /api/agent/latest`, `GET /api/agent/download` | 누구나 | ✅ 교사 PC 프로그램 최신판 `{build, version, sha256, size, url, updated_at}`과 exe. 웹의 `/download` 페이지가 이 두 경로로 큰 내려받기 버튼과 설치 안내를 보여 준다. 서버가 받아 둔 것이 없거나 받는 도중이면 404 `agent_unavailable` |
| `POST /api/students/register` | 미인증(사이트 Origin) | ✅ |
| `POST /api/students/unregister` | student | ✅ |
| `POST /api/devices/pair` | 미인증 | ✅ |
| `POST /api/devices/pair-by-name` | 미인증 | ✅ `{name, school_code, label, client, teacher_id?}`. 선생님이 이름과 학교 등록 코드로 등록. 코드 없음 403 `school_code_required`, 틀리거나 끝남 400 `invalid_school_code`. 관리자 권한이 있는 선생님은 web·app에서 403 `code_required`. 404 `unknown_teacher`, 409 `ambiguous_name`(`choices`로 `teacher_id` 선택). 실패는 `pair`와 같은 IP 한도 |
| `GET·POST·DELETE /api/admin/join-code` | admin | ✅ 학교 등록 코드 상태·열기 `{hours}`·닫기. 코드는 열 때 한 번만 보임 |
| `GET·PUT /api/admin/policy` | admin | ✅ 학교 규칙(일과시간, 학번 형식, 용건, 호출 시간·한도, 보관 일수, 음성). 비운 값은 서버 기본값. 화면은 `snapshot`의 `rules`로 받는다 |
| `GET /api/me` | 모든 기기 | ✅ |
| `GET /api/offices` | 모든 기기 | ✅ |
| `GET /api/offices/{id}/teachers` | 모든 기기 | ✅ 재실은 시간표·근무 시간 자동 판정(10초마다)과 교사 수동 전환 |
| `GET /api/offices/{id}/layout` | 모든 기기 | ✅ 자리 배치 |
| `GET /api/admin/teachers` | admin | ✅ (모든 `/api/admin/*`: 관리자 기기 또는 관리자 권한 선생님의 웹·앱 기기. `/api/me`의 `can_admin`) |
| `POST /api/admin/pair-codes` | admin | ✅ `{target, teacher_id?, office_id?}` → 1회용 코드(응답 본문만, `no-store`) |
| `GET /api/admin/devices`, `POST /api/admin/devices/{id}/revoke` | admin | ✅ 기기 목록, 폐기(자기 기기는 409) |
| `PUT /api/admin/teachers/{id}/absences` | admin | ✅ 요일별 결근 `[{weekday 1~5, from_period_no?}]`(없으면 하루 종일). 그 시간에는 부재중(source `absence`) |
| `GET /api/admin/roster` | admin | ✅ 교무실·선생님 전체(꺼진 것 포함) |
| `POST /api/admin/offices`, `PATCH /api/admin/offices/{id}` | admin | ✅ 추가, 이름·켜기/끄기(선생님이 있으면 못 끔) |
| `POST /api/admin/teachers`, `PATCH /api/admin/teachers/{id}` | admin | ✅ 추가, 이름·교무실·켜기/끄기·관리자 권한(`is_admin`). `roster.changed` 이벤트 |
| `GET /api/admin/csv/{periods\|timetable\|calendar}` | admin | ✅ 지금 내용을 CSV로(UTF-8 BOM, `no-store`) |
| `POST /api/admin/csv/{kind}` | admin | ✅ `{content, dry_run}` → 추가·변경·삭제 목록. 오류면 400 `invalid_csv`와 `details`(행별 오류). 반영하면 재실 다시 계산 |
| `POST /api/admin/csv/timetable/hwpx` | admin | ✅ `{data(base64), homeroom_for_blank}` → 학급별 시간표 hwpx를 교사별 시간표 CSV로(`csv`, `unknown` 명단에 없는 이름과 비슷한 명단 선생님, 학급·교사·수업 수). 반영하지 않음 |
| `GET/PUT /api/admin/duties` | admin | ✅ 주요 업무 `{duties:[{category, name, teacher_ids}]}`. PUT은 전체를 순서대로 바꾼다. 키오스크 snapshot의 `duties` |
| `POST /api/waitlist` | kiosk | ✅ 미리 줄서기 `{teacher_id, student_id}`. 전화번호는 받지 않음 |
| `GET /api/teacher/waitlist`, `POST /api/teacher/waitlist/{id}/done` | 교사 기기 | ✅ 줄선 학생 목록, 확인(삭제). 자정에 자동 삭제. `waitlist.changed` 이벤트 |
| `POST /api/admin/csv/timetable/names` | admin | ✅ `{add:[{name, office_id}], link:[{name, teacher_id}]}` → 명단에 추가하거나 시간표 이름으로 연결. 하나라도 안 되면 아무것도 바꾸지 않음 |
| `PUT /api/admin/offices/{id}/layout` | admin | ✅ 배치 전체 교체, `layout.changed` 이벤트. 교사 책상은 `rot`만 보내면 서버가 고정 크기로 정함(응답의 `desk`) |
| `POST /api/calls` | student, kiosk | ✅ 학번 수동 입력. QR은 `qr_disabled`(M0 결정 전) |
| `GET /api/calls/{id}` | 만든 기기, 해당 교사 | ✅ (복도 기기에는 학번을 돌려주지 않음) |
| `POST /api/calls/{id}/cancel` | 만든 기기(복도 단말기는 본문 `{student_id}` 필수) | ✅ |
| `GET /api/calls/history` | 복도 단말기 | ✅ |
| `POST /api/calls/{id}/respond` | 해당 교사 | ✅ now / later / decline. later는 `minutes`(1~60, 빼면 5) 선택, 호출 JSON에 `later_minutes` |
| `GET /api/teacher/calls` | teacher | ✅ 대기 + 오늘 |
| `POST /api/teacher/signal` | teacher_agent | ⏳ (M2) |
| `GET·PUT /api/teacher/presence` | teacher | ✅ PRESENT/AWAY는 다음 교시 경계까지(`presence_expires_at`), AUTO는 시간표대로 |
| `PUT /api/teacher/call-mode` | teacher | ✅ FREE/DND. 방해금지로 바꾸면 대기 호출 종료 |
| `PUT /api/teacher/note` | teacher | ✅ 상태 메시지 `{text, until?}`(30자, until은 24시간 안). 빈 text면 지움 |
| `GET·PUT /api/teacher/call-rules` | teacher | ⏳ (M2) |
| `GET /api/board/tts/calls/{id}` | board, office_monitor | ✅ `TTS_ENGINE=polly`일 때 안내 음성 mp3(자기 교무실 호출만, `no-store`). browser면 404 `tts_disabled`, Polly 실패면 503 `tts_failed` → 화면이 브라우저 음성으로 읽음 |
| `GET /api/stream`, `GET /api/snapshot` | 모든 기기 | ✅ 기기 종류별 내용, 20초 keepalive. 교사 기기는 생성 즉시 `call.created`(목록). 알림 단계(PLAN 3.3: PC → 휴대폰 → 교무실 화면, 45초 간격)마다 그 채널에 `call.alert`. 공용 화면은 화면 단계에 온 호출만 보이고, 음성 안내 시점에 `call.announce`. 교사 PC 앱에는 수업 시작 `TC_CLASS_NOTICE_LEAD_MIN`분(기본 3) 전에 `class.upcoming {teacher_id, period_no, label, start, minutes, place}`를 교시마다 한 번, 점심에 PC를 `TC_LUNCH_ASK_AFTER_MIN`분(기본 5) 연속 쓰면 `lunch.ask {teacher_id, until}`을 점심마다 한 번 |
| `POST /api/teacher/phone-code` | teacher_agent | ⏳ (M5) |
| `GET /api/push/public-key`, `POST·DELETE /api/push/subscriptions` | teacher_web, student_web | ⏳ (M6) |
| `POST·DELETE /api/push/fcm` | teacher_app | ⏳ (M7b) |
| `GET /api/teachers/{id}/slots` | student | ⏳ (M8) |
| `POST /api/appointments`, `GET /api/appointments/mine` | student / student, teacher | ⏳ (M8) |
| `POST /api/appointments/{id}/cancel`, `/decide` | 당사자 / teacher | ⏳ (M8) |
| `GET·POST /api/teacher/availability`, `DELETE /api/teacher/availability/{id}` | teacher | ⏳ (M8) |
| `POST /api/teacher/slots`, `POST /api/teacher/slots/{id}/close` | teacher | ⏳ (M8) |
| `PUT /api/teacher/settings` | teacher | ⏳ (M8) |

## 오류 형식

```json
{"error": {"code": "cooldown", "message": "한국어 안내", "retry_after": 120}}
```

400 형식(`invalid_request`, `invalid_student_id`, `invalid_code`, `wrong_client`), 401 `unauthorized`, 403 `forbidden`·`bad_origin`·`network_not_allowed`, 404, 409 상태 충돌, 429 `rate_limited`(`retry_after`), 501 `not_implemented`.
형식 오류 응답에는 보낸 값을 되돌려 넣지 않는다(코드·QR 원문이 섞일 수 있어서).

## 최소 구성 직접 해 보기 (개발용, http)

```
cd web && npm ci && npm run build && cd ../server
export TC_DOMAIN=127.0.0.1:8000 TC_DB_PATH=./dev.db TC_DEV_INSECURE_HTTP=1 TC_WEB_DIST=../web/dist
uv run python -m app.cli init-db
uv run python -m app.cli import offices ../data-templates/offices.csv
uv run python -m app.cli import teachers ../data-templates/teachers.csv
uv run python -m app.cli pair-code admin
uv run python -m app.cli pair-code kiosk 교무실A
uv run python -m app.cli pair-code board 교무실A
uv run python -m app.cli pair-code teacher 예시교사1
uv run uvicorn --factory app.main:create_app --host 127.0.0.1 --port 8000 --workers 1
```

브라우저에서 `/admin`, `/teacher`, `/kiosk`, `/board`를 각각 열고 코드를 넣는다. 같은 브라우저에서 여러 화면을 열려면 시크릿 창이나 다른 프로필을 쓴다(기기 쿠키가 하나라서).
`TC_DEV_INSECURE_HTTP`는 같은 망 시험용이다. 쿠키가 Secure가 아니므로 실제 운영에는 쓰지 않는다. 다른 기기(Toss Front 2, StanbyME)로 시험하려면 `TC_DOMAIN`을 서버 PC의 `IP:8000`으로 하고 `--host 0.0.0.0`으로 띄운다.

## 다음 순서

1. **M2** 재실·호출 설정 판정, 신호·수동 전환·주간 설정 API, 10초 스케줄러, SSE·snapshot, `tools/sim_agent.py`
2. **M3** 호출 상태 기계, 제한, 단계 알림(교무실 표시 → 노트북 → 휴대폰), `tools/sim_monitor.py`
3. **M4** 웹 화면(학생·교사·복도·`/board`) → 웹뷰로 실제 기기 시험
4. 네이티브: 트레이 앱(M5), 복도 WebView 앱(M6), 교사 앱(M7b)
