# teacher-call

학생이 교사의 재실 여부를 보고, 호출하고, 상담·질문을 예약하는 학교용 시스템.

- 구현 기준: [`PLAN.md`](PLAN.md)
- 작업 규칙: [`CLAUDE.md`](CLAUDE.md)
- 남은 질문: [`docs/QUESTIONS.md`](docs/QUESTIONS.md)
- 현재 단계: **서버 API** — [`docs/API.md`](docs/API.md). 장비 확인은 [`docs/M0.md`](docs/M0.md)

## 진행 상황 (PLAN 12장)

| 단계 | 상태 |
| --- | --- |
| M0 장비 확인 | 토스프론트 카메라 정상(사용자 보고). 스탠바이미 등 나머지 **미확인** |
| M1 서버 뼈대 | 완료: 설정, 모델, 마이그레이션, CLI, 가져오기, 페어링, 학생 등록, API 전체 경로 |
| M2–M10 | 대기. 순서: 서버 API(M2–M3) → 웹뷰 시험(M4) → 네이티브 앱 |

## 폴더

| 폴더 | 내용 | 단계 |
| --- | --- | --- |
| `server/` | FastAPI 서버, SQLite, 관리 CLI | M1–M3, M8 |
| `web/` | 복도·교사·`/board`·`/admin` 화면(Vite + React + TS). 실행법은 [`docs/API.md`](docs/API.md) | 최소 구성 동작, 학생 화면은 M4 |
| `agent-windows/` | 교사 노트북 트레이 앱 | M0(`m0/`), M5 |
| `monitor-pi/` | 교무실 모니터(Raspberry Pi Zero 2 W) | M0(`m0/`), M6 |
| `kiosk-android/` | 복도 단말기 WebView 앱(Toss Front 2) | M0(`m0/`), M6 |
| `mobile-teacher/` | 교사 휴대폰 앱(Capacitor) | M7b |
| `deploy/` | EC2 설치 스크립트, Caddy, systemd, 백업. 순서는 [`deploy/README.md`](deploy/README.md) | M7 준비됨 |
| `data-templates/` | 가져오기 CSV 형식 예시(가짜 데이터) | M1 |
| `tools/` | 시뮬레이터, M0 시험 서버 | M0, M2, M3 |

## 저장소에 넣지 않는 것
비밀값(`.env`, 키 파일, `google-services.json` 등), 실제 교사 명단·시간표, DB 파일, Stucare QR 원문. `.gitignore` 참고.
