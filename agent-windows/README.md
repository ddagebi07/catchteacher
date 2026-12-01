# agent-windows

교사 PC 트레이 앱(PLAN 7장, 단계 M5). 계획과 질문: `docs/TOOLBAR_PLAN.md`.

- `catchteacher_agent/`: 본 앱(Python 3.12 + PySide6). **T2**: 선생님 등록, 서버 실시간 연결, 상태 전환·호출 응답. PC 신호(유휴·잠금·절전)는 아직 기록만 한다(T4).
- `CatchTeacher.exe --demo`: 서버 없이 시험 모드(T0).
- `m0/`: M0 시험용 최소 exe(pystray). 기록용으로 남겨 둔다.

## 선생님 PC에 등록하기
1. 관리자가 관리 화면 **기기 → 등록 코드 만들기 → 선생님 PC·휴대폰**에서 그 선생님을 골라 코드를 만든다(24시간, 1회용. 휴대폰 웹에도 쓰려면 코드를 하나 더 만든다).
2. 선생님 PC에서 `CatchTeacher.exe`를 처음 실행하면 등록 창이 뜬다. 코드 8자리(하이픈은 빼도 됨)를 넣고 등록.
3. 아이콘을 눌러 **설정** 탭에 "등록: ○○ 선생님"이 보이면 끝. 토큰은 Windows 자격 증명 관리자(`CatchTeacher`)에 저장된다.
4. PC를 바꾸면 새 PC에서 새 코드로 등록한다. 서버가 이전 PC 등록을 자동으로 폐기하고, 이전 PC에는 "등록이 해제되었습니다" 등록 창이 뜬다. 설정 탭의 "등록 해제"는 이 PC에서 토큰만 지운다(서버 기록은 관리 화면 기기 목록에서 폐기).

## exe 받기
1. GitHub 저장소의 **Actions → agent-windows** 에서 최신 실행을 열고, 아래 **Artifacts**의 `CatchTeacher-exe`를 내려받아 압축을 푼다(GitHub 로그인 필요).
2. `CatchTeacher.exe`를 실행한다. 서명이 없어서 "Windows의 PC 보호" 창이 뜨면 "추가 정보 → 실행"으로 진행할 수 있다. 백신이 막으면 막힌 그대로 적는다(보안 기능을 끄지 않는다).
3. 등록하면 작업표시줄 오른쪽 `^` 안에 원 아이콘이 생긴다. 작업표시줄로 끌어 놓으면 늘 보인다.

## 실제 PC에서 확인할 것 (결과는 `docs/M0.md` 11~15와 TOOLBAR_PLAN에 적는다)
| # | 확인 | 방법 |
| --- | --- | --- |
| 0 | 코드로 등록되고, 설정 탭에 선생님 이름이 보이는가. 웹 `/teacher`에서 바꾼 상태가 2초 안에 아이콘에 반영되는가 | 등록 창, 웹 교사 화면 |
| 1 | 아이콘이 청/적/회 원으로 보이고, 숫자가 원 가운데 읽히는가 | 복도 화면에서 호출(또는 `--demo`의 "시험 호출 만들기") |
| 2 | 아이콘을 누르면 팝업이 아이콘 바로 위에 뜨고, 탭 3개가 오가는가, 밖을 누르면 닫히는가 | 왼쪽 클릭 |
| 3 | 상태 탭의 재실·방해 금지·부재에 따라 아이콘 색이 바뀌는가 | 상태 탭 |
| 4 | 호출 알림 창이 오른쪽 아래에 뜨고, 다른 창을 쓰는 중에도 입력을 빼앗지 않는가, 알림음이 나는가 | 시험 호출 |
| 5 | 호출 탭을 본 뒤 팝업을 닫으면 숫자에서 부재중이 빠지는가 | 호출 탭 |
| 6 | 화면 배율 125%, 150%에서 글자·아이콘이 깨지지 않는가 | Windows 디스플레이 설정 |
| 7 | 키보드·마우스를 놓아 두면 "입력 없음 n초"가 늘고 만지면 0이 되는가 | 설정 탭 |
| 8 | Win+L 잠금·해제, 절전·복귀가 "마지막 …"에 찍히는가 | 설정 탭, 로그 |
| 9 | 자동 실행을 켜고 재부팅하면 다시 뜨는가 | 설정 탭 |
| 10 | SmartScreen·백신 반응 | 첫 실행 |

로그: `%APPDATA%\TeacherCall\logs\agent.log` (학번은 앞 두 자리만 남긴다).

## 개발
```
uv sync --group dev
uv run python run.py          # 실행(Windows가 아니면 PC 신호는 비어 있음). --demo: 서버 없이
CATCHTEACHER_E2E=1 uv run pytest tests/test_server_e2e.py   # ../server를 띄워 등록→호출→응답→폐기
uv run pytest                 # Linux에서도 실행(화면은 offscreen)
uv run python gen_theme.py    # web/src/theme/tokens.css를 바꾼 뒤
powershell -ExecutionPolicy Bypass -File .\build.ps1   # Windows에서 exe(Nuitka)
```
