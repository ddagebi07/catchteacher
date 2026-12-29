# 교사 상담 예약·재실 확인·호출 시스템 구현 계획

작성일 2026-11-30. 이 문서가 구현의 기준이다. 문서와 다르게 구현해야 하면 먼저 사용자에게 이유를 말하고 승인을 받은 뒤 이 문서를 고친다.

## 0. 확정 사항, 가정, 범위

### 0.1 확정
| 항목 | 내용 |
| --- | --- |
| 서버 | AWS EC2(서울), 1대 |
| 규모 | 교무실 4곳. 시범 교무실 정원 10여 명, 최대 교무실 30여 명 |
| 교사 알림 순서 | 교사 PC → 휴대폰 → 교무실 공용 화면 (2026-12-01 사용자 지시) |
| 교사 노트북 | 모두 Windows, 프로그램 설치 가능 |
| 시간표 | 파일로 받을 수 있음(형식 미확인) |
| 재실 | 자동이 기본, 작업표시줄에서 수동 전환 |
| 학생 인증 | 복도 단말기 카메라로 Stucare 앱의 개인인증 QR 인식. 안 되면 학번 5자리만 입력. 비밀번호는 어디에서도 받지 않는다. 저장하는 학생 정보는 학번뿐 |
| UI | 기존 GCFL Archive 모바일 앱의 디자인을 따른다(6.0) |
| 학생 화면 | 휴대폰, 태블릿, PC 웹을 모두 지원. 이후 웹뷰 앱으로 감쌀 수 있게 만든다 |
| 교사 휴대폰 | 전용 앱을 만든다. 웹 화면은 대체 수단으로 유지 |
| 교사의 호출 설정 | 시간표 칸별 Free / 방해 금지(호출불가) 설정과 즉시 전환 |

### 0.2 가정 (설정값으로 만들고, 바뀌면 설정만 고친다)
아래 가운데 다음은 **학교마다** 관리 화면(`/admin/site`의 '학교 규칙')에서 바꾼다(사용자 지시 2026-12-29). 넣지 않은 값은 서버의 환경변수(`TC_*`) 기본값을 쓴다: 일과시간(`WORK_START`·`WORK_END`), 학번 자릿수와 범위, 용건 이름과 사용 여부, 호출 만료·알림 단계·재호출 간격·하루 한도·동시 대기, 수업 전 알림, 점심 묻기, 학생 부르기 시간, 기록 보관 일수, 음성 읽기. 교무실 배치·교시·학사일정·업무·학급은 원래 학교마다 따로다. 읽을 때는 `services/policy.py`의 `for_school()`을 거친다.

| 설정 키 | 기본값 | 비고 |
| --- | --- | --- |
| `STUDENT_ID_REGEX` | `^[1-3](0[1-9]\|10)(0[1-9]\|[12]\d\|30)$` | 5자리: 학년 1~3, 반 01~10, 번호 01~30(2026-12-01 사용자 지시, 추후 세밀화). 키오스크는 서버가 준 학교 규칙으로 '호출하기'에서 검사하고 맞지 않으면 '학번을 다시 확인해 주세요' |
| `WORK_START` / `WORK_END` | `08:00` / `17:00` | 실제 근무 시간 확인 필요 |
| `HEARTBEAT_INTERVAL_S` | 30 | |
| `HEARTBEAT_TIMEOUT_S` | 90 | |
| `IDLE_AWAY_S` | 900 | |
| `ESCALATION_STEP_S` | 30 | 다음 알림 단계까지 대기(사용자 지시 2026-12-01) |
| `CALL_TTL_S` | 120 | 호출 만료(사용자 지시 2026-12-01, 3분→2분) |
| `CALL_COOLDOWN_S` | 180 | 같은 교사 재호출 |
| `CALL_DAILY_LIMIT` | 10 | 학번당 |
| `TEACHER_PENDING_MAX` | 5 | 교사당 대기 호출 |
| `SLOT_MINUTES` | 10 | 교사 승인 필요가 기본 |
| `BOOKING_CLOSE_MIN` | 30 | 시작 몇 분 전 신청 마감 |
| `STUDENT_ACTIVE_APPT_MAX` | 3 | |
| `DOMAIN` | 미정 | HTTPS와 웹푸시에 필요 |
| `RETENTION_DAYS` | 365 | 호출·예약 기록 보관 일수(사용자 승인 2026-12-29) |
| `AUDIT_RETENTION_DAYS` | 1095 | 감사 기록 보관 일수. 서버 전체 값 |
| `AUTH_QR_ENABLED` | `false` | M0에서 QR 해석을 확인하면 켠다 |
| `STUDENT_ALLOWED_CIDRS` | 비움(제한 없음) | 개인 기기의 호출·예약을 학교망 IP로 제한할 때 |
| `KIOSK_MANUAL_ID_ENABLED` | `true` | 학번 직접 입력 |

### 0.3 범위 밖 (만들지 않는다)
비밀번호 계정, 외부 로그인(Stucare 로그인 포함), 문자·알림톡, 채팅, 위치 추적(GPS, BSSID), 상담 내용 기록, 웹 관리자 화면(관리는 CLI). 예외: 교무실 자리 배치 편집(`/admin`, 2026-11-30)과 교무실·선생님 명단 관리(`/admin/roster`)와 기기 등록 코드 발급·기기 폐기(`/admin/devices`)와 시간표·교시·학사일정 CSV 올리기·내려받기(`/admin/schedule`, 모두 2026-12-01)는 웹으로 둔다(사용자 지시). 관리자 권한을 받은 선생님(`teachers.is_admin`)은 자기 교사 화면 기기(웹·앱)로 관리 화면을 쓴다.

## 1. 아키텍처

```
[학생 브라우저] ─┐
[복도 Toss Front 2] ─┤                      ┌─ [교무실 모니터: Zero 2 W]
[StanbyME 교사 화면] ─┼─ HTTPS ─ Caddy ─ FastAPI ─┼─ [교사 노트북 트레이 앱]
[교사 휴대폰 웹] ─┘                    │       └─ [Web Push 서비스]
                                  SQLite(WAL)
```

- 서버→기기: SSE. 기기→서버: 일반 HTTPS POST.
- **uvicorn 워커는 반드시 1개.** SSE 구독자 목록과 속도 제한이 프로세스 메모리에 있다.
- 상태 판정과 알림 단계는 서버만 결정한다. 클라이언트는 신호를 보내고 결과를 표시한다.
- 모든 장비는 바깥으로 나가는 443 연결만 쓴다. 학교망 안의 장비 간 통신에 의존하지 않는다.

### 1.1 기술 선택
| 부분 | 선택 |
| --- | --- |
| 서버 | Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic Settings, SQLite |
| 웹 | Vite, React, TypeScript, React Router. `@vitejs/plugin-legacy`(구형 webOS 브라우저 대비) |
| 웹푸시 | `pywebpush`, VAPID, Service Worker |
| 교사 휴대폰 앱 | Capacitor(웹의 교사 화면 재사용), Firebase Cloud Messaging, 서버는 `firebase-admin` |
| 트레이 앱 | Python 3.12, PySide6(트레이·팝업·Windows 메시지), httpx, keyring, Nuitka로 컴파일한 exe(안 되면 PyInstaller). 2026-12-01 사용자 승인 |
| 모니터 | Raspberry Pi OS Lite 64-bit, apt `python3-pygame`, `fonts-nanum`, systemd |
| 복도 단말기 | Kotlin 최소 WebView 앱 |
| 배포 | Ubuntu 24.04 arm64, Caddy, systemd |

라이브러리 버전과 API는 설치 시점의 공식 문서로 확인하고 잠금 파일로 고정한다.

### 1.2 저장소 구조
```
teacher-call/
├─ CLAUDE.md
├─ PLAN.md
├─ server/
│  ├─ app/{main.py, config.py, db.py, models.py, clock.py}
│  ├─ app/api/{auth.py, students.py, teachers.py, calls.py, appointments.py, devices.py, stream.py}
│  ├─ app/services/{presence.py, calls.py, escalation.py, appointments.py, push.py, events.py, ratelimit.py}
│  ├─ app/cli.py
│  ├─ migrations/
│  └─ tests/
├─ web/src/{pages/, components/, api/, sw.ts}
├─ agent-windows/{catchteacher_agent/(main, state, icon, theme, win_signals, ui/…), build.ps1, tests/}  (docs/TOOLBAR_PLAN.md 6장)
├─ monitor-pi/{monitor.py, render.py, client.py, teachercall-monitor.service, install.sh, tests/}
├─ kiosk-android/
├─ mobile-teacher/            (Capacitor, android/, ios/)
├─ deploy/{Caddyfile, teachercall.service, backup.sh, backup.timer, env.example}
├─ data-templates/{offices.csv, teachers.csv, periods.csv, timetable.csv, calendar.csv}
└─ tools/{sim_agent.py, sim_monitor.py}
```

## 2. 데이터 모델

시각은 UTC로 저장하고 `Asia/Seoul`로 표시·계산한다. 현재 시각은 항상 `clock.now()`로 얻어 테스트에서 바꿀 수 있게 한다.

