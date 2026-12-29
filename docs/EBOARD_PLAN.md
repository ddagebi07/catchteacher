# 학급 전자칠판 연동 계획

작성 2026-12-01. 사용자가 준 명세(학급 전자칠판 통합 표시·원격 관리)를 기존 교사 호출 시스템에 붙이는 계획이다.
명세에 없는 기술 방식은 요구사항이 아니며, 가능한 한 기존 서비스(PLAN.md)를 그대로 다시 쓴다.
사용자 답과 결정은 11장에 적었다. 바뀌면 이 문서와 PLAN.md를 함께 고친다.

## 0. 원칙 (사용자 지시 2026-12-01)

1. **전자칠판은 잠그지 않는다.** 명세 6.2의 '쉬는 시간 자동 잠금'과 '잠금 상태 및 자동 해제 안내'는 만들지 않는다.
2. **다른 학교로 넓힐 수 있게, 학교에 관한 어떤 정보도 코드에 적지 않는다.** 학교 이름·서비스 이름·NEIS 코드·호출 장소·학번 자릿수·서버 주소는 DB(관리 화면)나 설정에서 정한다.
3. **한 서버에 여러 학교를 둔다.** 새 기능의 표는 처음부터 `school_id`로 나눈다. 기존 표에도 T1 단계에서 넣었다(아래 10.1).
4. 준비물은 만들지 않는다.

## 1. 한눈에 보기

```
[교직원 화면 /staff]  ─┐                       ┌─ [학생 개인 기기] (1단계. 학생 앱은 구조만, 지금은 건너뜀)
(교사 웹·앱·PC 앱)     ├─ HTTPS ─ 기존 FastAPI ─┼─ [학급 전자칠판 앱] (2단계, 학급 단위)
[관리자 /admin]       ─┘     │   (같은 DB·SSE)   └─ (기존) 교무실 화면·복도 단말·교사 PC
                       NEIS 오픈 API(서버만 호출, 캐시)
```

- 새 서버를 만들지 않는다. 같은 FastAPI·SQLite·SSE·기기 등록(1회용 코드, 토큰 해시)을 쓴다. uvicorn 워커 1개 원칙도 그대로다.
- 전자칠판도 "기기"의 한 종류(`classroom`)다. 관리자가 `/admin/devices`에서 학급을 골라 코드를 발급하고, 칠판 앱이 그 코드로 등록한다.
- 교직원 기능(학생 호출, 공지, 칠판 목록)은 기존 교사 기기(교사 웹·앱)와 관리자 기기에 `/staff` 화면으로 붙인다. 모든 선생님이 쓴다.
- 칠판 화면은 기존 React 웹의 `/classroom`이고, Android 앱은 그 화면을 "다른 앱 위에 표시" 창의 WebView로 띄우는 얇은 껍데기다.
- 판정(지금 교시, 호출 단계, 공지 만료)은 서버가 정한다. 칠판은 서버가 준 값과 서버 시각 차이로 초를 센다.

## 2. 기존 기능과의 대응

| 명세 | 기존에서 다시 쓰는 것 | 새로 만든 것 |
| --- | --- | --- |
| 학번 → 학년·반·번호 | `STUDENT_ID_REGEX` | 이름 그룹 `grade`·`class`·`number`로 읽기(`services/studentid.py`). 학교마다 관리 화면 '학교 규칙'에서 자릿수와 범위를 정한다(2026-12-29) |
| 교직원 인증 | 교사 기기, `require()`, `can_admin` | `/staff` 화면 |
| 칠판 등록·상태 | `devices`, 1회용 코드, SSE 접속 여부 | 기기 종류 `classroom`, `classrooms`, `classroom_states` |
| 학생 호출 단계 | 교사 호출의 단계 알림(조건부 UPDATE, `next_escalation_at`, 1초 스케줄러) | `student_calls`, `services/student_calls.py` |
| 호출 장소 | 교무실: `offices`, `teachers.office_id`, '이름T' | 그 밖의 장소: `call_places`(관리자가 정함) |
| 응답을 교사에게 | 교사 기기 SSE(트레이 앱 포함) | 이벤트 `student_call.changed` |
| 학급 시간표·교사 | `timetable`(place가 '1-2'인 칸), `periods`, `calendar_days` | `timetable.subject`(과목), `lesson_places`(특별실), `services/classday.py` |
| 급식·학사일정 | (없음) | `services/neis.py`, `neis_cache` |
| 공지 | (없음) | `announcements` |
| 학교 정보 | (없음) | `schools`, `site_settings`, `/admin/site` |
| 화면 디자인 | PLAN 6.0 토큰, Pretendard GOV, 24시간제, 'T' 표기 | `/classroom`, `/staff/*`, `/admin/site` |
| 자동 업데이트 | 서버 자동 배포, 화면 1분마다 새 버전 확인 | 칠판 WebView도 같은 웹이라 그대로 |

