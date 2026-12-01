"""한 개만 실행: 낮은 번호는 넘겨주고, 같거나 높은 번호가 돌고 있으면 물러난다."""

from PySide6.QtCore import QLockFile

from catchteacher_agent import single_instance as si
from catchteacher_agent import win_signals


def test_take_over_rules():
    assert si.should_take_over(None, 50)  # 번호를 안 남긴 옛 빌드(시험판)
    assert si.should_take_over(16, 50)
    assert not si.should_take_over(50, 50)
    assert not si.should_take_over(60, 50)
    assert not si.should_take_over(16, 0)  # 개발 실행은 남을 끝내지 않는다


def test_build_file_roundtrip(tmp_path):
    assert si.read_build(tmp_path) is None
    si.write_build(tmp_path, 42)
    assert si.read_build(tmp_path) == 42


def test_acquire_free_lock_records_build(tmp_path):
    lock = QLockFile(str(tmp_path / "agent.lock"))
    assert si.acquire(lock, tmp_path, 7)
    assert si.read_build(tmp_path) == 7
    lock.unlock()


def _held(tmp_path, build):
    first = QLockFile(str(tmp_path / "agent.lock"))
    assert first.tryLock(100)
    if build is not None:
        si.write_build(tmp_path, build)
    return first


def test_newer_build_kills_older_holder(tmp_path):
    first = _held(tmp_path, 16)
    killed = []

    def kill(pid):
        killed.append(pid)
        first.unlock()  # 끝난 프로그램이 잠금을 놓은 것처럼

    second = QLockFile(str(tmp_path / "agent.lock"))
    assert si.acquire(second, tmp_path, 50, kill=kill)
    assert len(killed) == 1 and si.read_build(tmp_path) == 50
    second.unlock()


def test_same_or_older_build_backs_off(tmp_path):
    first = _held(tmp_path, 50)
    second = QLockFile(str(tmp_path / "agent.lock"))
    assert not si.acquire(second, tmp_path, 50, kill=lambda pid: (_ for _ in ()).throw(AssertionError("끝내면 안 됨")))
    first.unlock()


def test_unmarked_old_holder_is_taken_over(tmp_path):
    first = _held(tmp_path, None)
    second = QLockFile(str(tmp_path / "agent.lock"))
    assert si.acquire(second, tmp_path, 50, kill=lambda pid: first.unlock())
    second.unlock()


def test_legacy_startup_entries_detected():
    assert not win_signals.is_legacy_entry("CatchTeacher", r'"C:\x\CatchTeacher.exe"')  # 우리 항목은 남긴다
    assert win_signals.is_legacy_entry("CatchTeacher-test", r'"C:\Users\a\Downloads\CatchTeacher.exe"')
    assert win_signals.is_legacy_entry("선생님 호출 시험판", "")
    assert win_signals.is_legacy_entry("Updater", r'"C:\TeacherCall\agent.exe"')
    assert not win_signals.is_legacy_entry("OneDrive", r'"C:\Program Files\OneDrive\OneDrive.exe"')
