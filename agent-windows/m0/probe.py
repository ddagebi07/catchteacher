"""M0: 트레이 앱 최소 exe. 아이콘, 유휴 시간, 잠금·절전 신호를 화면과 로그에 출력만 한다.

서버와 통신하지 않는다. 입력 내용, 실행 프로그램, 창 제목, 위치는 수집하지 않는다(PLAN 7.2).

확인할 것(docs/M0.md 표에 적는다):
  - 작업표시줄 알림 영역에 "재"/"부" 글자 아이콘이 보이는가
  - 왼쪽 클릭으로 재실 ↔ 부재가 바뀌는가(이 시험에서는 화면 표시만)
  - 키보드·마우스를 놓아 두면 idle 초가 늘고, 만지면 0으로 돌아가는가
  - Win+L 잠금 / 해제가 바로 기록되는가
  - 절전 / 복귀가 기록되는가(못 받는 경우도 있다. 그 결과 그대로 적는다)
  - exe가 SmartScreen·백신에 막히는가(막히면 그대로 적는다. 보안 기능을 끄지 않는다)

로그: %APPDATA%\\TeacherCall\\m0_probe.log
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# PLAN 6.0 토큰(밝게): 재실 success 글자색, 부재 neutral 글자색
COLOR_PRESENT = (0x02, 0x76, 0x48)
COLOR_AWAY = (0x4E, 0x59, 0x68)

IDLE_PRINT_S = 5


def idle_ms(tick_now: int, last_input_tick: int) -> int:
    """GetTickCount는 32비트라 약 49.7일마다 0으로 돌아간다. 넘침을 처리한다."""
    return (tick_now - last_input_tick) & 0xFFFFFFFF


# ── 로그 ──────────────────────────────────────────────────
def _log_path() -> Path:
    base = Path(os.environ.get("APPDATA", Path.home())) / "TeacherCall"
    base.mkdir(parents=True, exist_ok=True)
    return base / "m0_probe.log"


_log_lock = threading.Lock()


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    with _log_lock:
        print(line, flush=True)
        try:
            with open(_log_path(), "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


# ── Win32 (ctypes) ────────────────────────────────────────
if sys.platform == "win32":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    wtsapi32 = ctypes.WinDLL("wtsapi32", use_last_error=True)

    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    user32.GetLastInputInfo.argtypes = [ctypes.POINTER(LASTINPUTINFO)]
    user32.GetLastInputInfo.restype = wintypes.BOOL
    kernel32.GetTickCount.restype = wintypes.DWORD
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.RegisterClassW.restype = wintypes.ATOM
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = LRESULT
    wtsapi32.WTSRegisterSessionNotification.argtypes = [wintypes.HWND, wintypes.DWORD]
    wtsapi32.WTSRegisterSessionNotification.restype = wintypes.BOOL

    WM_WTSSESSION_CHANGE = 0x02B1
    WM_POWERBROADCAST = 0x0218
    NOTIFY_FOR_THIS_SESSION = 0
    WTS_EVENTS = {0x7: "잠금(LOCK)", 0x8: "잠금 해제(UNLOCK)", 0x5: "로그온", 0x6: "로그오프"}
    PBT_EVENTS = {0x4: "절전(SUSPEND)", 0x7: "복귀(RESUMESUSPEND)", 0x12: "자동 복귀(RESUMEAUTOMATIC)"}

    def get_idle_seconds() -> int:
        info = LASTINPUTINFO(cbSize=ctypes.sizeof(LASTINPUTINFO))
        if not user32.GetLastInputInfo(ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        return idle_ms(kernel32.GetTickCount(), info.dwTime) // 1000

    @WNDPROC
    def _wndproc(hwnd, msg, wparam, lparam):  # noqa: ANN001
        if msg == WM_WTSSESSION_CHANGE:
            log(f"[세션] {WTS_EVENTS.get(wparam, hex(wparam))}")
        elif msg == WM_POWERBROADCAST:
            if wparam in PBT_EVENTS:
                log(f"[전원] {PBT_EVENTS[wparam]}")
            return 1
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def signal_window_thread() -> None:
        """숨은 최상위 창. WM_POWERBROADCAST는 메시지 전용 창으로는 오지 않아 일반 창을 숨겨 둔다."""
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW()
        wc.lpfnWndProc = _wndproc
        wc.hInstance = hinst
        wc.lpszClassName = "TeacherCallM0Probe"
        if not user32.RegisterClassW(ctypes.byref(wc)):
            log(f"[오류] RegisterClassW 실패: {ctypes.get_last_error()}")
            return
        hwnd = user32.CreateWindowExW(0, wc.lpszClassName, "TeacherCall M0", 0, 0, 0, 0, 0, None, None, hinst, None)
        if not hwnd:
            log(f"[오류] CreateWindowExW 실패: {ctypes.get_last_error()}")
            return
        if wtsapi32.WTSRegisterSessionNotification(hwnd, NOTIFY_FOR_THIS_SESSION):
            log("[세션] 잠금 알림 등록 성공")
        else:
            log(f"[오류] WTSRegisterSessionNotification 실패: {ctypes.get_last_error()}")
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))


# ── 트레이 아이콘 ─────────────────────────────────────────
def make_icon(letter: str, color: tuple[int, int, int]) -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, 62, 62), fill=color)
    font = None
    for name in ("malgunbd.ttf", "malgun.ttf"):
        try:
            font = ImageFont.truetype(name, 38)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default()
    d.text((32, 32), letter, fill=(255, 255, 255), font=font, anchor="mm")
    return img


def main() -> int:
    if sys.platform != "win32":
        print("이 시험은 Windows에서만 실행합니다.")
        return 1

    import pystray

    log(f"[시작] Python {sys.version.split()[0]}, exe={getattr(sys, 'frozen', False)}")
    state = {"present": True, "stop": False}

    def icon_image() -> Image.Image:
        return make_icon("재", COLOR_PRESENT) if state["present"] else make_icon("부", COLOR_AWAY)

    def toggle(icon, _item) -> None:  # noqa: ANN001
        state["present"] = not state["present"]
        icon.icon = icon_image()
        log(f"[클릭] 수동 전환 → {'재실' if state['present'] else '부재'} (서버 전송 없음)")

    def quit_(icon, _item) -> None:  # noqa: ANN001
        state["stop"] = True
        log("[종료]")
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem(lambda _i: "재실 ↔ 부재 (왼쪽 클릭)", toggle, default=True),
        pystray.MenuItem("종료", quit_),
    )
    icon = pystray.Icon("TeacherCallM0", icon_image(), "교사 호출 M0 시험", menu)

    def idle_loop() -> None:
        while not state["stop"]:
            try:
                log(f"[유휴] {get_idle_seconds()}초")
            except OSError as e:
                log(f"[오류] 유휴 시간 읽기 실패: {e}")
            time.sleep(IDLE_PRINT_S)

    threading.Thread(target=signal_window_thread, daemon=True).start()
    threading.Thread(target=idle_loop, daemon=True).start()
    icon.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
