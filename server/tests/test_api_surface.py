"""PLAN 5장의 모든 경로가 있고, 인증·오류 형식이 맞는지."""

import pytest

PLAN_ROUTES = [
    ("GET", "/api/healthz"), ("POST", "/api/students/register"), ("POST", "/api/students/unregister"),
    ("POST", "/api/devices/pair"), ("GET", "/api/me"), ("GET", "/api/offices"),
    ("GET", "/api/offices/{office_id}/teachers"), ("POST", "/api/calls"), ("GET", "/api/calls/{call_id}"),
    ("POST", "/api/calls/{call_id}/cancel"), ("POST", "/api/calls/{call_id}/respond"),
    ("GET", "/api/teacher/calls"), ("POST", "/api/teacher/signal"), ("PUT", "/api/teacher/presence"),
    ("PUT", "/api/teacher/call-mode"), ("GET", "/api/teacher/call-rules"), ("PUT", "/api/teacher/call-rules"),
    ("POST", "/api/teacher/phone-code"), ("POST", "/api/push/subscriptions"), ("DELETE", "/api/push/subscriptions"),
    ("POST", "/api/push/fcm"), ("DELETE", "/api/push/fcm"), ("GET", "/api/push/public-key"),
    ("GET", "/api/teachers/{teacher_id}/slots"), ("POST", "/api/appointments"), ("GET", "/api/appointments/mine"),
    ("POST", "/api/appointments/{appointment_id}/cancel"), ("POST", "/api/appointments/{appointment_id}/decide"),
    ("GET", "/api/teacher/availability"), ("POST", "/api/teacher/availability"),
    ("DELETE", "/api/teacher/availability/{rule_id}"), ("POST", "/api/teacher/slots"),
    ("POST", "/api/teacher/slots/{slot_id}/close"), ("PUT", "/api/teacher/settings"),
    ("GET", "/api/stream"), ("GET", "/api/snapshot"),
]


def test_all_plan_routes_exist(app):
    paths = app.openapi()["paths"]
    have = {(m.upper(), p) for p, v in paths.items() for m in v}
    missing = [r for r in PLAN_ROUTES if r not in have]
    assert not missing


def test_healthz(client):
    r = client.get("/api/healthz")
    assert r.status_code == 200 and r.json() == {"ok": True, "db": True, "scheduler": True}


def test_healthz_fails_with_503_when_db_is_down(client, monkeypatch):
    """바깥 감시 서비스는 상태 코드만 본다."""
    from app import main

    monkeypatch.setattr(main, "get_engine", lambda: (_ for _ in ()).throw(RuntimeError("db")))
    r = client.get("/api/healthz")
    assert r.status_code == 503 and r.json()["ok"] is False and r.json()["db"] is False


def test_healthz_fails_when_scheduler_stalls(settings, engine, monkeypatch):
    from fastapi.testclient import TestClient

    from app import main

    monkeypatch.setattr(main, "_tick", lambda _s: (_ for _ in ()).throw(RuntimeError("tick")))
    with TestClient(main.create_app(settings)) as c:
        assert c.get("/api/healthz").status_code == 200  # 막 켜진 동안은 정상
        monkeypatch.setattr(main, "_last_tick_ok", main.time.monotonic() - main.SCHEDULER_STALL_S - 1)
        r = c.get("/api/healthz")
        assert r.status_code == 503 and r.json() == {"ok": False, "db": True, "scheduler": False}


@pytest.mark.parametrize("method,path", [r for r in PLAN_ROUTES if r[1] not in (
    "/api/healthz", "/api/students/register", "/api/devices/pair")])
def test_protected_routes_need_auth(bare_client, method, path):
    url = path.replace("{office_id}", "1").replace("{call_id}", "x").replace("{teacher_id}", "1") \
        .replace("{appointment_id}", "x").replace("{rule_id}", "1").replace("{slot_id}", "1")
    if "slots" in url and method == "GET":
        url += "?from=2027-03-02&to=2027-03-03"
    r = bare_client.request(method, url, json={})
    # 본문 검사(400)보다 인증(401)이 먼저일 필요는 없지만, 성공하거나 501이 되면 안 된다.
    assert r.status_code in (400, 401), (method, path, r.status_code)
    assert set(r.json()) == {"error"}


def test_unimplemented_route_returns_501_in_error_format(engine, client):
    client.post("/api/students/register", json={"student_id": "10215"})
    r = client.get("/api/appointments/mine")
    assert r.status_code == 501
    assert r.json()["error"]["code"] == "not_implemented"


def test_student_cannot_use_teacher_routes(engine, client):
    client.post("/api/students/register", json={"student_id": "10215"})
    r = client.put("/api/teacher/presence", json={"status": "PRESENT"})
    assert r.status_code == 403


def test_validation_error_does_not_echo_input(engine, client):
    r = client.post("/api/devices/pair", json={"code": "SECRET99", "client": "nope"})
    assert r.status_code == 400 and "SECRET99" not in r.text


def test_office_teachers_listing(seeded, client):
    client.post("/api/students/register", json={"student_id": "10215"})
    offices = client.get("/api/offices").json()
    a = next(o for o in offices if o["name"] == "교무실A")
    teachers = client.get(f"/api/offices/{a['id']}/teachers").json()
    assert [t["name"] for t in teachers] == ["예시교사1", "예시교사2"]
    assert all(t["status"] == "AWAY" and t["callable"] is False for t in teachers)
