from sqlalchemy import select

from app import clock
from app.models import AuditLog, Device

from .conftest import ORIGIN


def reg(client, sid="10215", shared=False, **kw):
    return client.post("/api/students/register", json={"student_id": sid, "shared": shared}, **kw)


def test_register_sets_cookie_and_me(engine, client):
    r = reg(client)
    assert r.status_code == 200, r.text
    assert r.json()["student_id"] == "10215"
    me = client.get("/api/me").json()
    assert me["device_kind"] == "student_web" and me["student_id"] == "10215"


def test_student_id_must_be_five_digits(engine, client):
    for bad in ["1234", "123456", "abcde", "12 34", ""]:
        r = reg(client, bad)
        assert r.status_code == 400, bad
        assert r.json()["error"]["code"] in ("invalid_student_id", "invalid_request")


def test_requires_site_origin(engine, bare_client):
    assert reg(bare_client).status_code == 403
    assert reg(bare_client, headers={"Origin": "https://evil.example"}).status_code == 403


def test_fourth_personal_device_evicts_oldest(engine, app, db):
    from fastapi.testclient import TestClient

    clients = []
    for i in range(4):
        c = TestClient(app, base_url="https://call.test", headers={"Origin": ORIGIN})
        clock.advance(seconds=1)
        assert reg(c).status_code == 200
        clients.append(c)
    assert clients[0].get("/api/me").status_code == 401
    for c in clients[1:]:
        assert c.get("/api/me").status_code == 200
    assert db.scalar(select(AuditLog).where(AuditLog.action == "student.device_evicted")) is not None


def test_shared_computer_expires_after_one_hour_and_not_counted(engine, app):
    from fastapi.testclient import TestClient

    shared = TestClient(app, base_url="https://call.test", headers={"Origin": ORIGIN})
    r = reg(shared, shared=True)
    assert "Max-Age" not in r.headers["set-cookie"]  # 세션 쿠키
    for _ in range(3):
        c = TestClient(app, base_url="https://call.test", headers={"Origin": ORIGIN})
        assert reg(c).status_code == 200
    assert shared.get("/api/me").status_code == 200  # 3대 제한에서 제외
    clock.advance(minutes=59, seconds=59)
    assert shared.get("/api/me").status_code == 200
    clock.advance(seconds=1)
    assert shared.get("/api/me").status_code == 401


def test_unregister_then_401(engine, client):
    reg(client)
    r = client.post("/api/students/unregister")
    assert r.status_code == 200
    assert client.get("/api/me").status_code == 401


def test_cookie_write_needs_origin(engine, client, app):
    reg(client)
    cookie = client.cookies.get("__Host-device")
    from fastapi.testclient import TestClient

    other = TestClient(app, base_url="https://call.test")
    other.cookies.set("__Host-device", cookie)
    assert other.get("/api/me").status_code == 200  # 읽기는 Origin 검사 없음
    r = other.post("/api/students/unregister", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_reregister_same_browser_replaces_device(engine, client, db):
    reg(client, "10215")
    reg(client, "31021")
    assert client.get("/api/me").json()["student_id"] == "31021"
    alive = db.scalars(select(Device).where(Device.revoked_at.is_(None))).all()
    assert [d.student_id for d in alive] == ["31021"]


def test_allowed_cidrs(engine, settings, client, monkeypatch):
    monkeypatch.setattr(settings, "STUDENT_ALLOWED_CIDRS", ["10.0.0.0/8"])
    r = reg(client)  # TestClient의 주소는 testclient(=IP 아님)
    assert r.status_code == 403 and r.json()["error"]["code"] == "network_not_allowed"


def test_register_rate_limited_per_ip(engine, client):
    for i in range(30):
        assert reg(client, f"101{i + 1:02d}").status_code == 200
    r = reg(client, "20101")
    assert r.status_code == 429


def test_student_id_rule(engine, client):
    """학년 1~3, 반 01~10, 번호 01~30(사용자 지시 2026-12-01)."""
    for bad in ("40101", "10001", "11101", "10100", "10131", "1010", "abcde"):
        r = reg(client, bad)
        assert r.status_code == 400 and r.json()["error"]["message"] == "학번을 다시 확인해 주세요.", bad
    for good in ("10101", "31030", "21015"):
        assert reg(client, good).status_code == 200, good