## 3. 데이터 모델 (마이그레이션 `f3b8e2d6a419`)

시각은 UTC 저장, `Asia/Seoul` 계산, 현재 시각은 `clock.now()`.

| 표 | 열 | 비고 |
| --- | --- | --- |
| schools | id, name, active | 마이그레이션이 첫 학교(id 1, 이름 빈칸)를 만든다. 기존 자료는 모두 이 학교 것 |
| site_settings | (school_id, key) PK, value(JSON) | 학교 이름, 서비스 이름, NEIS 교육청·학교 코드, 칠판 표시 기본값. 비밀값은 넣지 않는다 |
| classrooms | id, school_id, grade, class_no, label('1-2'), active, homeroom_teacher_id? | unique(school_id, grade, class_no). label은 기존 `timetable.place`와 같은 꼴 |
| devices (+열) | classroom_id? | `kind='classroom'`일 때. pairing_codes에도 같은 열 |
| classroom_states | device_id PK, mode(`ticker`,`full`,`off`), overlay_ok, app_version, screen, reported_at | 칠판이 30초마다 보고 |
| timetable (+열) | subject? | 과목명(사용자 답: "과목은 기존 DB"). 채우는 방법은 6.1 |
| lesson_places | id, classroom_id, weekday, period_no, place | 특별실 수업 장소(사용자 답: "장소는 추가 DB"). 없으면 그 학급 교실 |
| call_places | id, school_id, name, sort, active | 상담실·보건실 등. 관리자가 정한다 |
| student_calls | id(UUID), student_id, classroom_id, number, place_kind(`office`,`place`), office_id?, place_id?, place_label, teacher_id?, caller_name, origin_device_id, status, level(0~2), created_at, expires_at, next_escalation_at?, responded_at?, responded_via?, closed_at? | 학번 외 개인정보 없음. 학생당 진행 중 1건(부분 유니크) |
| student_call_deliveries | id, call_id, level, channel(`student`,`board`), result, at, detail | 단계 기록 |
| announcements | id, school_id, title(≤60), body(≤1000), author_teacher_id?, author_device_id?, author_name, scope(`school`,`grade`,`class`), grade?, class_no?, starts_at, ends_at, created_at, deleted_at? | 내리면 deleted_at만 채운다 |
| neis_cache | (school_id, kind, key) PK, payload, fetched_at | 필요한 칸만 저장 |

- 기기 종류 CHECK에 `classroom`을 넣으려면 `devices` 표를 다시 만들어야 한다. 다른 표가 `devices`를 가리키므로 `migrations/env.py`가 SQLite 문서의 표 고치기 절차대로 마이그레이션 동안 외래 키 검사를 끄고, 끝난 뒤 `PRAGMA foreign_key_check`로 깨진 참조가 없는지 확인한다(있으면 전체 롤백). 가리키는 행이 있는 DB로 올리고 내리는 시험을 둔다(`tests/test_migrations.py`).

## 4. 학생 호출

### 4.1 생성 (교직원 화면 `/staff`)
1. 학번 입력 → 서버가 `STUDENT_ID_REGEX`로 검사하고 이름 그룹으로 학년·반·번호를 읽는다. 그 학교에 해당 학급이 없거나 꺼져 있으면 `unknown_class`.
2. 입력하는 동안 "1학년 2반 3번 · 칠판 연결됨/안 됨"을 보여 준다(`GET /staff/students/{학번}`).
3. 장소: 교무실(기본, 부르는 선생님의 교무실과 이름. 예: "2교무실 김철수T") 또는 관리자가 정한 장소(`call_places`).
4. 검사: 학번 형식 → 학급 → 같은 학생 진행 중 호출(같은 선생님이면 기존 호출을 돌려줌, 아니면 409 `student_call_in_progress`) → 선생님당 진행 중 한도(`STUDENT_CALL_PENDING_MAX`).

