from catchteacher_agent import win_signals as w


def test_idle_wraparound():
    assert w.idle_ms(10_000, 4_000) == 6_000
    assert w.idle_ms(500, 0xFFFFFFFF - 499) == 1_000


def test_classify():
    assert w.classify(w.WM_WTSSESSION_CHANGE, w.WTS_SESSION_LOCK) == "lock"
    assert w.classify(w.WM_WTSSESSION_CHANGE, w.WTS_SESSION_UNLOCK) == "unlock"
    assert w.classify(w.WM_WTSSESSION_CHANGE, 0x5) is None  # 로그온은 쓰지 않음
    assert w.classify(w.WM_POWERBROADCAST, w.PBT_APMSUSPEND) == "suspend"
    assert w.classify(w.WM_POWERBROADCAST, w.PBT_APMRESUMEAUTOMATIC) == "resume"
    assert w.classify(w.WM_POWERBROADCAST, w.PBT_APMRESUMESUSPEND) == "resume"
    assert w.classify(0x0001, 0) is None


def test_dedupe_repeated_broadcasts():
    d = w.Deduper()
    got = [k for k in ("suspend", "suspend", "resume", "resume", "lock", "unlock", "lock") if d.accept(k)]
    assert got == ["suspend", "resume", "lock", "unlock", "lock"]


def test_filter_ignores_non_windows(qapp):
    seen = []
    f = w.SessionEventFilter(seen.append)
    assert f.nativeEventFilter(b"xcb_generic_event_t", 0) == (False, 0)
    assert seen == []


def test_non_windows_is_noop():
    if not w.IS_WINDOWS:
        assert w.get_idle_seconds() is None
        assert w.register_session_notification(1) is False
        assert w.autostart_supported() is False
        assert w.play_wav("x.wav") is False


def test_real_windows_idle():
    """Windows 실행기에서만 의미가 있다(GitHub Actions windows)."""
    import pytest

    if not w.IS_WINDOWS:
        pytest.skip("Windows 전용")
    idle = w.get_idle_seconds()
    assert isinstance(idle, int) and idle >= 0
