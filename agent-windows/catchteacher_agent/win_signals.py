"""Windows 신호(PLAN 7.2): 유휴 시간, 잠금·해제, 절전·복귀. Windows 전용 호출은 이 파일에만 둔다.

입력 내용, 실행 프로그램, 창 제목, 위치는 수집하지 않는다.
다른 OS에서는 import만 되고 아무것도 하지 않는다(테스트용).
"""

from __future__ import annotations

import ctypes
import sys
from collections.abc import Callable
from typing import Literal

from PySide6.QtCore import QAbstractNativeEventFilter

SignalKind = Literal["lock", "unlock", "suspend", "resume"]

WM_WTSSESSION_CHANGE = 0x02B1
WM_POWERBROADCAST = 0x0218
WTS_SESSION_LOCK = 0x7
WTS_SESSION_UNLOCK = 0x8
PBT_APMSUSPEND = 0x4
PBT_APMRESUMESUSPEND = 0x7
PBT_APMRESUMEAUTOMATIC = 0x12
NOTIFY_FOR_THIS_SESSION = 0


def idle_ms(tick_now: int, last_input_tick: int) -> int:
    """GetTickCount는 32비트라 약 49.7일마다 0으로 돌아간다. 넘침을 처리한다."""
    return (tick_now - last_input_tick) & 0xFFFFFFFF


def classify(msg: int, wparam: int) -> SignalKind | None:
    """창 메시지 → 신호 종류. 관계없는 메시지는 None."""
    if msg == WM_WTSSESSION_CHANGE:
        return {WTS_SESSION_LOCK: "lock", WTS_SESSION_UNLOCK: "unlock"}.get(wparam)
    if msg == WM_POWERBROADCAST:
        if wparam == PBT_APMSUSPEND:
            return "suspend"
        if wparam in (PBT_APMRESUMESUSPEND, PBT_APMRESUMEAUTOMATIC):
            return "resume"
    return None


class Deduper:
    """WM_POWERBROADCAST는 최상위 창마다 오고, 복귀는 두 종류가 연달아 온다. 같은 신호가 이어지면 한 번만."""

    def __init__(self) -> None:
        self.last: SignalKind | None = None

    def accept(self, kind: SignalKind) -> bool:
        if kind == self.last:
            return False
        self.last = kind
        return True


IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _wtsapi32 = ctypes.WinDLL("wtsapi32", use_last_error=True)

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    _user32.GetLastInputInfo.argtypes = [ctypes.POINTER(LASTINPUTINFO)]
    _user32.GetLastInputInfo.restype = wintypes.BOOL
    _kernel32.GetTickCount.restype = wintypes.DWORD
    _wtsapi32.WTSRegisterSessionNotification.argtypes = [wintypes.HWND, wintypes.DWORD]
    _wtsapi32.WTSRegisterSessionNotification.restype = wintypes.BOOL


def get_idle_seconds() -> int | None:
    if not IS_WINDOWS:
        return None
    info = LASTINPUTINFO(cbSize=ctypes.sizeof(LASTINPUTINFO))
    if not _user32.GetLastInputInfo(ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    return idle_ms(_kernel32.GetTickCount(), info.dwTime) // 1000


def register_session_notification(hwnd: int) -> bool:
    """잠금·해제 알림을 받을 창 등록. Windows가 아니면 False."""
    if not IS_WINDOWS:
        return False
    return bool(_wtsapi32.WTSRegisterSessionNotification(wintypes.HWND(hwnd), NOTIFY_FOR_THIS_SESSION))


class SessionEventFilter(QAbstractNativeEventFilter):
    """Qt가 받는 Windows 메시지 중 잠금·절전만 골라 콜백을 부른다."""

    def __init__(self, on_signal: Callable[[SignalKind], None]) -> None:
        super().__init__()
        self._on_signal = on_signal
        self._dedupe = Deduper()

    def nativeEventFilter(self, eventType, message):  # noqa: N802, ANN001 (Qt 이름)
        # PySide6는 (처리했는가, 결과) 튜플을 돌려받는다(설치된 6.12 typesystem 확인).
        if IS_WINDOWS and bytes(eventType) == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            kind = classify(msg.message, msg.wParam)
            if kind is not None and self._dedupe.accept(kind):
                self._on_signal(kind)
        return False, 0


# ── 자동 실행(HKCU Run, PLAN 7.3)과 알림음 ──────────────────
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "CatchTeacher"


def autostart_supported() -> bool:
    return IS_WINDOWS and bool(getattr(sys, "frozen", False) or "__compiled__" in globals())


def autostart_enabled() -> bool:
    if not IS_WINDOWS:
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_VALUE)
            return True
    except OSError:
        return False


def set_autostart(enabled: bool, exe_path: str) -> None:
    if not IS_WINDOWS:
        return
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enabled:
            winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, f'"{exe_path}"')
        else:
            try:
                winreg.DeleteValue(k, RUN_VALUE)
            except FileNotFoundError:
                pass


def play_wav(path: str) -> bool:
    """비동기 재생. Windows가 아니면 False(호출한 쪽이 QApplication.beep로 대신)."""
    if not IS_WINDOWS:
        return False
    import winsound

    winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    return True