| 테이블 | 컬럼 |
| --- | --- |
| offices | id, name(unique), active |
| teachers | id, office_id, name, auto_approve(bool), unresponsive(bool), missed_streak(int), active, is_admin(bool, 관리자 권한) |
| students | student_id(PK, 학번), blocked(bool), created_at |
| devices | id, kind(`teacher_agent`,`teacher_web`,`teacher_app`,`student_web`,`office_monitor`,`kiosk`,`board`,`admin`), token_hash(unique), teacher_id?, student_id?, office_id?, label, created_at, last_seen_at, revoked_at? |
| seats | id, office_id, teacher_id?(교무실 안에서 유일), label, x, y, w, h(배치도 0~1000 단위), rot(0/90/180/270). 교사 책상은 크기 고정(서버가 rot로 w·h를 정함), 이름표 상자(출입문·창문)는 크기 자유·회전 없음 |
| pairing_codes | code_hash(unique), kind, teacher_id?, office_id?, expires_at, used_at? |
| agent_signals | teacher_id(PK), locked, suspended, idle_seconds, received_at |
| presence_overrides | teacher_id(PK), status(`PRESENT`,`AWAY`), set_at, expires_at, set_by_device_id |
| call_overrides | teacher_id(PK), mode(`FREE`,`DND`), set_at, expires_at, set_by_device_id |
| call_rules | teacher_id, period_id, mode(`FREE`,`DND`). unique(teacher_id, period_id) |
| presence | teacher_id(PK), status(`PRESENT`,`IN_CLASS`,`AWAY`), source(`manual`,`schedule`,`agent`,`hours`), call_mode(`FREE`,`DND`), call_mode_source(`instant`,`rule`,`default`), changed_at, note(상태 메시지 30자), note_until?(지나면 서버가 지움) |
| periods | id, weekday(1-7), period_no, kind(`class`,`break`,`lunch`,`after`), label, start_time, end_time. unique(weekday, period_no) |
| timetable | teacher_id, weekday, period_no. unique 세 컬럼 |
| calendar_days | date(PK), type(`holiday`,`use_weekday`), use_weekday? |
| calls | id(UUID), student_id, teacher_id, category(`question`,`consult`,`submit`,`etc`), status, auth_method(`qr`,`manual`,`device`), created_at, expires_at, level(0-3), next_escalation_at?, next_announce_at?, announce_count, responded_at?, later_minutes?, responded_device_id?, origin_device_id |
| deliveries | id, call_id, level, channel(`monitor`,`laptop`,`phone`), result(`sent`,`skipped`,`failed`), at, detail |
| push_subscriptions | id, device_id, type(`webpush`,`fcm`), endpoint_or_token(unique), p256dh?, auth?, created_at |
| availability_rules | id, teacher_id, weekday, start_time, end_time, valid_from, valid_to |
| slots | id, teacher_id, start_at, end_at, source_rule_id?, closed(bool). unique(teacher_id, start_at) |
| appointments | id(UUID), slot_id, student_id, note(최대 100자), status, created_at, decided_at?, reminded_at? |
| audit_log | id, at, actor_device_id?, action, target, detail(JSON, 학번 외 개인정보 금지) |

필수 제약
- `calls`: `UNIQUE(student_id) WHERE status='PENDING'` (부분 유니크 인덱스).
- `appointments`: `UNIQUE(slot_id) WHERE status IN ('REQUESTED','APPROVED')`.
- SQLite 연결마다 `journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout=5000`.

## 3. 핵심 로직

### 3.1 재실 판정 (`services/presence.py`)
순수 함수 `evaluate(now, override, schedule_ctx, signal, config) -> (status, source)`(재실)로 만든다. 위에서부터 처음 맞는 규칙을 쓴다.

| 순위 | 조건 | 상태 | source |
| --- | --- | --- | --- |
| 1 | 유효한 재실 override | override 값 | manual |
| 2 | 휴일, 주말, 근무 시간 밖 | AWAY | hours |
| 2a | 그 요일에 정한 결근(`teacher_absences`: 하루 종일 또는 정한 교시가 시작한 뒤) | AWAY | absence |
| 3 | 지금이 해당 교사의 수업 교시 | IN_CLASS | schedule |
| 3 | 점심 교시(`kind=lunch`) | AWAY | lunch |
| 4a | 노트북 신호를 한 번도 보낸 적 없음(트레이 앱을 안 씀) | PRESENT | schedule |
| 4 | 마지막 신호 90초 초과, suspended, locked | AWAY | agent |
| 5 | idle_seconds ≥ 900 | AWAY | agent |
| 6 | 그 밖 | PRESENT | agent |

상태는 사용자에게 재실·방해금지·부재중 세 가지로 보인다(2026-12-01). 값: `PRESENT`(재실), `IN_CLASS`(수업 중), `AWAY`(부재중). 호출 가능 여부(Free / 방해 금지)는 재실과 별개의 값이며 3.1.1에서 정한다. 방해 금지를 켜도 재실 자동 판정은 계속된다.

- 점심(3)은 2026-12-01 사용자 지시("점심시간은 기본 부재")로 넣었다. 점심 기본은 부재이고, 교사가 직접 '재실'을 누르면 점심이 끝나는 경계까지 유지된다. 점심에 PC를 5분 이상 쓰면 앱이 "학생 호출을 허용하시겠어요?"를 묻는다(아래). 같은 날 앞서 넣었던 사용 신호 자동 재실(3b)은 이 확인으로 바꿨다.
- 2a는 2026-12-01 사용자 지시("특정 요일 전체나 특정 교시 이후에 출근하지 않는 선생님은 부재중")로 넣었다. 관리자가 `/admin/roster`에서 선생님마다 요일(월~금)별로 "하루 종일" 또는 "N교시부터"를 정한다. 교사가 직접 재실을 누르면(1번) 다음 경계까지 그 전환이 우선한다. 저장하면 바로 다시 계산한다.
- 직전 교시 수업 안내(2026-12-01 사용자 지시): 쉬는 시간(`kind=break`)이고 바로 앞 교시가 그 교사의 수업이었으면 재실 표기는 그대로 두고, 서버가 학생·복도용 상태에 `after_class: true`를 붙인다. 재실이 시간표로만 정해진 경우(source `schedule`)에만 붙이고, 직접 재실을 누르거나 노트북 프로그램이 사용 중이면 붙이지 않는다. 복도 단말은 호출 전에 "이전 교시에 수업에 들어가셨던 선생님입니다. 아직 돌아오시지 않으셨을 수 있으니 참고해 주세요."를 한 번 더 보이고, 학생이 '호출하기'를 누르면 이어서 호출한다.
- 4a는 2026-12-01 사용자 지시("시간표에 맞추어 자동으로 재실/부재")로 넣었다. 트레이 앱이 없는 선생님은 근무 시간의 수업 아닌 칸에서 재실이다. 트레이 앱이 신호를 보내기 시작하면 4~6을 쓴다.
- override 만료: 설정 시각 이후 가장 가까운 교시 시작·종료 또는 근무 시작·종료(`WORK_START`, `WORK_END`) 시각. 남은 경계가 없으면 그날 23:59:59. 교사 화면의 "시간표대로"가 AUTO다.
- 노트북이 잠금 해제 상태에서 lock 또는 suspend로 **바뀌는 순간** `PRESENT` override만 지운다. 자리를 뜬 교사가 재실로 남지 않게 하기 위해서다. 이미 잠긴 상태에서 휴대폰으로 설정한 재실은 유지한다.
- `calendar_days`의 `use_weekday` 날짜는 주말이어도 근무일이며, 지정한 요일의 시간표를 쓴다.
- 재실의 `AUTO` 선택은 재실 override 삭제다.
- 재계산 시점: 신호 수신, override 변경, 10초 주기 스케줄러. 값이 바뀔 때만 `presence`를 갱신하고 이벤트를 보낸다.
- 호출 가능 조건: `status == PRESENT and call_mode == FREE`.
- "응답 어려움"(연속 2건 만료) 상태는 없앴다(사용자 지시 2026-12-01). `teachers.unresponsive`·`missed_streak` 열은 쓰지 않고 남겨 둔다.
- 호출에 "어려움"(`DECLINED`)으로 응답하면 서버가 그 선생님을 방해금지로 바꾼다(사용자 지시 2026-12-01, PC·휴대폰·웹 공통). 그때 기다리던 다른 호출은 `UNAVAILABLE`로 끝나고, 다시 받으려면 "재실"(방해금지 해제)을 누른다.
- 알려진 한계: 근무 시간에 노트북을 들고 회의에 가면 재실로 보인다. 수동 전환으로 해결한다.

#### 3.1.1 호출 가능 설정 (Free / 방해 금지)
`call_mode(now, call_override, rule, config) -> (mode, source)`. 위에서부터 처음 맞는 규칙을 쓴다.

| 순위 | 조건 | 결과 | source |
| --- | --- | --- | --- |
| 1 | 유효한 즉시 전환(`call_overrides`) | 그 값 | instant |
| 2 | 지금 교시에 대한 교사의 설정(`call_rules`) | 그 값 | rule |
| 3 | 그 밖 | FREE | default |

- 주간 설정: 교사는 요일×교시 칸(쉬는 시간, 점심, 방과 후 포함)마다 Free 또는 방해 금지를 고른다. 설정하지 않은 칸은 Free다.
- 본인 수업 칸은 "수업"으로 표시하고 바꾸지 않는다. 수업 중에는 설정과 관계없이 호출할 수 없다. 수업 시간에 호출을 받아야 하면 재실을 직접 켠다.
- 즉시 전환: 한 번 누르면 지금 유효한 값의 반대로 바뀐다. 기본 만료는 다음 교시 경계이고 "오늘 끝까지"도 고를 수 있다. "시간표대로"는 즉시 전환을 지운다. 만료 뒤에는 주간 설정으로 돌아간다.
- 즉시 전환은 재계산과 이벤트 발송까지 한 요청에서 처리한다. 누른 기기를 포함한 모든 화면에 2초 안에 반영한다. 서버 응답 전에는 바뀐 것으로 확정해 보여 주지 않으며, 실패하면 알린다.
- 방해 금지가 되는 순간(즉시 전환 또는 교시 시작) 그 교사의 대기 호출은 `UNAVAILABLE`로 끝낸다. 무응답 횟수에는 넣지 않는다.
- 학생 화면에는 "재실 · 호출불가"로 보여 준다. 이유는 공개하지 않는다. 예약 신청은 영향을 받지 않는다.