### 4.2 단계 (명세 2.0)
| 단계 | 채널 | 쓸 수 있는 조건 |
| --- | --- | --- |
| 1 | 학생 개인 기기 | 그 학번으로 등록된 학생 기기가 접속 중(웹푸시·앱 푸시가 생기면 구독 있음). 학생 앱이 없어 지금은 늘 건너뛴다 |
| 2 | 학급 전자칠판 | 그 학급의 칠판. 접속이 없어도 이 단계로 올려 두고, 칠판이 켜지면 snapshot으로 보인다 |

- 1단계에 보냈으면 `STUDENT_CALL_FALLBACK_S`(기본 60초) 동안 응답이 없을 때 2단계로 간다. 다른 학급 칠판·교무실 화면·복도 단말에는 보내지 않는다.

### 4.3 상태
```
PENDING ─ 학생 '곧 갈게요' ─> COMING ─ 교사 '왔어요' ─> DONE
        ─ 교사 취소 ─> CANCELLED          ─ 교사 취소 ─> CANCELLED
        ─ 만료(STUDENT_CALL_TTL_S, 기본 10분) ─> EXPIRED   (COMING은 만료 때 DONE)
```
- 전이는 `UPDATE … WHERE status IN (…)`의 변경 행 수로 판정한다. 먼저 누른 쪽만 성공, 나머지 409.
- '곧 갈게요'는 부른 선생님의 모든 기기(교사 웹·앱·PC 앱)에 `student_call.changed`로 간다. PC 앱 팝업은 E1.
- 칠판 표시: 학번, 장소, 부른 선생님, 보낸 시각, 경과 시간, '곧 갈게요' 버튼.

## 5. 공지
- 제목, 본문, 대상(학교 전체 / 학년 / 학급), 게시 기간(비우면 지금부터 그날 끝), 작성자·게시 시각(자동).
- 게시·수정·내리기는 대상 칠판에 `announcement.changed`(그 칠판이 지금 보일 전체 목록)로 바로 반영한다. 스케줄러가 시작·끝 시각을 지날 때 다시 보낸다. 칠판도 `ends_at`으로 스스로 숨긴다.
- 칠판은 여러 건을 3건씩 자동으로 넘기며 "전체 5건 중 1–3"을 보인다.
- 고치기·내리기는 작성한 선생님과 관리자만. 다른 학교 공지는 보이지도 고쳐지지도 않는다.

## 6. 학급 시간표와 학교 정보

### 6.1 출처
| 정보 | 출처 |
| --- | --- |
| 교시 시각 | 기존 `periods`(`calendar_days`의 휴일·요일 바꿈 반영) |
| 교시별 담당 선생님 | 기존 `timetable`에서 place가 그 학급인 칸 |
| 과목명 | `timetable.subject`. 학급별 시간표 hwpx에 과목이 있으므로 가져오기에서 함께 저장한다(E1, 아래) |
| 수업 장소 | `lesson_places`(관리 화면 '학교·학급'), 없으면 그 학급 교실 |
| 급식·학사일정 | NEIS `mealServiceDietInfo`, `SchoolSchedule` |

- 과목 저장(E1, 2026-12-01 사용자 승인, 구현됨): 시간표 칸 문법을 `1(1-1:국어)`로 넓혔다. hwpx 변환이 과목을 함께 싣고, CSV 가져오기가 `timetable.subject`에 저장하며, 내려받기에도 나온다. 예전 문법 `1(1-1)`은 그대로 받는다(PLAN 10장).
- NEIS 학급 시간표(`hisTimetable`)는 쓰지 않는다(사용자 답: 과목은 기존 DB).
- NEIS는 서버만 부르고 `neis_cache`에 둔다. 6시간마다(10분마다 확인) 학교별로 가져오고, 관리 화면에서 '지금 가져오기'도 된다. 실패하면 마지막 캐시를 쓴다.
- NEIS 키 `TC_NEIS_API_KEY`는 env 비밀값이다(기본값 없음, 없으면 NEIS만 꺼짐). NEIS는 키를 URL 쿼리로 받으므로 요청 주소를 로그·오류에 남기지 않는다. 교육청·학교 코드는 관리 화면에서 학교 이름으로 찾아 고른다.
- 응답 형식은 공개 문서 기준으로 만들었고 실제 키로는 미확인이다(E3에서 확인).

