"""PC 프로그램 자동 업데이트(docs/TOOLBAR_PLAN.md 5장).

흐름: 서버 `GET /api/agent/latest`(등록 없이 공개)로 최신 빌드 번호를 보고, 지금 것보다 크면 `/api/agent/download`로
받아 `%APPDATA%\\TeacherCall\\update\\`에 둔다(SHA-256 확인). 설치는 호출이 없고 PC를 잠시 안 쓸 때, 아니면 다음 시작 때 한다.
실행 중인 exe는 Windows에서도 이름은 바꿀 수 있으므로 `CatchTeacher.exe`를 `.old`로 바꾸고 새 파일을 그 자리에 둔 뒤 다시 띄운다.
설치 위치는 선생님이 둔 그대로다(설치 프로그램은 T5의 다음 단계).

해시는 같은 서버에서 오므로 전송 오류·반쯤 받은 파일을 거르는 용도다. 서버는 GitHub Releases의 해시를 확인한 뒤에만 파일을 둔다(deploy/fetch-agent.sh).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
from PySide6.QtCore import QObject, Signal

from catchteacher_agent import BUILD, VERSION

log = logging.getLogger("catchteacher")

CHECK_FIRST_S = 20  # 시작 직후 확인까지
CHECK_EVERY_S = 3600  # 이후 1시간마다
INSTALL_IDLE_S = 600  # 자동 설치는 PC를 10분 안 썼을 때
_SHA = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class Latest:
    build: int
    version: str
    sha256: str
    size: int


def parse_latest(d: object) -> Latest | None:
    try:
        assert isinstance(d, dict)
        sha = str(d["sha256"]).lower()
        latest = Latest(int(d["build"]), str(d.get("version", "")), sha, int(d["size"]))
    except (AssertionError, KeyError, TypeError, ValueError):
        return None
    return latest if latest.build > 0 and latest.size > 0 and _SHA.match(sha) else None


def is_newer(latest: Latest, current_build: int | None = None) -> bool:
    """개발 실행(빌드 0)은 스스로 바꾸지 않는다."""
    cur = BUILD if current_build is None else current_build
    return cur > 0 and latest.build > cur


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def update_dir(folder: Path) -> Path:
    d = folder / "update"
    d.mkdir(parents=True, exist_ok=True)
    return d


def exe_path() -> Path | None:
    """컴파일한 onefile exe의 실제 경로. 개발 실행(python)이면 None이라 스스로 교체하지 않는다."""
    if "__compiled__" not in globals():
        return None
    p = Path(os.path.abspath(sys.argv[0]))
    return p if p.suffix.lower() == ".exe" and p.is_file() else None


def staged(folder: Path) -> Latest | None:
    """받아 둔 새 버전. 파일이 온전하고(크기·해시) 지금 것보다 새 것일 때만."""
    d = folder / "update"
    try:
        info = parse_latest(json.loads((d / "staged.json").read_text(encoding="utf-8")))
        exe = d / "CatchTeacher.exe"
        if info is None or not is_newer(info) or exe.stat().st_size != info.size or sha256_file(exe) != info.sha256:
            return None
    except (OSError, ValueError):
        return None
    return info


def clear_staged(folder: Path) -> None:
    shutil.rmtree(folder / "update", ignore_errors=True)


def fetch_latest(client: httpx.Client, base: str) -> Latest | None:
    r = client.get(f"{base}/api/agent/latest")
    if r.status_code == 404:
        return None  # 서버에 아직 올라온 것이 없다
    r.raise_for_status()
    return parse_latest(r.json())


def download(client: httpx.Client, base: str, latest: Latest, folder: Path) -> None:
    """내려받아 해시를 확인한 뒤에만 staged.json을 쓴다(받는 도중에 꺼져도 반쪽 파일이 설치되지 않는다)."""
    d = update_dir(folder)
    (d / "staged.json").unlink(missing_ok=True)
    part = d / "CatchTeacher.exe.part"
    h = hashlib.sha256()
    with client.stream("GET", f"{base}/api/agent/download", timeout=httpx.Timeout(30, read=120)) as r:
        r.raise_for_status()
        with part.open("wb") as f:
            for chunk in r.iter_bytes(1 << 16):
                h.update(chunk)
                f.write(chunk)
    if part.stat().st_size != latest.size or h.hexdigest() != latest.sha256:
        part.unlink(missing_ok=True)
        raise ValueError("받은 파일이 최신판 정보와 다릅니다")
    part.replace(d / "CatchTeacher.exe")
    (d / "staged.json").write_text(
        json.dumps({"build": latest.build, "version": latest.version, "sha256": latest.sha256, "size": latest.size}),
        encoding="utf-8",
    )


def check_and_download(base: str, folder: Path, transport: httpx.BaseTransport | None = None) -> Latest | None:
    """새 버전을 받아 두고 그 정보를 돌려준다. 새 것이 없으면 None."""
    with httpx.Client(timeout=15, transport=transport, headers={"User-Agent": f"CatchTeacher-Agent/{VERSION}"}) as c:
        latest = fetch_latest(c, base)
        if latest is None or not is_newer(latest):
            return None
        have = staged(folder)
        if have is None or have.build != latest.build:
            download(c, base, latest, folder)
        return latest


def swap(folder: Path, exe: Path) -> None:
    """받아 둔 새 exe를 exe 자리에 둔다. 중간에 실패하면 원래대로 돌려놓는다."""
    src = folder / "update" / "CatchTeacher.exe"
    new = exe.with_name(exe.name + ".new")
    old = exe.with_name(exe.name + ".old")
    info = staged(folder)
    if info is None:
        raise ValueError("설치할 새 버전이 없습니다")
    shutil.copyfile(src, new)  # 같은 폴더(같은 볼륨)에 먼저 복사해 이름 바꾸기만 남긴다
    if sha256_file(new) != info.sha256:
        new.unlink(missing_ok=True)
        raise ValueError("복사한 파일 확인 실패")
    old.unlink(missing_ok=True)
    exe.rename(old)  # 실행 중이어도 이름은 바꿀 수 있다
    try:
        new.rename(exe)
    except OSError:
        old.rename(exe)
        new.unlink(missing_ok=True)
        raise
    clear_staged(folder)


def relaunch(exe: Path) -> None:
    """새 exe를 따로 띄운다. onefile 부모 표시(NUITKA_*)를 물려주면 새 프로그램이 자식으로 착각하므로 뺀다."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("NUITKA_")}
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    subprocess.Popen([str(exe), "--after-update"], env=env, creationflags=flags, close_fds=True)  # noqa: S603