### 3.2 호출 상태 기계 (`services/calls.py`)
```
PENDING ─ 지금 나감 ─> ACCEPTED_NOW
        ─ 5분 후  ─> ACCEPTED_LATER
        ─ 어려움  ─> DECLINED
        ─ 학생 취소 ─> CANCELLED
        ─ TTL 경과 ─> EXPIRED
        ─ 방해 금지 전환 ─> UNAVAILABLE
```
- PENDING 외의 상태는 모두 종료 상태다.
- 전이는 `UPDATE calls SET ... WHERE id=? AND status='PENDING'`의 변경 행 수로 판정한다. 먼저 도착한 응답만 성공하고 나머지는 409.
- 생성 검사 순서와 오류 코드: 학생 차단(`student_blocked`) → 교사 호출 가능(`teacher_unavailable`) → 진행 중 호출(`call_in_progress`) → 재호출 대기(`cooldown`, `retry_after` 포함) → 일일 한도(`daily_limit`) → 교사 대기 한도(`teacher_busy`).
- 재호출 대기는 직전 호출이 끝난 시각부터 센다.
- 생성 후 재실 상태가 바뀌어도 대기 중인 호출은 유지한다. 방해 금지 전환은 예외다(3.1.1).

### 3.3 알림 단계 (`services/escalation.py`)
2026-12-01 사용자 지시: 교사 PC → 휴대폰 → 교무실 공용 화면. 각 단계에 30초(`ESCALATION_STEP_S`) 동안 응답이 없으면 다음 단계로 간다. 곧, PC 앱에 뜬 호출을 30초 동안 확인하지 않으면 교무실 화면에 **음성(TTS)과 함께** 뜬다("○○ 선생님, 학생이 기다리고 있습니다."). 음성은 화면 단계에서만 나고(`BOARD_TTS_MODE=immediate`, 기본) 그 전에는 읽지 않는다. PC 앱이 연결돼 있지 않은 선생님은 1단계가 건너뛰어져 호출이 오는 즉시 화면에 뜨고 음성이 난다(사용자 지시 2026-12-01: "교사 앱이 없으면 호출 수신 즉시"). 공용 화면의 "음성 시험" 버튼은 없앴고 음성은 늘 켜져 있다.

| 단계 | 채널 | 사용 가능 조건 |
| --- | --- | --- |
| 1 | 교사 PC 알림 창(트레이 앱) | 해당 교사의 `teacher_agent`가 SSE 접속 중 |
| 2 | 휴대폰 푸시 | 해당 교사의 FCM 토큰 또는 웹푸시 구독이 있음. 앱(FCM)을 먼저 쓰고, 없거나 실패하면 웹푸시. 발송(M6·M7b)이 생기기 전에는 항상 `skipped` |
| 3 | 교무실 공용 화면 | 해당 교무실의 `office_monitor` 또는 `board` 기기가 SSE 접속 중. 화면은 이 단계에 온 호출만 보이고, 음성 안내도 이 단계부터 센다 |

- 생성 즉시 단계 1부터 시도한다. 사용할 수 없는 단계는 `skipped`로 기록하고 바로 다음 단계로 간다.
- 전달에 성공하면 `next_escalation_at = now + 20s`. 응답이 없으면 다음 단계.
- 이전 단계의 표시는 닫지 않는다. 종료 상태가 되면 모든 채널에 `call.closed`를 보낸다.
- 세 단계가 모두 불가능해도 호출은 PENDING으로 두고, 학생에게 "선생님 기기에 연결되지 않았습니다"를 보여 준다.
- 교사의 모든 기기(트레이, 웹, 앱)는 생성 즉시 대기 호출 목록을 갱신한다. 소리·팝업은 해당 단계의 `call.alert`에서만 낸다.
- 스케줄러는 1초마다 DB에서 기한이 지난 항목을 처리한다. 타이머를 메모리에만 두지 않는다. 재시작 후에도 이어져야 하고, 같은 단계를 두 번 보내지 않아야 한다.

### 3.4 예약
상태: `REQUESTED → APPROVED | REJECTED`, `REQUESTED|APPROVED → CANCELLED`. `auto_approve`면 바로 APPROVED.

- 교사가 반복 규칙을 만들면 앞으로 14일치 slot을 생성한다. 매일 00:10에 연장한다.
- 수업 교시, 휴일과 겹치는 slot은 만들지 않는다.
- 일회성 slot 추가와 개별 slot 닫기를 지원한다.
- 신청 마감 30분 전, 학번당 진행 중 예약 3건.
- REJECTED, CANCELLED 후에는 slot이 다시 열린다.
- 예약이 있는 slot을 닫으면 먼저 확인을 받고 예약을 CANCELLED 처리한 뒤 학생에게 알린다.
- 시작 10분 전 알림은 `reminded_at`으로 한 번만 보낸다. 학생은 push를 구독한 경우에만 push를 받고, 아니면 앱 화면에 배너를 보여 준다.

## 4. 인증과 보안

### 4.1 토큰
- 32바이트 난수. DB에는 SHA-256 해시만 저장한다.
- 웹: `__Host-device` 쿠키(HttpOnly, Secure, SameSite=Lax, 180일). 트레이·모니터·교사 앱: `Authorization: Bearer`.
- 쿠키 인증의 POST/PUT/DELETE는 `Origin`이 `https://DOMAIN`인지 검사한다.
- 토큰과 개인정보를 URL 쿼리에 넣지 않는다.

### 4.2 학생 인증
비밀번호는 받지 않는다. 호출·예약 로직은 학번과 `auth_method`만 받는다.

| 위치 | 1순위 | 대체 | `auth_method` |
| --- | --- | --- | --- |
| 복도 Toss Front 2 | 카메라로 Stucare 앱의 개인인증 QR 인식 | 학번 5자리 입력 | `qr`, `manual` |
| 복도 StanbyME | (카메라 없음) | 학번 5자리 입력 | `manual` |
| 개인 휴대폰·태블릿·PC 웹 | (스캔할 카메라 없음) | 처음 한 번 학번 5자리 입력 | `device` |

**QR (`auth/stucare_qr.py`)**
- QR 내용 형식은 확인되지 않았다. 추측해서 구현하지 않는다. M0에서 사용자가 본인 QR을 직접 읽어, 시간을 두고 두 번 값이 같은지와 학번을 알아낼 수 있는지 확인하고 형식만 알려 준다(실제 값은 저장소에 넣지 않는다).
- 고정 값이고 학번이 들어 있으면: 서버의 파서가 학번을 뽑고 `STUDENT_ID_REGEX`로 검사한다.
- 고정 값이지만 학번을 알 수 없으면: 처음 한 번 학번을 함께 입력받아 QR 값의 HMAC과 학번을 연결하는 방안을 사용자에게 제안하고 승인 후 구현한다.
- 매번 바뀌고 해석할 수 없으면: Stucare 운영사의 확인 수단 없이는 쓸 수 없다. 보고하고 학번 입력만 쓴다.
- Stucare의 암호화나 서명을 풀려고 시도하지 않는다. Stucare 서버를 호출하지 않는다.
- QR 원문은 요청 본문으로만 보내고 저장하거나 로그에 남기지 않는다.
- QR 확인 호출은 교사 알림에 "QR 확인"을 작게 표시한다.

**학번 입력**
- 숫자 키패드로 5자리만 입력한다. 5자리가 되면 확인 버튼이 켜진다. 이름이나 다른 정보는 묻지 않는다.
- 개인 기기는 입력한 학번을 4.1의 기기 토큰에 연결한다. 학번당 개인 기기 3대(4번째는 가장 오래된 것 폐기, audit_log 기록), 기기당 학번 1개. `/me`에서 등록 해제.
- "공용 컴퓨터"(`shared=true`)는 세션 쿠키와 서버 1시간 만료. 3대 제한에서 제외.
- 본인 확인이 없다. 누구나 남의 학번을 넣을 수 있고, 개인 웹은 학교 밖에서도 가능하다. 장난 호출이 적다는 전제로 받아들이고 호출 제한, 학번 차단, 감사 기록, 필요할 때 `STUDENT_ALLOWED_CIDRS`로 대응한다.

### 4.3 교사와 장비 등록
- 관리자 CLI가 8자리 1회용 코드(24시간)를 만든다. 혼동 문자(0,O,1,I) 제외.
- 선생님 스스로 등록(사용자 승인 2026-12-29, 이름만으로 등록하던 2026-12-01 방식을 바꿈): 관리자가 학교 등록 코드를 열면(1~168시간, 여러 명이 같이 씀, 해시만 저장) 선생님이 PC 프로그램이나 휴대폰 웹(/teacher)에서 이름과 그 코드로 등록한다. `POST /devices/pair-by-name`은 코드로 학교를 정하고, 그 학교의 활성 교사 중 공백을 뺀 이름이 같은 사람을 찾는다. 코드가 없으면 403 `school_code_required`, 틀리거나 끝났으면 400 `invalid_school_code`, 이름이 없으면 404 `unknown_teacher`, 여럿이면 409 `ambiguous_name`(+`choices`). 틀린 시도는 4.4의 IP 한도를 쓴다. 관리자가 준 1회용 코드도 계속 쓸 수 있다. 관리자 권한이 있는 선생님은 웹·앱에서 1회용 코드로만 등록한다. PC 프로그램은 다시 등록하면 이전 PC가 폐기된다. 한계: 코드가 열려 있는 동안 코드를 아는 사람은 다른 선생님 이름으로 등록할 수 있으므로 짧게 열고, 기기 목록에서 확인한다.
- 휴대폰: 트레이 메뉴 "휴대폰 등록"이 10분짜리 1회용 코드를 발급해 QR과 문자로 보여 준다. 교사 앱에는 문자 코드를 입력하고 `client=app`으로 `teacher_app` 토큰을 받는다. 웹은 `teacher_web` 쿠키를 받는다.
- 모니터·복도 단말기·현황판: 장비별 코드로 등록한다.

### 4.4 속도 제한 (메모리, 설정 가능)
페어링의 실패한 시도는 IP당 10회/10분, 학생 기기 등록은 IP당 30회/10분, 복도 단말기 호출 생성 10회/분, 그 밖의 쓰기 기기당 30회/분. 학교는 IP를 공유하므로 IP 한도는 설정값으로 둔다.

