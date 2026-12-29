"""실제 서버(../server)를 띄워 등록 → 실시간 상태 → 호출 알림 → 응답 → 등록 폐기까지 확인한다.

서버 의존성이 필요해서 기본으로는 건너뛴다: CATCHTEACHER_E2E=1 uv run pytest tests/test_server_e2e.py
화면은 offscreen이고 실제 Windows 결과가 아니다.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtTest import QTest

pytestmark = pytest.mark.skipif(os.environ.get("CATCHTEACHER_E2E") != "1", reason="CATCHTEACHER_E2E=1일 때만")

SERVER = Path(__file__).resolve().parents[2] / "server"
TEMPLATES = SERVER.parent / "data-templates"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    port = _free_port()
    db = tmp_path_factory.mktemp("srv") / "e2e.db"
    env = {**os.environ, "TC_DOMAIN": f"127.0.0.1:{port}", "TC_DB_PATH": str(db), "TC_DEV_INSECURE_HTTP": "1"}

    def cli(*args: str) -> str:
        out = subprocess.run(["uv", "run", "python", "-m", "app.cli", *args], cwd=SERVER, env=env,
                             capture_output=True, text=True, check=True)
        return out.stdout

    cli("init-db")
    cli("import", "offices", str(TEMPLATES / "offices.csv"))
    cli("import", "teachers", str(TEMPLATES / "teachers.csv"))

    def code(*args: str) -> str:
        return re.search(r"등록 코드: (\S+)", cli("pair-code", *args)).group(1)

    proc = subprocess.Popen(
        ["uv", "run", "uvicorn", "--factory", "app.main:create_app", "--host", "127.0.0.1", "--port", str(port), "--workers", "1"],
        cwd=SERVER, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(base + "/api/healthz").status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.2)
    yield {"base": base, "code": code}
    proc.terminate()
    proc.wait(10)


def wait_until(pred, ms=8000):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        if pred():
            return True
        QTest.qWait(50)
    return False


def kiosk_client(server) -> httpx.Client:
    base = server["base"]
    k = httpx.Client(base_url=base, headers={"Origin": base})
    r = k.post("/api/devices/pair", json={"code": server["code"]("kiosk", "교무실A"), "label": "e2e", "client": "web"})
    assert r.status_code == 200, r.text
    return k


def test_register_connect_call_respond_revoke(qapp, server, monkeypatch):
    from catchteacher_agent.server_backend import ServerBackend
    from catchteacher_agent.ui.pair_dialog import register

    reg = register(server["base"], server["code"]("teacher", "예시교사1"))
    assert reg.teacher_name == "예시교사1" and reg.token

    b = ServerBackend(reg.server_url, reg.token)
    alerts, closed, errors, unauth = [], [], [], []
    b.alert.connect(alerts.append)
    b.closed.connect(closed.append)
    b.error.connect(errors.append)
    b.unauthorized.connect(lambda: unauth.append(1))
    b.start()
    try:
        assert wait_until(lambda: b.state.connected), "SSE snapshot을 받지 못함"
        assert b.teacher_name == "예시교사1"

        b.set_mode("present")
        assert wait_until(lambda: b.state.status == "PRESENT" and b.state.callable)
        b.set_mode("dnd")
        assert wait_until(lambda: b.state.call_mode == "DND" and not b.state.callable)
        b.set_mode("present")
        assert wait_until(lambda: b.state.call_mode == "FREE" and b.state.callable)
        b.set_note("회의 중")
        assert wait_until(lambda: b.state.note == "회의 중")

        # 복도 화면에서 학번으로 호출 → PC 즉시 알림
        k = kiosk_client(server)
        teacher_id = b.teacher_id
        r = k.post("/api/calls", json={"teacher_id": teacher_id, "category": "question",
                                       "auth": {"method": "manual", "student_id": "10203"}})
        assert r.status_code in (200, 201), r.text
        assert wait_until(lambda: len(alerts) == 1)
        assert alerts[0].student_id == "10203" and alerts[0].category == "question"
        assert len(b.state.pending) == 1

        b.respond(alerts[0].id, "now")
        assert wait_until(lambda: b.state.pending == [] and closed == [alerts[0].id])
        assert b.state.calls[0].status == "ACCEPTED_NOW" and b.state.missed == []

        # "N분 뒤 나가기": 분을 정해 응답하면 서버가 그 값을 기록한다
        r = k.post("/api/calls", json={"teacher_id": teacher_id, "category": "consult",
                                       "auth": {"method": "manual", "student_id": "10205"}})
        assert r.status_code in (200, 201), r.text
        assert wait_until(lambda: len(alerts) == 2)
        b.respond(alerts[1].id, "later", 12)
        assert wait_until(lambda: b.state.pending == [])
        mine = [c for c in b.api.snapshot()["calls"] if c["id"] == alerts[1].id]
        assert mine[0]["status"] == "ACCEPTED_LATER" and mine[0]["later_minutes"] == 12 and not errors

        # '어려움'을 고르면 상태가 방해금지로 바뀐다
        r = k.post("/api/calls", json={"teacher_id": teacher_id, "category": "etc",
                                       "auth": {"method": "manual", "student_id": "10206"}})
        assert r.status_code in (200, 201), r.text
        assert wait_until(lambda: len(alerts) == 3)
        b.respond(alerts[2].id, "decline")
        assert wait_until(lambda: b.state.call_mode == "DND" and not b.state.callable)
        b.set_mode("present")
        assert wait_until(lambda: b.state.call_mode == "FREE" and b.state.callable)

        # 미리 줄서기: 복도에서 남기면 PC 목록에 뜨고, '확인'을 누르면 서버에서 지워진다
        r = k.post("/api/waitlist", json={"teacher_id": teacher_id, "student_id": "10204"})
        assert r.status_code == 201, r.text
        assert wait_until(lambda: [w.student_id for w in b.state.waitlist] == ["10204"])
        b.waitlist_done(b.state.waitlist[0].id)
        assert wait_until(lambda: b.state.waitlist == ())
        assert b.api.waitlist() == []

        # 같은 선생님으로 새 PC를 등록하면 이 PC는 폐기 → 다시 등록하라고 알림
        register(server["base"], server["code"]("teacher", "예시교사1"))
        assert wait_until(lambda: unauth, ms=15000)
        assert errors == []
    finally:
        b.stop()
        b.deleteLater()  # Qt 객체를 정리하지 않으면 pytest 종료 때 가끔 비정상 종료(139)한다
        QTest.qWait(50)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_wrong_code_message(server):
    from catchteacher_agent.client import ApiError
    from catchteacher_agent.ui.pair_dialog import register

    with pytest.raises(ApiError) as e:
        register(server["base"], "ABCDEFGH")
    assert e.value.code == "invalid_code"


def test_register_by_korean_name(server):
    from catchteacher_agent.client import ApiError
    from catchteacher_agent.ui.pair_dialog import register

    reg = register(server["base"], "예시교사2", server["code"]("school"))
    assert reg.teacher_name == "예시교사2" and reg.token
    with pytest.raises(ApiError) as e:
        register(server["base"], "예시교사2")
    assert e.value.code == "school_code_required"  # 이름만으로는 등록되지 않는다
    with pytest.raises(ApiError) as e:
        register(server["base"], "없는선생님", server["code"]("school"))
    assert e.value.code == "unknown_teacher"
