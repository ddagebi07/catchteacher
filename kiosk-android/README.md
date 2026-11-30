# kiosk-android

복도 단말기(Toss Front 2)용 Kotlin 최소 WebView 앱. 본 앱은 M6(PLAN 9.1).

- `m0/check_device.sh`: adb 읽기 전용 점검(버전, 화면, WebView, 카메라). 사용법은 `docs/M0.md`.
- 기기 소유자 설정, lock task 등 되돌리기 어려운 작업은 사용자 승인 뒤에만 한다.