### 4.5 개인정보
- 저장하는 학생 정보는 학번만. 이름 컬럼을 만들지 않는다. QR 원문은 처리만 하고 저장하지 않는다.
- 예약 `note`는 해당 교사와 해당 학생만 본다. 입력칸에 "민감한 내용은 적지 마세요"를 표시한다.
- 로그에는 학번을 `12***`처럼 가린다. 토큰, 코드, note는 로그에 남기지 않는다.
- 자동 삭제(사용자 승인 2026-12-29): 매일 서울 04시가 지나면 보관 일수(기본 365일, 학교마다 바꿀 수 있음)가 지난 호출·전달·예약 기록을 지운다. 감사 기록은 3년 두고, 그 안의 학번은 호출 기록과 같은 때에 지운다. 바로 지울 때는 `cli purge --before YYYY-MM-DD`(감사 기록은 지우지 않음).
- 전화번호는 받지 않는다. 미리 줄서기도 학번만 남긴다(사용자 승인 2026-12-29).
- `TTS_ENGINE=polly`이면 교사 이름과 학번이 든 안내 문장이 AWS Polly(같은 AWS 계정, 서울 리전)로 간다. 결과 음성은 저장하지 않는다.
- 한계: 학번만으로는 본인임을 확인할 수 없다(4.2).

## 5. API

공통: JSON, 경로 접두어 `/api`. 오류는 `{"error": {"code": "cooldown", "message": "한국어 안내", "retry_after": 120}}`. 상태 코드 400 형식, 401 미인증, 403 권한 없음, 404, 409 상태 충돌, 429 제한.

| 메서드와 경로 | 호출 주체 | 내용 |
| --- | --- | --- |
| GET /healthz | 누구나 | `{ok, db, scheduler}`. DB나 스케줄러(60초 넘게 멈춤)가 이상하면 503 |
| POST /students/register | 미인증 | `{student_id, shared}` → 쿠키 |
| POST /students/unregister | student | 현재 기기 폐기, 쿠키 삭제 |
| POST /devices/pair | 미인증 | `{code, label, client}` → `{device_kind, token?}` 웹은 쿠키, 앱·장비는 토큰 |
| POST /devices/pair-by-name | 미인증 | 교사 기기용 `{name, school_code, label, teacher_id?, client?: agent(기본)|web|app}` → `{device_kind, token?}`(web은 쿠키). 코드가 없으면 403 `school_code_required`, 틀리면 400 `invalid_school_code`. 관리자 권한이 있는 선생님은 web·app에서 403 `code_required`(코드로만). 이름이 겹치면 409 `ambiguous_name`과 `choices:[{teacher_id,name,office}]` |
| GET·PUT /admin/policy | admin | 학교 규칙(0.2). PUT은 넣은 값 전체로 바꾸고, 비운 값은 서버 기본값을 쓴다 |
| GET·POST·DELETE /admin/join-code | admin | 학교 등록 코드: 상태, 열기 `{hours: 1~168}` → `{code, expires_at}`(코드는 이때 한 번), 닫기 |
| GET /me | 모든 기기 | 역할과 연결 대상 |
| GET /offices | 등록 기기 | 교무실 목록 |
| GET /offices/{id}/teachers | 등록 기기 | `[{id, name, status, call_mode, callable}]` |
| POST /calls | student, kiosk | `{teacher_id, category, auth?}`. auth는 kiosk만: `{method:"qr", payload}` 또는 `{method:"manual", student_id}`. student는 토큰에서 결정 |
| GET /calls/{id} | 생성 기기, 해당 교사 | 상태 |
| POST /calls/{id}/cancel | 생성 기기 | 복도 단말기는 본문 `{student_id}`를 다시 받아 호출한 학번과 같아야 취소된다(`student_mismatch` 403, 시도는 분당 `RL_KIOSK_CALL_PER_MIN`) |
| GET /calls/history | 복도 단말기 | 이 단말기에서 서울 오늘 한 호출(최근 30건, 학번 없음) |
| POST /calls/{id}/respond | 해당 teacher 기기 | `{action: "now"|"later"|"decline", minutes?: 1~60}`. `minutes`는 `later`일 때만(빼면 5분). 응답과 호출 JSON에 `later_minutes`로 돌아가며 학생·복도 화면에 "N분 후에 나갑니다"로 보인다(2026-12-01 사용자 지시, 'N분 뒤 나가기') |
| GET /teacher/calls?status=pending | teacher | |
| POST /teacher/signal | teacher_agent | `{locked, suspended, idle_seconds}` |
| PUT /teacher/presence | teacher | `{status: "AUTO"\|"PRESENT"\|"AWAY"}` |
| PUT /teacher/call-mode | teacher | `{mode: "SCHEDULE"\|"FREE"\|"DND", until: "next_boundary"\|"end_of_day"}` |
| GET·PUT /teacher/call-rules | teacher | 주간 칸 설정 `[{period_id, mode}]` |
| POST /teacher/phone-code | teacher_agent | 휴대폰 등록 코드 |
| POST /push/subscriptions, DELETE /push/subscriptions | teacher_web, student_web | 웹푸시 구독 |
| POST /push/fcm, DELETE /push/fcm | teacher_app | `{token}` 등록, 해제 |
| GET /push/public-key | 등록 기기 | VAPID 공개키 |
| GET /teachers/{id}/slots?from=&to= | student | 빈 slot |
| POST /appointments | student | `{slot_id, note}` |
| GET /appointments/mine | student, teacher | |
| POST /appointments/{id}/cancel | 당사자 | |
| POST /appointments/{id}/decide | teacher | `{approve: bool}` |
| GET·POST·DELETE /teacher/availability | teacher | 반복 규칙 |
| POST /teacher/slots, POST /teacher/slots/{id}/close | teacher | |
| PUT /teacher/settings | teacher | `{auto_approve}` |
| GET /stream | 모든 기기 | SSE |
| GET /snapshot | 모든 기기 | SSE의 `snapshot`과 같은 내용(polling 대체용) |

모든 객체 접근은 "이 토큰의 주인이 이 객체의 당사자인가"를 서버에서 검사한다.

### 5.1 SSE
- 연결 직후 `snapshot` 1건(해당 기기가 볼 전체 상태). 이후 변경 이벤트. 재연결하면 snapshot을 다시 받으므로 재전송 로직은 만들지 않는다.
- 이벤트: `snapshot`, `presence.changed`, `call.created`, `call.alert`(해당 단계에서 소리·팝업), `call.closed`, `appointment.changed`.
- 20초마다 주석 줄 keepalive. 클라이언트는 45초 동안 아무것도 없으면 재연결한다. 재연결 간격은 1, 2, 4, 8, 16, 30초.
- 구독 범위: monitor/board는 자기 교무실, teacher는 자기 것, student는 현황과 자기 호출·예약, kiosk는 현황과 자기가 만든 호출.
- 구독자별 큐 크기를 제한하고 넘치면 연결을 끊는다.

## 6. 화면

공통: 한국어, 상태는 색과 글자를 함께 표시, 터치 대상 최소 48px.

### 6.0 디자인: GCFL Archive 모바일 앱 기준
기준 저장소: `ddagebi07/gcflarchive-app-android`(공개, 2026-10-16 커밋 `bc47737`에서 확인). `student/.../ui/Theme.kt`, `ui/Components.kt`, `app/src/main/res/`를 보고 맞춘다. 학생 웹, 복도 화면, 교사 웹·앱에 같은 토큰을 쓴다. 코드를 가져오지 않고 값과 배치를 `web/src/theme/`의 CSS 변수와 React 컴포넌트로 옮긴다. 아카이브 로고, 교표, 앱 이름은 넣지 않는다.

| 토큰 | 밝게 | 어둡게 |
| --- | --- | --- |
| primary | `#3182F6` | `#3485FA` |
| primary-text | `#2272EB` | `#449BFF` |
| primary-tint | `#E8F3FF` | `#202C4D` |
| bg | `#F2F4F6` | `#17171C` |
| surface | `#FFFFFF` | `#202027` |
| surface-raised | `#F2F4F6` | `#2C2C35` |
| border / border-strong | `#E5E8EB` / `#D1D6DB` | `#2C2C35` / `#3C3C47` |
| text-strong / text / text-secondary | `#191F28` / `#333D4B` / `#6B7684` | `#FFFFFF` / `#E4E4E5` / `#9E9EA4` |
| danger / danger-tint | `#D22030` / `#FFEEEE` | `#F04251` / `#3C2020` |
| 배지 success (바탕/글자) | `#F0FAF6` / `#027648` | `#153729` / `#16BB76` |
| 배지 warning | `#FFF9E7` / `#A66300` | `#3D2D1A` / `#FFB134` |
| 배지 neutral | `#F2F4F6` / `#4E5968` | `#2C2C35` / `#C3C3C6` |

- 글꼴: Pretendard GOV 가변 글꼴(SIL OFL 1.1)을 웹에 포함하고 라이선스 파일을 함께 둔다. 굵기 400·500·600·700.
- 모서리: 카드 20px, 버튼 14px, 입력칸 12px, 아이콘 타일 16px, 배지·칩은 알약 모양.
- 카드: 회색 바탕 위 흰 카드. 테두리와 그림자 없음. 안쪽 여백 16px, 카드 사이 12px.
- 버튼: 최소 높이 48px(주요 동작 52px). 상단 바는 바탕색과 같은 색, 제목은 굵게.
- 목록 행: 높이 56px 이상, 좌우 20px, 원형 아이콘 칩 38px, 오른쪽 화살표.
- 세부 내용과 동작은 하단 시트로 연다(교사 선택 → 상태, 호출, 예약).
- 본문 최대 폭 760px. 6.1의 1024px 이상 3단 배치는 가운데 본문에 이 폭을 적용한다.
- 화면 모드: 시스템, 밝게, 어둡게.
- 학생 하단 탭: 홈 / 예약 / 더보기. 홈은 위에 "<학번>님, 반가워요!"와 알림 버튼, 진행 중 호출·다가오는 예약 카드, 교무실 4칸 타일, 교사 목록 순서.
- 교사 하단 탭: 홈(Free/방해 금지 전환, 대기 호출) / 시간표 / 예약 / 더보기.
- 상태 색: 재실 success, 수업 중 primary, 부재 neutral, 호출불가 danger. 글자를 항상 함께 쓴다.

