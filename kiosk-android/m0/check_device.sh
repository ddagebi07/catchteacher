#!/usr/bin/env bash
# M0: Toss Front 2 기본 정보 확인 (PLAN 9.1). 기기 설정을 바꾸지 않는 읽기 전용 명령만 쓴다.
# 사용: USB 디버깅을 켜고 연결한 뒤  ./check_device.sh > front2-m0.txt
# 결과 파일에는 기기 일련번호가 들어갈 수 있으니 저장소에 커밋하지 않는다.
set -u

if ! command -v adb >/dev/null 2>&1; then
  echo "adb가 없습니다. Android SDK Platform-Tools를 설치하세요." >&2
  exit 1
fi

section() { printf '\n===== %s =====\n' "$1"; }
run() { echo "\$ adb shell $*"; adb shell "$@" 2>&1 | tr -d '\r'; }

section "연결된 기기"
adb devices -l | sed -E 's/^[0-9A-Za-z]+[[:space:]]/<serial> /'

section "Android 버전·SDK"
run getprop ro.build.version.release
run getprop ro.build.version.sdk
run getprop ro.product.model
run getprop ro.build.display.id

section "화면 크기·밀도"
run wm size
run wm density

section "WebView"
run dumpsys webviewupdate
run dumpsys package com.google.android.webview "|" grep -E "versionName|versionCode"
run dumpsys package com.android.webview "|" grep -E "versionName|versionCode"

section "카메라 (설치한 시스템에서 카메라가 보이는지)"
run dumpsys media.camera "|" grep -iE "Number of camera devices|Camera [0-9]+ information|Facing|Resource Cost" 
run pm list features "|" grep -i camera

section "카메라 앱 실행 시험"
echo "다음 명령으로 기본 카메라 앱을 엽니다. 미리보기가 보이면 Enter를 누르고, 결과를 docs/M0.md에 적으세요."
echo "\$ adb shell am start -a android.media.action.STILL_IMAGE_CAMERA"
adb shell am start -a android.media.action.STILL_IMAGE_CAMERA 2>&1 | tr -d '\r'

section "다음 단계"
cat <<'TXT'
1) 개발 PC에서 tools/m0/probe_server.py 를 실행한다.
2) adb reverse tcp:8080 tcp:8080
3) 기기의 Chrome 또는 WebView 브라우저에서 http://localhost:8080/qr.html 을 열고 "카메라 켜기".
4) 휴대폰에 띄운 Stucare 개인인증 QR을 여러 거리·각도로 비추고 결과 표를 docs/M0.md에 옮긴다.
5) 시험이 끝나면 USB 디버깅을 끈다(PLAN 9.1).
TXT
