# agent-windows

교사 PC 트레이 앱(PLAN 7장, 단계 M5). 계획과 질문: `docs/TOOLBAR_PLAN.md`.

- `catchteacher_agent/`: 본 앱(Python 3.12 + PySide6). 지금은 **T0 시험판**: 서버에 연결하지 않고 아이콘·팝업·알림 창·PC 신호만 시험한다.
- `m0/`: M0 시험용 최소 exe(pystray). 기록용으로 남겨 둔다.

## 시험판(T0) 받기
1. GitHub 저장소의 **Actions → agent-windows** 에서 최신 실행을 열고, 아래 **Artifacts**의 `CatchTeacher-exe`를 내려받아 압축을 푼다(GitHub 로그인 필요).
2. `CatchTeacher.exe`를 실행한다. 서명이 없어서 "Windows의 PC 보호" 창이 뜨면 "추가 정보 → 실행"으로 진행할 수 있다. 백신이 막으면 막힌 그대로 적는다(보안 기능을 끄지 않는다).
3. 작업표시줄 오른쪽 `^` 안에 파란 원이 생긴다. 작업표시줄로 끌어 놓으면 늘 보인다.

## 시험판에서 확인할 것 (결과는 `docs/M0.md` 11~15와 TOOLBAR_PLAN T0에 적는다)
| # | 확인 | 방법 |
| --- | --- | --- |
| 1 | 아이콘이 청/적/회 원으로 보이고, 숫자가 원 가운데 읽히는가 | 설정 탭 → "시험 호출 만들기" (1분 안에 응답하지 않으면 부재중으로 바뀜) |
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
uv run python run.py          # 실행(Windows가 아니면 PC 신호는 비어 있음)
uv run pytest                 # Linux에서도 실행(화면은 offscreen)
uv run python gen_theme.py    # web/src/theme/tokens.css를 바꾼 뒤
powershell -ExecutionPolicy Bypass -File .\build.ps1   # Windows에서 exe(Nuitka)
```
