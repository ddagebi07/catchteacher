# 학급 전자칠판 앱 (classroom-android)

docs/EBOARD_PLAN.md 7.2. 기존 웹 화면 `/classroom`을 Android "다른 앱 위에 표시" 창(WebView)에 띄우는 얇은 앱이다.

- 서버 주소는 처음 실행할 때 입력한다(학교마다 다르므로 앱에 적지 않는다).
- 등록 코드는 WebView 안의 웹 등록 화면에서 넣는다(관리 화면 '기기 등록' → 학급 전자칠판).
- 모드: 띠(ticker, 화면 위 또는 아래 한 줄) / 전체 화면(full). 웹이 `window.CatchBoard.setMode`로 바꾼다.
- 칠판을 잠그지 않는다(사용자 지시 2026-12-01). 띠 밖 터치는 아래 앱으로 넘어간다.
- 띠 위치·높이·투명도는 칠판의 설정 화면에서 바꾼다(명세 5.0).
- Android 8(API 26) 이상.

빌드: GitHub Actions `classroom-android`가 디버그 APK를 만든다(서명 키는 커밋하지 않는다).
로컬: Android SDK를 설치하고 `gradle -p classroom-android assembleDebug`.

상태: 뼈대(E0). 실제 전자칠판에서 확인하지 않았다(미확인).