### 6.2 하루 진행 판정 (`services/classday.py`, 순수 함수 `day_state`)
| 값 | 뜻 |
| --- | --- |
| phase | `before`(첫 수업 전), `class`, `break`, `lunch`, `after`(마지막 수업 뒤), `off`(휴일·주말·수업 없음) |
| current / next_class | 지금 칸, 다음 수업(교시·과목·선생님·장소·시각) |
| span_start / span_end / remaining_ratio | 지금 칸(수업 또는 쉬는 시간)의 시작·끝과 남은 비율 → 남은 시간·진행 막대 |
| total_classes / last_end | 그날 수업 수, 마지막 수업 끝 시각 |

- 기존 교시 판정 규칙(시작 포함, 끝 제외). 교시표에 적지 않은 수업 사이의 빈틈은 쉬는 시간이다.
- 서버는 교시 경계를 지날 때 그 학급 칠판에 `classroom.phase`를 보낸다(1초 스케줄러, 칠판이 접속해 있을 때만).

### 6.3 화면 전환 (명세 6.2, 잠금 없음)
| phase | 칠판 |
| --- | --- |
| before | 전체 화면: 그날 시간표(교시별 과목·선생님·장소), 공지 |
| class | 띠: 지금 수업, 끝까지 남은 시간·진행 막대 |
| break / lunch | 띠: 쉬는 시간, 다음 수업, 시작까지 남은 시간·진행 막대 |
| after / off | 띠: 공지·급식·학사일정 흐름 |

- 선생님이 '펼치기'/'접기'를 누르면 다음 교시 경계까지 그대로 둔다. 학생 호출은 어느 상태에서든 띠와 전체 화면에 보인다.

## 7. 전자칠판 클라이언트

### 7.1 웹 `/classroom`
명세 6.3 배치: Header(서비스명·학교명·학년 반·날짜 시각) / Timetable / Main(지금·다음 수업, 남은 시간, 진행 막대) / Announcement(전체 N건 중 a–b) / Schedule(학사일정·급식) / Notification(학생 호출). 어떤 크기에서도 스크롤 없이 한 화면. 연결이 끊기면 "연결 끊김"을 표시한다. 일반 브라우저로 열면 전체 화면만 쓴다(Windows 칠판·시험용). 화면 캡처: `/mnt/project-files/screens/eboard/`.

### 7.2 Android 앱 `classroom-android/`
- `OverlayService`: `TYPE_APPLICATION_OVERLAY` 창에 WebView로 `<서버>/classroom`. 띠는 위·아래(설정), 띠 밖 터치는 아래 앱으로. 전체 화면은 웹의 '접기'로 돌아온다.
- 웹 ↔ 앱: `window.CatchBoard`(`setMode`, `overlayGranted`, `appVersion`). 같은 서버 주소 안에서만 이동하게 해 다른 사이트에 브리지를 주지 않는다.
- `MainActivity`: 서버 주소 입력(학교마다 다르므로 앱에 적지 않음), 등록(웹 등록 화면), 권한 안내, 띠 위치·높이·불투명도. `BootReceiver`: 켜지면 띠 시작.
- Android 8 이상. 빌드는 GitHub Actions `classroom-android`(디버그 APK). 실제 칠판에서는 미확인.

## 8. 교직원·관리 화면

| 경로 | 누가 | 내용 |
| --- | --- | --- |
| /staff | 선생님 웹·앱, 관리자 | 학번 → 학년 반 번호·칠판 연결 → 장소 → 부르기. 오늘 부른 학생과 상태, '왔어요'·취소. 실시간 갱신 |
| /staff/notices | 선생님 웹·앱, 관리자 | 공지 쓰기·고치기·내리기, 대상·게시 끝, 목록(게시 중·예약·지남) |
| /staff/boards | 선생님 웹·앱, 관리자 | 학년별·학급별 칠판: 연결·끊김, 띠·전체, 표시 권한, 마지막 접속. 바뀌면 바로 갱신 |
| /admin/site | 관리자 | 학교 이름·서비스 이름, NEIS 학교 찾기·지금 가져오기, 학급 한꺼번에 만들기·끄기, 호출 장소, 특별실 수업 장소 |
| /admin/devices | 관리자 | 등록 코드 대상에 '학급 전자칠판' |

## 9. API (접두어 `/api`, 오류 형식은 기존과 같음)