### 6.0.1 화면 목록

| 경로 | 사용자 | 내용 |
| --- | --- | --- |
| /start | 학생 | 학번 5자리 입력, 공용 컴퓨터 선택, 저장 항목 안내 |
| / | 학생 | 교무실 탭, 교사 목록(상태, 호출·예약 버튼) |
| /calls/:id | 학생 | 대기 시간, 취소, 결과 |
| /teachers/:id/book | 학생 | 날짜, 시간대, 용건 |
| /me | 학생 | 내 예약, 알림 구독, 기기 등록 해제 |
| /teacher | 교사 휴대폰 | 맨 위에 Free/방해 금지 큰 전환 버튼과 만료 시각, 재실 전환, 상태 메시지(예: 회의 중, 13시 복귀. 자동 지울 시각 선택), 대기 호출 응답 |
| /teacher/schedule | 교사 | 요일×교시 격자. 칸을 눌러 Free/방해 금지 전환, 수업 칸은 잠금, 저장 즉시 반영 |
| /teacher/appointments | 교사 | 승인, 거절, 시간대 관리, 자동 승인 |
| /teacher/pair | 교사 | 휴대폰 등록, 홈 화면 추가 안내, 알림 허용 버튼 |
| /kiosk | 복도 | (교무실 선택란은 없다. 단말이 등록된 교무실의 선생님만 보이고 다른 교무실 선생님은 업무로 찾기에서 안내한다, 2026-12-01 사용자 지시) 현황 → 교사 선택 → 용건 → QR 인식(아래에 "학번으로 입력" 버튼) → 확인 → 결과. 30초 무조작 시 초기화. 학번은 다섯 자리 모두 보임(2026-12-01 사용자 지시). 결과 창은 5초 뒤 저절로 닫히고 아래 막대가 차오름. 호출 뒤 '선생님께 알렸어요' 창은 15초 뒤 저절로 닫히고 '닫기'로도 닫는다. 호출은 그대로 기다리며, 선생님이 응답하면 처음 화면에서 결과 창을 띄운다(2026-12-01 사용자 지시). 배치도는 자리가 있는 곳만 잘라 화면을 최대한 채우고, 화면 비율에 맞춰 가로·세로를 최대 1.6배까지 따로 늘린다(2026-12-01 사용자 지시). 선생님이 호출을 받을 수 없으면(부재·방해금지·수업 중) 안내 창에 '처음으로'와 '돌아오시면 불러 주세요'가 있다. 미리 줄서기(화면 이름 '돌아오시면 불러 주세요')는 학번만 받아 그 선생님 기기(교사 웹·앱·노트북 프로그램)에만 보이고, 선생님이 '확인'을 누르거나 그날 자정이 지나면 지운다. 교사 웹에서는 '교실로 부르기'로 학급 전자칠판에 바로 부를 수 있다(전화번호 없앰, 사용자 승인 2026-12-29). 맨 위에 '선생님으로 찾기'(기본, 자리 배치도)와 '업무로 찾기' 탭. 업무로 찾기는 관리자가 `/admin/duties`에서 정한 분류별 주요 업무를 보여 주고, 고르면 담당 선생님 화면을 연다. 담당이 여럿이면 고르게 하고, 다른 교무실 선생님이면 'O교무실(위치)의 OOOT께 방문하세요'라고 안내한다(교무실 위치는 명단 화면, 2026-12-01 사용자 지시). 30초 무조작이면 선생님으로 찾기로 돌아간다. 오른쪽 위 '호출내역' 버튼은 이 단말기에서 오늘 한 호출(선생님·시각·용건·상태, 학번은 안 보임)을 열고, 기다리는 호출은 호출할 때 쓴 학번 5자리를 다시 눌러야 취소된다(2026-12-01 사용자 지시). '선생님께 알렸어요' 창의 취소도 같은 방식이다. 카메라가 없거나 `AUTH_QR_ENABLED=false`면 바로 학번 키패드 |
| /board | StanbyME | 교사용 호출 표시. 표시 전용, 큰 글씨. 어떤 화면 크기에서도 스크롤 없이 한 화면에 맞춤(배치도는 비율 유지, 글자는 배치도 폭에 비례). 호출이 없으면 자리 배치도. 서버가 `call.announce`를 보내면 "○○ 선생님, 학생이 기다리고 있습니다"를 음성으로 읽음(학번은 읽지 않음, 문구 통일 2026-12-01). 조건은 `BOARD_TTS_MODE`(기본 `immediate`: 호출이 화면 단계에 오는 순간 한 번. 1분 뒤 다시 울리는 방식은 없앴다, 2026-12-01 사용자 지시). 화면은 호출 하나에 한 번만 읽고, 기기에 한국어 음성이 없어도 화면에 안내 글자를 띄우지 않고 개발자 도구 콘솔에만 남긴다(2026-12-01 사용자 지시). 음성은 `TTS_ENGINE`으로 고름: `polly`면 서버가 AWS Polly 신경망 음성(Seoyeon)으로 mp3를 만들어 보내고(`GET /api/board/tts/calls/{id}`, 저장·로그 없음, 사용자 선택 2026-12-01), 실패하거나 `browser`면 기기에 있는 음성 가운데 더 자연스러운 것(신경망·온라인 음성)으로 읽음 |
| /admin/devices | 관리자 | 학교 등록 코드 열기·닫기(2026-12-29). 등록 코드 발급(선생님·복도·교무실 공용·관리자), 코드는 한 번만 보여 줌(저장·로그 없음, 캐시 금지). 기기 목록과 폐기(자기 기기는 불가) |
| /admin/schedule | 관리자 | 선생님 시간표·교시·학사일정 CSV 내려받기와 올리기(형식은 10장). 올리면 추가·변경·삭제 미리 보기 후 "반영". 엑셀 CSV(CP949)도 받음. 반영하면 재실을 바로 다시 계산 |
| /admin/roster | 관리자 | 선생님에게 관리자 권한 주기·빼기, 교무실·선생님 추가, 이름 바꾸기, 교무실 옮기기, 끄기·켜기(지우지 않음). 활성 선생님 이름은 서로 달라야 함. 끄거나 옮기면 자리 배치에서 빠지고 기다리는 호출은 UNAVAILABLE |
| /admin | 관리자 | 교무실별 자리 배치 위지윅 편집: 상자 끌기, 교사 책상은 크기 고정(가로 10%×6%, 세로 6%×10%. 한 교무실에 수십 명이 들어가도록 2026-12-01 사용자 지시로 줄임, 저장된 큰 책상은 마이그레이션이 가운데를 지키며 줄임)·90도 회전(의자 쪽 표시), 이름표 상자는 크기 바꾸기, 여러 상자 고르기(Shift·Ctrl 클릭, 빈 곳에서 끌기, Ctrl+A)와 묶음 이동, 다른 상자의 왼쪽·가운데·오른쪽(위·가운데·아래) 선에 달라붙기와 안내선(Alt는 격자만)(2026-12-01 사용자 지시), 저장하면 복도·교무실 화면에 바로 반영. 배치가 없으면 이름순 격자 |

- 시각은 모든 화면에서 24시간제(예: 13:05). 글꼴은 Pretendard GOV(분할본을 서버가 직접 제공).
- 모든 화면에서 선생님 이름은 이름 뒤에 "T"를 붙여 보인다(예: 김철수T, 2026-12-01 사용자 지시). 음성 안내는 "○○ 선생님"으로 읽는다.
- 1280×800(복도 단말기)에서 스크롤 없이 주요 동작이 가능해야 한다.
- 30명 교무실도 읽히도록 교사 목록은 격자 배치와 상태 필터를 쓴다.
- iOS 웹푸시는 홈 화면에 추가한 웹앱에서, 버튼을 눌러 권한을 요청해야 한다. 알림을 누르면 `/teacher`가 열린다.
- 홈 화면 웹앱은 Safari와 저장소가 다를 수 있으므로, 교사 휴대폰은 "홈 화면 추가 → 그 안에서 코드 입력" 순서로 안내한다.
- push 본문은 학번과 용건 종류만. 응답이 404 또는 410이면 구독을 삭제한다.

### 6.1 학생 웹: PC 화면
같은 React 앱 하나로 만든다. PC용 별도 코드베이스를 두지 않는다.

| 화면 폭 | 배치 |
| --- | --- |
| 600px 미만 | 한 열, 하단 탭(홈, 예약, 더보기) |
| 600~1023px | 교사 목록 2열 격자, 하단 탭 |
| 1024px 이상 | 왼쪽 메뉴(홈, 예약, 더보기), 가운데 교사 격자, 오른쪽 패널에 진행 중 호출과 다가오는 예약 |

- PC에서는 교사 이름 검색, 상태 필터, 예약용 주간 시간표 보기를 제공한다.
- 키보드만으로 학번 입력, 호출, 예약을 끝낼 수 있어야 한다. 포커스 표시를 지우지 않는다.
- 마우스를 올려야만 보이는 기능을 만들지 않는다.
- 호출 결과는 화면 안 알림과 탭 제목 변경으로 보여 준다. 브라우저 알림은 사용자가 켠 경우에만 쓴다.
- 지원 대상: 최신 Chrome, Edge, Safari, Firefox.

### 6.2 웹뷰 대비
- 모든 기능은 같은 도메인 안의 SPA 이동으로 동작한다. 새 창, `alert`·`confirm`, 파일 다운로드에 의존하지 않는다.
- 뒤로 가기는 브라우저 history로 처리해 Android 뒤로 가기 버튼과 맞게 한다.
- `viewport-fit=cover`와 safe area 여백을 적용한다.
- 알림은 `web/src/notify/`의 인터페이스 뒤에 둔다. 구현은 `webpush`와 `none` 두 가지이고, `PushManager`가 없으면 `none`으로 두고 화면 안 알림만 쓴다.
- Android WebView와 iOS WKWebView는 웹푸시를 받지 못하는 것을 전제로 한다. 앱에서 백그라운드 알림이 필요하면 네이티브 푸시(FCM, APNs)와 브리지를 별도 단계로 설계한다.
- 웹뷰 앱은 쿠키가 앱 재시작 뒤에도 유지되는지 시험한다. 브라우저의 등록 정보는 앱으로 넘어오지 않으므로 앱에서 학번을 다시 입력한다.
- 학생용 앱 제작은 이번 범위가 아니다.

