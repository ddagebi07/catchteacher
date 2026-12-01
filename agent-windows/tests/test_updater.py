"""자동 업데이트: 최신판 확인, 내려받기와 해시 확인, 제자리 교체(Linux에서도 되는 파일 동작)."""

import hashlib
import json

import httpx
import pytest

from catchteacher_agent import updater

EXE = b"MZ new build"
SHA = hashlib.sha256(EXE).hexdigest()
META = {"build": 20, "version": "0.4.20", "sha256": SHA, "size": len(EXE), "url": "/api/agent/download"}


@pytest.fixture(autouse=True)
def current_build(monkeypatch):
    monkeypatch.setattr(updater, "BUILD", 10)


def server(meta=META, body=EXE, hits=None):
    def handler(req: httpx.Request) -> httpx.Response:
        if hits is not None:
            hits.append(req.url.path)
        if req.url.path == "/api/agent/latest":
            return httpx.Response(404 if meta is None else 200, json=meta or {"error": {"code": "agent_unavailable"}})
        if req.url.path == "/api/agent/download":
            return httpx.Response(200, content=body)
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_parse_latest_rejects_bad_data():
    assert updater.parse_latest(META).build == 20
    for bad in (None, {}, {**META, "sha256": "zz"}, {**META, "build": 0}, {**META, "size": 0}, {**META, "build": "x"}):
        assert updater.parse_latest(bad) is None


def test_is_newer_only_for_real_builds(monkeypatch):
    latest = updater.parse_latest(META)
    assert updater.is_newer(latest)
    monkeypatch.setattr(updater, "BUILD", 20)
    assert not updater.is_newer(latest)  # 같은 번호
    monkeypatch.setattr(updater, "BUILD", 0)
    assert not updater.is_newer(latest)  # 개발 실행은 바꾸지 않는다


def test_download_verifies_hash_and_stages(tmp_path):
    got = updater.check_and_download("https://x", tmp_path, server())
    assert got.build == 20
    assert updater.staged(tmp_path).build == 20
    assert (tmp_path / "update" / "CatchTeacher.exe").read_bytes() == EXE
    assert not (tmp_path / "update" / "CatchTeacher.exe.part").exists()


def test_already_staged_is_not_downloaded_again(tmp_path):
    updater.check_and_download("https://x", tmp_path, server())
    hits: list[str] = []
    updater.check_and_download("https://x", tmp_path, server(hits=hits))
    assert hits == ["/api/agent/latest"]


def test_not_newer_or_missing_downloads_nothing(tmp_path, monkeypatch):
    hits: list[str] = []
    assert updater.check_and_download("https://x", tmp_path, server(None, hits=hits)) is None
    monkeypatch.setattr(updater, "BUILD", 20)
    assert updater.check_and_download("https://x", tmp_path, server(hits=hits)) is None
    assert "/api/agent/download" not in hits


def test_corrupt_download_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        updater.check_and_download("https://x", tmp_path, server(body=b"MZ tampered!"))
    assert updater.staged(tmp_path) is None
    assert not (tmp_path / "update" / "CatchTeacher.exe.part").exists()


def test_staged_ignores_modified_file(tmp_path):
    updater.check_and_download("https://x", tmp_path, server())
    (tmp_path / "update" / "CatchTeacher.exe").write_bytes(b"MZ other.....")
    assert updater.staged(tmp_path) is None


def test_staged_ignored_once_we_are_that_build(tmp_path, monkeypatch):
    updater.check_and_download("https://x", tmp_path, server())
    monkeypatch.setattr(updater, "BUILD", 20)
    assert updater.staged(tmp_path) is None


def test_swap_replaces_in_place_and_keeps_old(tmp_path):
    folder, exe = tmp_path / "data", tmp_path / "apps" / "CatchTeacher.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ old build")
    updater.check_and_download("https://x", folder, server())
    updater.swap(folder, exe)
    assert exe.read_bytes() == EXE
    assert exe.with_name("CatchTeacher.exe.old").read_bytes() == b"MZ old build"
    assert not exe.with_name("CatchTeacher.exe.new").exists()
    assert not (folder / "update").exists()  # 설치했으니 받아 둔 것은 지운다


def test_swap_rolls_back_when_rename_fails(tmp_path, monkeypatch):
    folder, exe = tmp_path / "data", tmp_path / "CatchTeacher.exe"
    exe.write_bytes(b"MZ old build")
    updater.check_and_download("https://x", folder, server())
    real = type(exe).rename
    calls = []

    def flaky(self, target):
        calls.append(self.name)
        if self.name.endswith(".new"):
            raise PermissionError("locked")
        return real(self, target)

    monkeypatch.setattr(type(exe), "rename", flaky)
    with pytest.raises(PermissionError):
        updater.swap(folder, exe)
    monkeypatch.setattr(type(exe), "rename", real)
    assert exe.read_bytes() == b"MZ old build"  # 원래대로
    assert not exe.with_name("CatchTeacher.exe.new").exists()
    assert updater.staged(folder) is not None  # 다시 시도할 수 있다


def test_swap_without_staged_raises(tmp_path):
    exe = tmp_path / "CatchTeacher.exe"
    exe.write_bytes(b"x")
    with pytest.raises(ValueError):
        updater.swap(tmp_path, exe)


def test_dev_run_never_replaces_itself(tmp_path):
    assert updater.exe_path() is None  # 컴파일하지 않았다
    updater.check_and_download("https://x", tmp_path, server())
    assert updater.install_now(tmp_path) is False
    assert updater.apply_at_start(tmp_path) is False


def test_manager_installs_only_when_quiet(tmp_path, qapp, monkeypatch):
    monkeypatch.setattr(updater, "exe_path", lambda: tmp_path / "CatchTeacher.exe")
    installed = []
    monkeypatch.setattr(updater, "install_now", lambda folder: installed.append(1) or True)
    updater.check_and_download("https://x", tmp_path, server())
    m = updater.UpdateManager("https://x", tmp_path)
    m._next = 1e18  # 확인은 건너뛴다
    assert m.pending.build == 20
    assert m.tick(60, False, False) is False  # 아직 PC를 쓰는 중
    assert m.tick(updater.INSTALL_IDLE_S, True, False) is False  # 호출이 기다린다
    assert m.tick(updater.INSTALL_IDLE_S, False, True) is False  # 팝업·알림이 열려 있다
    assert m.tick(None, False, False) is False  # 쉬는 시간을 모른다
    assert not installed
    assert m.tick(updater.INSTALL_IDLE_S, False, False) is True
    assert installed


def test_manager_does_not_retry_failed_build(tmp_path, qapp, monkeypatch):
    monkeypatch.setattr(updater, "exe_path", lambda: tmp_path / "CatchTeacher.exe")
    attempts = []
    monkeypatch.setattr(updater, "install_now", lambda folder: attempts.append(1) or False)
    updater.check_and_download("https://x", tmp_path, server())
    m = updater.UpdateManager("https://x", tmp_path)
    m._next = 1e18
    for _ in range(3):
        assert m.tick(9999, False, False) is False
    assert len(attempts) == 1
    assert "설치하지 못했습니다" in m.text


def test_manager_off_does_nothing(tmp_path, qapp, monkeypatch):
    monkeypatch.setattr(updater, "exe_path", lambda: tmp_path / "CatchTeacher.exe")
    monkeypatch.setattr(updater, "install_now", lambda folder: pytest.fail("꺼져 있으면 설치하지 않는다"))
    updater.check_and_download("https://x", tmp_path, server())
    m = updater.UpdateManager("https://x", tmp_path, enabled=False)
    assert m.tick(9999, False, False) is False