| 메서드와 경로 | 주체 | 내용 |
| --- | --- | --- |
| GET /staff/meta | 교직원 | 학교 정보, 내 이름, 호출 장소, 교무실 장소 이름, 학급 목록 |
| GET /staff/students/{학번} | 교직원 | 학년·반·번호, 칠판 연결 |
| POST /staff/student-calls | 교직원 | `{student_id, place_id?}`(비우면 교무실) |
| GET /staff/student-calls | 교직원 | 오늘 내가 부른 학생 |
| POST /staff/student-calls/{id}/cancel, /done | 부른 선생님, 관리자 | |
| GET /staff/classrooms | 교직원 | 칠판 목록과 상태 |
| GET·POST /staff/announcements, PUT·DELETE /staff/announcements/{id} | 교직원(고치기는 작성자·관리자) | |
| GET /classroom/today | classroom | snapshot과 같은 내용 |
| POST /classroom/status | classroom | `{mode, overlay_ok, app_version, screen}` |
| POST /classroom/student-calls/{id}/coming | classroom | '곧 갈게요'. 자기 학급 호출만 |
| GET·PUT /admin/classrooms, GET·PUT /admin/classrooms/{id}/places | 관리자 | 학급, 특별실 장소 |
| GET·PUT /admin/call-places, GET·PUT /admin/site | 관리자 | 호출 장소, 학교 정보 |
| GET /admin/neis/schools?name=, POST /admin/neis/refresh | 관리자 | NEIS 학교 찾기, 지금 가져오기 |
| POST /admin/pair-codes | 관리자 | `target:"classroom"`, `classroom_id` |

SSE(기존 `/stream`): classroom 기기 snapshot은 `site`, `classroom`, `day`, `announcements`, `student_calls`, `meal`, `schedule`. 새 이벤트 `student_call.alert`, `student_call.changed`, `announcement.changed`, `classroom.phase`, `classroom.status`. 칠판은 자기 학급 것만, 선생님은 자기가 부른 호출만, 칠판 상태는 교직원 모두.

## 10. 단계

개발 서버(2026-12-01 사용자 결정): 전자칠판 단계의 PR은 `dev` 브랜치로 먼저 합쳐 개발 서버(운영과 다른 EC2, `deploy/README.md` "개발 서버")에서 확인하고, 문제가 없을 때 `dev`를 `main`에 합쳐 운영에 반영한다.

| 단계 | 작업 | 완료 조건 |
| --- | --- | --- |
| E0 뼈대 (이번 PR) | 위 표·마이그레이션, 학번 해석, 하루 진행, 학생 호출·단계, 공지, NEIS 클라이언트, 학교 설정·학교 구분(새 표), API, `/classroom`·`/staff`·`/admin/site`, Android 앱 골격 | 서버 테스트·웹 타입 검사·빌드 통과. Android 빌드는 CI, 실기기 미확인 |
| T1 여러 학교(완료) | 기존 표(offices, teachers, devices, periods, timetable, calendar_days, duties, seats …)에 `school_id`. 관리자 기기는 자기 학교만, 학교 추가 화면(서버 운영자용). `tenancy.school_of`를 기기의 학교로 바꾼다 | 두 학교 자료가 섞이지 않는 시험 통과. 운영 DB 사본으로 마이그레이션 시험 |
| E1 학생 호출 완성 | hwpx 과목 저장(완료), PC 앱 '곧 갈게요' 팝업, 칠판 호출 표시 다듬기 | 브라우저 2개(교사·칠판)로 호출→곧 갈게요→교사 화면 E2E |
| E2 공지 | 예약 게시 시험, 긴 본문 표시 | 대상별 표시·만료 시험 |
| E3 NEIS | 실제 키로 급식·학사일정, 실패 표시 | 서버에서 실제 학교 값 확인(키는 사용자가 서버에 넣음) |
| E4 칠판 앱 | 띠·전체, 설정, 부팅 시작, APK | 실제 전자칠판에서 띠 표시·호출 응답 확인 |
| S 학생 앱(구조만 먼저) | 12장 | 설계 승인 뒤 단계 나눔 |
| E5 시범 | 한두 학급 | 1주 기록: 호출 응답 시간, 연결 끊김 |


### 10.1 T1 여러 학교(2026-12-01 구현)