### 6.3 교사 휴대폰 앱 (`mobile-teacher/`)
- Capacitor로 만든다. `web/`의 교사 화면을 앱에 포함해 빌드하고, 원격 웹 주소를 그대로 띄우지 않는다.
- 기능: 코드로 등록, Free/방해 금지 즉시 전환(첫 화면), 재실 전환(자동·재실·부재), 시간표 격자 설정, 대기 호출 목록과 3가지 응답, 예약 승인·거절, 시간대 관리, 알림 설정 안내.
- 인증: 쿠키 대신 `Authorization: Bearer`. 토큰은 Android Keystore, iOS Keychain을 쓰는 보안 저장소에 둔다.
- 서버 CORS는 앱의 출처(설정한 Capacitor origin)만 허용한다.
- `EventSource`는 인증 헤더를 못 보내므로 앱에서는 fetch 스트리밍 방식 SSE를 쓴다. 앱이 다시 앞에 오면 `/api/snapshot`을 부른다.
- 푸시: `@capacitor/push-notifications`. 알림 본문에는 "학생 호출"과 용건 종류만 넣고 학번은 앱이 서버에서 가져온다. FCM에는 `call_id`만 데이터로 보낸다.
- Android: 알림 채널 `calls`(중요도 높음), Android 13 이상 알림 권한 요청, FCM high priority. 교사에게 배터리 최적화 예외 설정을 안내한다.
- 알림을 누르면 해당 호출 화면이 열린다. 알림 위의 응답 버튼은 네이티브 코드가 필요하므로 이번 범위에서 뺀다.
- 이미 끝난 호출의 알림을 누르면 결과 상태를 보여 준다.
- 로그아웃 또는 기기 폐기 시 토큰과 FCM 등록을 삭제한다.
- 배포: Android는 서명한 APK를 직접 전달한다. 서명 키는 git에 넣지 않고 안전한 곳에 백업한다.
- iOS: 빌드에 macOS와 Xcode가 필요하고, 원격 푸시에는 유료 Apple Developer Program(연 99 USD)이 필요하다. 배포 방식(TestFlight 등)을 정하기 전에는 iPhone 교사는 홈 화면 웹앱과 웹푸시를 쓴다.
- `google-services.json`, APNs 키, Firebase 서비스 계정 키는 커밋하지 않는다. Firebase 프로젝트와 유료 계정 생성은 사용자가 한다.

## 7. Windows 트레이 앱

### 7.1 동작
2026-12-01 사용자 지시로 고쳤다. 계획과 질문은 `docs/TOOLBAR_PLAN.md`.

- 작업표시줄 알림 영역의 아이콘 하나(macOS 메뉴 막대 아이콘처럼). 화면에 늘 떠 있는 막대는 만들지 않는다.
- 아이콘은 원형 세 색: **청(재실, 호출 가능) · 적(방해 금지, 그리고 수업 중처럼 호출할 수 없는 재실) · 회(부재)**. 서버 연결이 끊기면 회색 테두리만 있는 빈 원. 색 값은 6.0 토큰(`primary`, `danger`, `text-secondary`)을 쓴다.
- 부재중 알림(응답하지 못하고 끝난 호출 중 아직 확인하지 않은 것)과 대기 호출이 있으면 원 가운데에 그 개수를 숫자로(10 이상은 "9+").
- **왼쪽 클릭: 아이콘 위에 작은 팝업.** 맨 위의 탭 **상태 · 호출 · 설정** 셋을 눌러 오간다(2026-12-01 사용자 선택). 상태: 재실·방해 금지·부재·시간표대로 버튼과 상태 메시지. 호출: 대기 호출과 응답 버튼, 오늘 부재중 알림 목록(이 탭을 열면 확인한 것으로 침). 설정: 알림음, 시작 시 자동 실행, 시간표 설정 열기, 휴대폰 등록, 서버 연결·버전. 팝업 밖을 누르면 닫힌다.
- **Free ↔ 방해 금지 단축키:** Ctrl+Alt+D(변경 가능, `RegisterHotKey`).
- 오른쪽 메뉴: 현재 상태와 이유(비활성 항목), 팝업 열기, 종료.
- 30초마다, 그리고 잠금·해제·절전·복귀 즉시 신호를 보낸다.
- `call.alert`(1단계)를 받으면 아이콘 근처에 응답 버튼 3개가 있는 항상 위 알림 창과 알림음. Windows 기본 알림(토스트)은 집중 모드에 막힐 수 있어 기본으로 쓰지 않는다. `call.closed`면 알림 창을 닫는다.
- 버튼은 요청만 보낸다. 서버 응답 전에는 바뀐 것으로 확정해 보여 주지 않는다(3.1.1).
- **N분 뒤 나가기(사용자 지시 2026-12-01):** 호출 카드의 고정 "5분 후" 대신 "[5 분 뒤] [나가기]"로 선생님이 분(1~60, 마지막에 쓴 값을 기억)을 정한다. 요청은 `{action:"later", minutes}`이고 서버가 `minutes`(없으면 5)를 받아 학생 화면에 "N분 후에 나갑니다"를 보인다. 알림 창은 포커스를 받지 않으므로 화살표(누르고 있으면 빨라짐)로 고르고, 직접 입력은 팝업에서 한다.
- **수업 중 표시와 미리 줄서기(사용자 지시 2026-12-01):** 시간표에 수업 장소가 있으면 상태를 "1-1 수업 중"으로 보인다(서버의 `class_place`). 호출 탭에 "미리 줄선 학생 N명" 목록(학번, 시각)과 [확인] 버튼이 있고, 누르면 서버가 그 행을 지운다. 목록은 snapshot과 `waitlist.changed`(서버에서 다시 읽음)로 받는다(전화번호 없앰, 2026-12-29).
- **다음 교시 수업 알림(사용자 지시 2026-12-01):** 서버가 수업 시작 `TC_CLASS_NOTICE_LEAD_MIN`분(기본 3, 0이면 끔) 전에 그 교시 수업이 있는 교사의 PC 앱에 `class.upcoming`을 한 번 보낸다. 앱은 "곧 수업이 있어요 / 3분 뒤(10:00) 2-3 수업이 있어요."(장소가 시간표에 없으면 수업이 있다는 사실만) 작은 창을 알림음과 함께 띄우고 30초 뒤 닫는다. 판정은 서버, 앱은 보여 주기만 한다.
- **점심 호출 허용 확인(사용자 지시 2026-12-01):** 점심(부재)에 교사가 PC를 연속 `TC_LUNCH_ASK_AFTER_MIN`분(기본 5, 0이면 끔) 쓰면(마지막 입력 2분 이내·잠금 아님·신호 90초 이내, 입력이 2분 넘게 끊기면 처음부터 다시) 서버가 그 교사 PC 앱에 `lunch.ask {teacher_id, until}`을 점심마다 한 번 보낸다. 앱은 "학생 호출을 허용하시겠어요?" 창에 [허용]/[아니요]를 둔다. 허용은 `PUT /presence`로 재실 전환(점심이 끝날 때까지), 아니요는 부재 유지이며 이번 점심에는 다시 묻지 않는다. 판정·횟수는 서버가 정한다.

### 7.2 Windows 신호
- 유휴 시간: `GetLastInputInfo`와 `GetTickCount`(32비트 넘침 처리).
- 잠금: 숨은 창에서 `WTSRegisterSessionNotification`, `WM_WTSSESSION_CHANGE`.
- 절전: `WM_POWERBROADCAST`의 suspend, resume. 절전 신호는 못 보낼 수 있으므로 서버의 90초 시간 초과가 최종 안전장치다.
- 입력 내용, 실행 프로그램, 창 제목, 위치는 수집하지 않는다.

### 7.3 배포
- "시간표 설정 열기"는 트레이 앱이 휴대폰 등록과 같은 API로 1회용 코드를 발급해 `/teacher/schedule`을 브라우저로 연다. 코드는 URL fragment로 전달하고 한 번 쓰면 폐기한다.
- 토큰은 keyring(Windows 자격 증명 관리자). 설정 파일은 `%APPDATA%\TeacherCall`.
- 중복 실행 방지 잠금. 더 높은 빌드 번호가 나중에 켜지면 낮은 번호(번호를 안 남긴 옛 시험판 포함)를 끝내고 넘겨받고, 같거나 낮은 번호가 나중에 켜지면 물러난다(`agent.build`에 번호를 적는다). 자동 실행은 HKCU Run 키 하나이고 기본 켬이다. 켤 때마다 현재 exe 경로로 맞추고, 다른 이름의 옛 Run 값과 시작프로그램 폴더의 옛 바로 가기는 지운다.
- `build.ps1`과 GitHub Actions(Windows 실행기): Nuitka로 컴파일한 exe. 서명 없는 exe는 SmartScreen이나 백신이 막을 수 있다. 시범 노트북 1대에서 먼저 확인한다. 보안 기능을 끄는 방식으로 해결하지 않는다.
- 자동 업데이트(사용자 지시 2026-12-01): main 병합 때 GitHub Actions가 빌드 번호(실행 번호)를 넣은 exe를 GitHub Release(`agent-b<번호>`)로 올리고, 서버가 10분마다(`deploy/fetch-agent.sh`) SHA-256을 확인해 받아 둔다. PC는 시작 20초 뒤와 1시간마다 서버 `GET /api/agent/latest`를 보고 새 빌드면 `GET /api/agent/download`로 받아(해시 확인) `%APPDATA%\TeacherCall\update`에 둔다. 호출이 없고 팝업이 닫혀 있고 PC를 10분 안 썼을 때, 아니면 다음 시작 때 `CatchTeacher.exe`를 `.old`로 바꾸고 새 파일을 그 자리에 둔 뒤 다시 띄운다. 설정에서 끌 수 있다. 개발 실행(빌드 0)은 하지 않는다. 교사 PC는 이 서버에만 닿으면 된다.
- Windows 전용 호출은 `win_signals.py`(와 그것을 쓰는 창 코드)에 모으고, 나머지는 Linux에서도 테스트되게 한다.

