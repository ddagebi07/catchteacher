"""한 PC에서 선생님 호출 프로그램이 하나만 돌게 한다(사용자 지시 2026-12-01).

예전 시험판이 시작 때 먼저 떠서 새 버전이 "이미 실행 중"으로 못 뜨는 일을 막기 위해, 새 번호의 빌드가 나중에 켜지면
더 낮은 번호(또는 번호를 적어 두지 않은 옛 빌드)로 돌고 있는 프로그램을 끝내고 자리를 넘겨받는다.
같거나 더 높은 번호가 이미 돌고 있으면 새로 켜진 쪽이 물러난다.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtCore import QLockFile

log = logging.getLogger("catchteacher")

BUILD_FILE = "agent.build"
WAIT_AFTER_KILL_MS = 5000


def write_build(folder: Path, build: int) -> None:
    try:
        (folder / BUILD_FILE).write_text(str(int(build)), encoding="utf-8")
    except OSError as e:
        log.warning("빌드 번호 기록 실패: %s", e)


def read_build(folder: Path) -> int | None:
    try:
        return int((folder / BUILD_FILE).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def should_take_over(holder_build: int | None, my_build: int) -> bool:
    """실행 중인 쪽이 번호를 안 남긴 옛 빌드이거나 나보다 낮으면 넘겨받는다. 개발 실행(번호 0)은 남을 끝내지 않는다."""
    if my_build <= 0:
        return False
    return holder_build is None or holder_build < my_build


def kill_pid(pid: int) -> None:
    """같은 사용자의 프로세스를 끝낸다(관리자 권한 불필요). Windows가 아니면 아무것도 하지 않는다."""
    if sys.platform != "win32" or pid <= 0:
        return
    subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, check=False, timeout=10)


def acquire(lock: QLockFile, folder: Path, my_build: int, *, wait_ms: int = 100, kill=kill_pid) -> bool:  # noqa: ANN001
    """잠금을 얻으면 True. 못 얻으면 넘겨받을 수 있는지 보고, 되면 끝낸 뒤 다시 시도한다."""
    if lock.tryLock(wait_ms):
        write_build(folder, my_build)
        return True
    info = lock.getLockInfo()  # PySide6 6.12: (pid, 호스트, 프로그램 이름), 읽지 못하면 None
    pid = int(info[0]) if info else 0
    holder = read_build(folder)
    if not (pid and should_take_over(holder, my_build)):
        return False
    log.info("더 낮은 번호(%s)가 돌고 있어 끝내고 넘겨받음", holder)
    kill(pid)
    time.sleep(0.5)
    lock.removeStaleLockFile()
    if lock.tryLock(WAIT_AFTER_KILL_MS):
        write_build(folder, my_build)
        return True
    return False