def install_now(folder: Path) -> bool:
    """받아 둔 것을 설치하고 새 프로그램을 띄운다. 성공하면 True(이 프로그램은 곧 끝나야 한다)."""
    exe = exe_path()
    if exe is None:
        return False
    try:
        swap(folder, exe)
    except (OSError, ValueError) as e:
        log.warning("업데이트 설치 실패: %s", e)
        return False
    log.info("업데이트 설치 완료, 다시 시작")
    relaunch(exe)
    return True


class UpdateManager(QObject):
    status = Signal(str)  # 설정 탭에 보일 한 줄

    def __init__(self, base_url: str, folder: Path, enabled: bool = True) -> None:
        super().__init__()
        self.base, self.folder, self.enabled = base_url.rstrip("/"), folder, enabled
        self.pending: Latest | None = staged(folder)
        self.failed_build = 0
        self._busy = False
        self._next = time.monotonic() + CHECK_FIRST_S
        self.text = ""

    # 화면용
    def _say(self, text: str) -> None:
        self.text = text
        self.status.emit(text)

    def describe(self) -> str:
        if exe_path() is None:
            return f"버전 {VERSION} · 개발 실행이라 자동 업데이트를 하지 않습니다"
        if not self.enabled:
            return f"버전 {VERSION} · 자동 업데이트 꺼짐"
        return self.text or f"버전 {VERSION}"

    def check_now(self) -> None:
        self._next = 0.0

    def tick(self, idle_s: int | None, calls_waiting: bool, ui_open: bool) -> bool:
        """1초마다 부른다. 설치해서 곧 끝나야 하면 True."""
        if not self.enabled or exe_path() is None:
            return False
        if time.monotonic() >= self._next and not self._busy:
            self._next = time.monotonic() + CHECK_EVERY_S
            self._busy = True
            threading.Thread(target=self._check, daemon=True).start()
        if (
            self.pending
            and self.pending.build != self.failed_build
            and not calls_waiting
            and not ui_open
            and idle_s is not None
            and idle_s >= INSTALL_IDLE_S
        ):
            return self.install()
        return False

    def install(self) -> bool:
        if not self.pending:
            return False
        build = self.pending.build
        if install_now(self.folder):
            return True
        self.failed_build = build  # 같은 버전을 계속 다시 시도하지 않는다(새 버전이 올라오면 다시 시도)
        self._say("업데이트를 설치하지 못했습니다. 프로그램 위치에 쓸 수 없을 수 있어요.")
        return False

    def _check(self) -> None:
        try:
            latest = check_and_download(self.base, self.folder)
            if latest is None:
                self.pending = None
                self._say(f"최신 버전입니다 · {VERSION}")
            else:
                self.pending = staged(self.folder)
                if self.pending:
                    self._say(f"새 버전 {latest.version} 준비됨 · PC를 잠시 쉴 때나 다시 시작할 때 설치합니다")
        except (httpx.HTTPError, OSError, ValueError) as e:
            log.info("업데이트 확인 실패: %s", type(e).__name__)
            self._say(f"업데이트를 확인하지 못했습니다 · {VERSION}")
        finally:
            self._busy = False


def apply_at_start(folder: Path) -> bool:
    """시작할 때 이미 받아 둔 새 버전이 있으면 바로 설치하고 True(이 프로그램은 끝나야 한다)."""
    if staged(folder) is None:
        return False
    return install_now(folder)


def cleanup_old(folder: Path) -> None:
    """지난 업데이트가 남긴 .old 파일과 받다 만 파일을 지운다(오래된 실행 폴더는 Nuitka가 버전별로 따로 둔다)."""
    exe = exe_path()
    if exe is not None:
        for suffix in (".new",):
            exe.with_name(exe.name + suffix).unlink(missing_ok=True)
    (folder / "update" / "CatchTeacher.exe.part").unlink(missing_ok=True)