## 8. 교무실 모니터 (Zero 2 W)
- X 데스크톱 없이 pygame 전체 화면(SDL KMS/DRM). 실제 장비에서 동작을 먼저 확인한다.
- 평상시: 시각, 교무실 이름, 교사 상태 요약. 호출 시: 교사 이름, 학번, 용건, 경과 시간을 크게. 여러 건이면 오래된 순 목록.
- `call.alert`(단계 3)에서 알림음 1회.
- 연결이 끊기면 화면에 크게 표시하고, 오래된 호출 정보는 지운다.
- 번인 방지: 평상시 화면 위치를 몇 분마다 조금 옮긴다. 근무 시간 밖에는 어둡게.
- systemd `Restart=always`, 전용 사용자(video, audio, render 그룹), 토큰 파일 권한 600.
- 메모리 목표 150MB 이하. 화면은 변경 시와 1초마다만 다시 그린다.
- 1280×720 이하에서도 읽히게 해상도에 비례해 배치한다.

## 9. 복도 단말기와 StanbyME

### 9.1 Toss Front 2
- 먼저 확인: `adb shell getprop ro.build.version.sdk`, `adb shell wm size`, `adb shell dumpsys package com.google.android.webview`(설치된 WebView는 `dumpsys webviewupdate`로 확인).
- WebView 앱: 전체 화면, 화면 항상 켜기, 허용 도메인만 로드, 부팅 후 자동 실행(또는 런처로 지정), 뒤로 가기 무시, 연결 오류 시 재시도 화면.
- 화면 고정은 lock task 모드를 시험한다. 기기 소유자 설정 등 되돌리기 어려운 작업은 실행 전에 사용자에게 설명하고 승인받는다.
- 전면 카메라로 QR을 읽는다. WebView가 아니라 네이티브(CameraX + ZXing)에서 읽고, 읽은 문자열만 JavaScript 브리지로 넘긴다. 브리지는 허용 도메인의 페이지에만 연결한다. 영상은 저장·전송하지 않는다. 마이크와 NFC는 쓰지 않는다.
- 카메라는 QR 단계에서만 켜고, 휴대폰 화면 반사와 거리를 실제로 시험한다.
- 설치한 시스템(리니지OS GSI)에서 카메라가 동작하는지는 미확인이다. M0에서 가장 먼저 확인한다. 안 되면 USB 바코드 스캐너(키보드 입력 방식) 또는 순정 펌웨어 대안을 보고하고 결정받는다. 그 전까지는 학번 입력만 쓴다.
- adb 디버깅은 설치 후 끄고, 포트가 노출되지 않게 한다.

### 9.2 StanbyME Gen1 (시범 이후)
- 내장 브라우저에서 `/board`를 연다. 확인 항목: 쿠키 유지, SSE 유지, 8시간 표시 시 절전, 알림음 자동 재생, 재부팅 후 절차.
- SSE가 끊기면 `GET /api/snapshot`을 10초마다 부르는 기능을 `/board`에 넣는다. polling 중인 기기도 최근 25초 안에 요청했으면 단계 1에서 사용 가능으로 본다.
- 확인 실패 시 대안은 별도 장비다. 구현을 억지로 맞추지 않는다.

## 10. 데이터 가져오기와 관리 CLI

CSV는 UTF-8(BOM 허용, 엑셀의 CP949도 받음). 머리글은 한국어이고 표 모양은 학교에서 쓰는 모양과 같다(2026-12-01 사용자 지시로 바꿈). 아래 값은 형식 예시다.

```
offices.csv     교무실
teachers.csv    선생님,교무실                      예) 홍길동,교무실A
periods.csv     요일,교시,시작,끝                  예) 월~금,1,09:00,09:50 / 월~금,점심,12:50,13:40
timetable.csv   선생님,월,화,수,목,금              예) 홍길동,1 3,2,,5 6,  또는  홍길동,1(1-1:국어) 3(2-5),2(1-3),,,
calendar.csv    날짜,운영                          예) 2027-05-05,휴일 / 2027-05-08,월요일 시간표
```

- 교시표의 요일은 `월`, `월~금`, `월수금`, `평일`, `매일`처럼 쓴다. 교시 칸이 숫자면 수업(`N교시`), `점심`은 점심, `방과 후`는 방과 후, 그 밖의 글(조회, 쉬는 시간 등)은 쉬는 시간이다. 칸 순번(`period_no`)은 요일마다 시작 시각 순으로 서버가 매긴다.
- 시간표는 선생님 한 줄에 요일 칸(토·일은 필요할 때만)을 두고, 칸에는 수업하는 교시 번호를 띄어쓰기나 쉼표로 나눠 적는다. 빈 칸은 수업 없음.
- 시간표 칸의 괄호 안은 수업하는 곳(학급 등, 선택)이다(2026-12-01 사용자 지시). 수업 중인 교사는 화면에 '1-1 수업 중'으로 보인다(`class_place`). 괄호 안 첫 `:` 뒤는 과목이다(`1(1-1:국어)`, 장소 없이 `3(:수학)`, 2026-12-01 사용자 승인). 과목은 `timetable.subject`(30자까지)에 저장해 학급 전자칠판 시간표에 쓴다. 괄호 안에 `:`가 없으면 예전처럼 장소만이다. 교사마다 '시간표 이름'(`teachers.timetable_name`)을 두면 시간표 파일의 짧은 이름(예: '티파니')을 명단의 풀네임('티파니 존스')과 맞춘다.
- 학사일정의 운영은 `휴일` 또는 `월요일 시간표`(줄여서 `월`)다. 적지 않은 날은 월~금 근무.
- 학교의 학급별 시간표 한글 파일(hwpx, '학반 시간표' 표가 학급마다 하나)도 `/admin/schedule`에 올릴 수 있다(2026-12-01 사용자 지시). 서버가 표마다 요일 머리글과 교시 줄을 찾아 칸의 마지막 줄을 교사, 나머지를 과목으로 읽고 교사별 시간표 CSV로 바꾼 뒤 기존 미리 보기로 넘긴다. 교사 줄이 없는 칸(창체 등)은 그 학급 담임(표 위 '1-1 이름')의 수업으로 본다(사용자 결정, 화면에서 끌 수 있음). 수업하는 곳은 그 학급, 과목은 칸의 교사 줄 위 글이다(`1(1-1:국어)`, 합반에서 과목이 다르면 `/`로 잇는다). 명단에 없는 이름은 화면에서 '새로 추가'(교무실 선택) 또는 '명단의 선생님과 같은 사람'(시간표 이름으로 연결)을 골라 한꺼번에 반영한다. 같은 시각 여러 학급(합반)은 한 번만 센다. 원본 파일은 저장하지 않는다.
- 예전 영어 머리글 양식(`name`, `weekday,period,kind,label,start,end`, `teacher,weekday,period`, `date,type,use_weekday`)도 그대로 받는다. 내려받기는 새 양식이다.
- 실제 시간표 파일을 받으면 먼저 열어 구조를 보고, 위 형식으로 바꾸는 변환 스크립트를 따로 만든다. 열 의미를 추측하지 않는다.
- `periods.csv`에는 쉬는 시간, 점심, 방과 후도 넣는다. 교시를 다시 가져오면 시간표는 교시 번호로 새 칸에 옮기고, 쓰던 교시 번호가 없어지면 오류로 알린다. 영향받는 `call_rules`를 dry-run에 표시한다.
- 동명이인은 가져오기를 중단하고 알린다.
- 가져오기는 `--dry-run`에서 추가·변경·삭제 목록을 보여 주고, 전체가 유효할 때만 한 트랜잭션으로 반영한다.
- 실제 교사 명단과 시간표는 git에 넣지 않는다.
- periods, timetable, calendar는 관리자 웹 `/admin/schedule`에서도 같은 형식으로 올리고 내려받는다(2026-12-01). 교무실·선생님 명단은 CSV로 올리면 빠진 사람이 꺼지므로 웹에서는 `/admin/roster` 화면으로만 고친다.

```
python -m app.cli init-db
python -m app.cli import offices|teachers|periods|timetable|calendar FILE [--dry-run]
python -m app.cli pair-code teacher "이름"
python -m app.cli pair-code monitor|kiosk|board "교무실"
python -m app.cli pair-code school
python -m app.cli devices list|revoke ID
python -m app.cli student block|unblock 학번
python -m app.cli purge --before 2027-02-28 [--dry-run]
python -m app.cli offsite upload FILE s3://버킷/경로
python -m app.cli offsite download s3://버킷/경로/파일 FILE
```

## 11. 배포 (EC2)

AWS 자원 생성, 도메인 변경, 과금이 생기는 작업은 사용자가 직접 하거나 명시적으로 승인한 뒤에 한다.

| 항목 | 설정 |
| --- | --- |
| 인스턴스 | t4g.micro, Ubuntu 24.04 arm64, 서울 |
| 디스크 | gp3 20GB, 암호화 |
| 주소 | Elastic IP + 도메인 A 레코드 |
| 보안 그룹 | 80, 443 전체. 22는 열지 않고 SSM 접속, 불가하면 본인 IP만 |
| 메타데이터 | IMDSv2 필수 |
| 비용 | AWS Budgets 알림 설정 |