- `school_id`(NOT NULL): offices, teachers, devices, pairing_codes, periods, calendar_days, duties, calls. 교사에 딸린 표(timetable, call_rules, presence, slots …)는 교사의 학교를 따른다. 기존 자료는 첫 학교(id 1)로 옮긴다(마이그레이션 `b4e9c1a7d362`).
- 학교 안에서만 겹치면 안 되는 값: 교무실 이름, 시간표 이름, (요일, 교시 순번), 학사일정 날짜, 학생의 대기 호출. 학번은 학교마다 겹치므로 `students`는 학번 목록만 두고 차단은 `student_blocks(school_id, student_id)`로 옮겼다.
- 기기는 자기 학교(`devices.school_id`)만 보고 바꾼다. 다른 학교의 id는 '없음'(404). 실시간 이벤트도 학교 안에서만 간다(`events.school(sid)`).
- 교시표·학사일정은 학교마다 다르므로 재실 판정·다음 수업 알림·점심 확인은 학교별로 계산한다.
- 학교 이름은 `schools.name`(관리 화면 '학교 이름'과 같은 값).
- 서버 운영자: 관리자 기기 중 서버에서 `teachercall operator grant 기기ID`로 정한 것. `/admin/schools`에서 학교를 추가하면 그 학교의 첫 관리자 기기 코드를 한 번 보여 준다. 운영자도 다른 학교의 자료는 보지 않는다. 학교를 끄면 그 학교 기기는 쓸 수 없다.
- 학교가 둘 이상이면 학생 등록(`POST /students/register`)에 `school_id`가 필요하다(`GET /schools`). 이름으로 교사 기기를 등록할 때 다른 학교에 같은 이름이 있으면 학교 이름과 함께 고르게 한다. CLI는 `--school 학교ID`.

## 11. 사용자 답 (2026-12-01)

| # | 질문 | 답 |
| --- | --- | --- |
| Q1 | 전자칠판 기종·APK 설치 | Android, 설치 가능 |
| Q2 | NEIS | 키 있음. 학교: 과천외국어고등학교(코드는 관리 화면에서 찾아 고른다. 코드에 적지 않는다) |
| Q3 | 쉬는 시간 잠금 | 잠그지 않는다 |
| Q4 | 학생 호출·공지 사용자 | 모든 선생님 |
| Q5 | 과목·장소·준비물 | 과목: 기존 DB, 장소: 추가 DB, 준비물: 만들지 않음 |
| Q6 | 학생 앱 | 구조만 미리 설계. 기존 학생 → 교사 호출과 통합, 선생님이 허용한 시간에 상담 예약 |
| Q7 | 다른 호출 장소 | 없음(장소 목록은 관리 화면에서 정함) |
| — | 확장 | 어떤 정보도 하드코딩하지 않는다. 한 서버에 여러 학교 |

## 12. 학생 앱 구조 (설계만, 사용자 답 Q6)

한 학생 앱(웹 + 웹뷰/Capacitor 껍데기)에서 세 방향을 다 쓴다. 서버는 이미 있는 것을 잇는다.

| 기능 | 서버(있는 것 → 더할 것) | 화면 |
| --- | --- | --- |
| 학생 → 선생님 호출 | 기존 `POST /calls`(student_web, `auth_method=device`), PLAN 3.2·3.3 | 기존 PLAN 6.0.1 학생 화면(`/`, `/calls/:id`) |
| 선생님 → 학생 호출 받기 | `student_calls` 1단계가 이 기기(`student_web`, 학번 연결)로 `student_call.alert`. 앱 푸시가 생기면 `push_subscriptions`(FCM) | 알림 → '곧 갈게요'(`POST /student/student-calls/{id}/coming`, via=`student`) |
| 상담 예약 | PLAN 3.4·M8의 `availability_rules`·`slots`·`appointments`(선생님이 허용한 시간만 slot) | `/teachers/:id/book`, `/me` |
| 공지·시간표 보기(선택) | 칠판과 같은 `board_view`를 학생 학급으로 | 홈 카드 |

- 인증은 PLAN 4.2 그대로: 처음 한 번 학번 입력, 기기 토큰. 학번당 기기 3대. 비밀번호 없음.
- 학생 기기도 학교를 가진다(T1 이후 `devices.school_id`). 학번은 학교 안에서만 유일하다.
- 학생 기기가 연결돼 있으면 선생님 호출은 먼저 학생에게 가고 60초 뒤 칠판으로 넘어간다(4.2). 학생이 앱에서 응답하면 칠판에는 뜨지 않는다.
- 앱 푸시(FCM)는 PLAN 6.3 교사 앱과 같은 방식. 학생 개인정보는 학번뿐이다.