- 경로: 코드 `/opt/teachercall`, DB `/var/lib/teachercall`, 비밀값 `/etc/teachercall/env`(권한 600).
- 서버는 `127.0.0.1:8000`, 전용 사용자, systemd 보안 옵션(`NoNewPrivileges`, `ProtectSystem=strict`, `ReadWritePaths`).
- Caddy: `/api/*`는 프록시(`/api/stream`은 `flush_interval -1`), 나머지는 웹 정적 파일과 SPA fallback.
- 자동 업데이트(2026-12-01 사용자 지시): `teachercall-update.timer`가 10분마다 `TC_AUTO_UPDATE_REF`(기본 `main`)를 확인해, 설치된 커밋보다 앞선 커밋이면 DB를 백업하고 그 커밋의 `install.sh`로 설치한다. 뒤에 있거나 갈라진 커밋은 설치하지 않는다. 실패하면 백업으로 DB를 되돌리고 이전 커밋을 다시 설치하며, 실패한 커밋은 다시 시도하지 않는다. `main`을 따르므로 PR을 합치는 것이 곧 배포 승인이다.
- 화면 자동 새로 고침(2026-12-01 사용자 지시): 모든 화면은 1분마다 `index.html`을 캐시 없이 읽어 스크립트 파일 이름(내용 해시)이 바뀌었으면 새 버전으로 본다. 열린 창이 없고, 입력 중이 아니고, 20초 동안 누르지 않았을 때 저절로 새로 고친다. 관리 화면은 고치던 내용을 잃지 않게 '새로 고침' 안내만 띄운다. 서버가 닿지 않으면(업데이트·재시작 중, 502/503/504 포함) 등록 코드 화면 등은 오류 대신 '잠시만 기다려 주세요…(보통 3분)'를 보여 주고 5초마다 저절로 다시 시도한다.
- 웹은 개발 PC에서 빌드해 결과물만 올린다(1GB 메모리).
- 필수 비밀값(VAPID 개인키 등)이 없으면 서버가 시작에 실패해야 한다. 코드에 기본 비밀값을 두지 않는다.
- 백업: 매일 `sqlite3 .backup`, 14일 보관. `TC_BACKUP_S3_URI`가 있으면 S3에도 올린다(인스턴스 역할, 35일 뒤 삭제는 버킷 수명 주기). 복원을 한 번 시험한다.
- 장애 감시(사용자 승인 2026-12-29): `teachercall-monitor.timer`가 5분마다 웹 응답, 디스크, 서버 안·밖 백업, 업데이트 실패를 보고 달라졌을 때 Slack·Discord 웹훅으로 알린다. 정상일 때 생존 신호를 바깥 서비스로 보내, 서버가 통째로 꺼져도 알 수 있게 한다. 알림에는 도메인과 문제만 넣는다.
- `unattended-upgrades` 사용. 시간대 설정과 무관하게 앱은 `Asia/Seoul`을 명시한다.

## 12. 단계별 작업

한 단계씩 진행하고, 완료 조건을 확인해 사용자에게 보고한 뒤 다음으로 간다.

| 단계 | 작업 | 완료 조건 |
| --- | --- | --- |
| M0 장비 확인 | pygame 화면·소리 시험 스크립트, Front 2 adb·WebView·**카메라 QR 읽기**, 사용자 본인의 Stucare QR 형식 확인, 트레이 앱 최소 exe(아이콘, 유휴, 잠금 출력), 학교 Wi-Fi에서 HTTPS·SSE 시험 | 항목별 성공/실패 표, 4.2의 QR 분기 결정 |
| M1 서버 뼈대 | 설정, 모델, 마이그레이션, CLI, 가져오기, 페어링, 학생 등록 | 테스트 통과, 예시 CSV 가져오기 성공 |
| M2 재실 | 재실·호출 설정 판정 함수, 신호·override·주간 설정 API, 스케줄러, SSE, sim_agent | 3.1과 3.1.1 표의 모든 규칙과 경계 시각 테스트 통과 |
| M3 호출 | 상태 기계, 제한, 단계 알림, sim_monitor | 동시 응답, 재시작, 건너뛰기 테스트 통과 |
| M4 웹 | 학생(휴대폰·PC 배치), 교사, 복도 화면 | 브라우저 2개로 학번 입력→호출→응답 E2E 통과. 폭 390px, 820px, 1440px에서 학생 화면 확인, 키보드만으로 호출 성공, 6.0 토큰 적용을 밝게·어둡게 화면 캡처로 확인 |
| M5 트레이 앱 | 7장 전체. 세부 단계 T0~T6은 `docs/TOOLBAR_PLAN.md` 8장 | 실제 노트북에서 점검표 통과 |
| M6 장비·푸시 | 모니터, 복도 앱, 웹푸시 | 실제 장비에서 0/30/120초 흐름 확인(휴대폰 발송이 생기면 0/30/60/120초) |
| M7 배포 | 11장 | 외부망·학교망 접속, 재부팅 후 자동 복구, 백업 복원 |
| M7b 교사 앱 | 6.3, FCM 발송. M7에서 배포한 서버로 실기기 확인 | Android 실기기에서 앱이 앞·뒤·종료 상태일 때 알림 수신 기록, 알림→응답 성공. 강제 종료 상태 결과는 그대로 보고 |
| M8 예약 | 3.4와 관련 화면 | 중복 신청 동시성 테스트 통과 |
| M9 시범 | 교사 2~3명 → 교무실 전체 | 1주 기록: 응답 시간, 만료율, 재실 오판정 |
| M10 확장 | 나머지 교무실, StanbyME | 30명 규모 화면과 부하 확인 |

호출 기능을 먼저 보여 줘야 하므로 예약(M8)은 배포 뒤에 둔다.

2026-11-30 사용자 지시로 M2~M4 가운데 최소 구성을 먼저 만들었다: 교사 수동 재실·호출 받기 전환, 복도 호출(학번 키패드), `/board` 알림, `/teacher` 응답, `/admin` 자리 배치. 자동 재실 판정(시간표·트레이 신호), 단계 알림, QR은 원래 단계에서 이어 간다.

## 13. 필수 테스트

재실
- 교시 시작·종료 시각 정각(시작 포함, 종료 제외)
- 90초와 900초의 직전·정각·직후 (90초는 초과일 때 AWAY, 900초는 이상일 때 AWAY)
- override 만료, 잠금 시 PRESENT override만 해제
- 호출 설정 우선순위(즉시 > 주간 > 기본), 교시 경계에서 만료와 규칙 전환, 방해 금지 중 재실 자동 판정 유지, 수업 칸은 호출 불가
- 방해 금지 전환과 응답이 동시에 오면 하나만 성공, `UNAVAILABLE`은 무응답에 미포함
- 휴일, 요일 대체, 근무 시간 밖, 자정

호출
- 두 기기가 동시에 응답하면 하나만 성공
- 같은 학생의 동시 생성 2건 중 하나만 성공
- PC 접속 없음 → 휴대폰·교무실 화면 즉시, 전부 없음, PC에서 응답하면 교무실 화면에 안 감
- 단계 도중 서버 재시작 후 중복 발송 없음
- 만료 직전 응답, 만료가 반복돼도 호출 가능 상태 유지
- 남의 호출 조회·응답·취소는 403 또는 404

인증·예약
- 만료·재사용 페어링 코드 거부, 폐기 기기의 SSE 즉시 종료
- 학번: 5자리가 아니면 거부, 등록 시도 제한, `STUDENT_ALLOWED_CIDRS` 밖 거부
- QR: 형식이 틀린 값 거부, 원문이 로그에 없음, kiosk가 아닌 기기의 `auth` 거부
- 4번째 학생 개인 기기 등록 시 가장 오래된 기기 폐기, 공용 컴퓨터 1시간 만료, 등록 해제 후 401
- `PushManager`가 없는 환경에서 오류 없이 동작
- FCM 토큰 무효 시 삭제 후 웹푸시로 대체, 같은 교사에게 중복 발송 없음
- 앱 Bearer 인증과 허용하지 않은 origin 거부
- 같은 slot 동시 신청, 취소 후 재신청, 알림 1회

부하: SSE 200개 연결에서 상태 변경 반영 2초 이내(t4g.micro에서 측정). 실제 학생 수를 알면 값을 조정한다.

학교별 설정·안전(2026-12-29)
- 학교별 규칙: 한 학교에서 바꾼 값이 다른 학교에 영향을 주지 않는다. 비우면 서버 기본값으로 돌아간다.
- 학교 등록 코드: 코드 없이·틀린 코드로·끝난 뒤에 등록되지 않는다. 다른 학교 선생님으로 등록되지 않는다.
- 자동 삭제: 보관 일수 경계, 학교별 일수, 감사 기록 유지와 학번 가림. 서버 밖 백업: 올리고 받은 파일이 같다.

## 14. 장애 대응
| 상황 | 동작 |
| --- | --- |
| 서버 연결 끊김 | 모든 화면에 "연결 끊김" 표시. 오래된 상태를 현재처럼 보여 주지 않음 |
| 모니터 꺼짐 | PC·휴대폰 단계만 쓰고 화면 단계는 건너뜀(나중에 켜지면 화면 단계에 온 호출을 보임) |
| 트레이 앱 종료 | 90초 뒤 부재. 휴대폰에서 수동 재실 가능 |
| 시간표 변경 | CSV 다시 가져오기, 당일 변경은 수동 전환 |
| QR 인식 실패 | "학번으로 입력"으로 진행 |
| 기기 분실 | `devices revoke` |

## 15. 남은 확인 사항
- [ ] 도메인 이름
- [ ] 교사 휴대폰의 Android·iPhone 비율, Mac 사용 가능 여부, Apple 유료 계정 여부
- [ ] Firebase 프로젝트 생성
- [ ] 학생 QR 사용을 담당 선생님께 알림
- [ ] Stucare 개인인증 QR의 형식(고정/가변, 학번 포함 여부)
- [ ] Front 2 카메라 동작
- [ ] 교시 시각, 교사 근무 시간
- [ ] 시간표 파일 원본(구조 확인용)
- [ ] 교무실 모니터의 해상도, 입력 단자, 스피커
- [ ] 복도 단말기 설치 위치와 전원
- [ ] 마감일, 졸업 후 운영 담당자
- [ ] 저장 항목(학번, 교사 이름·시간표)을 담당 선생님께 알림
