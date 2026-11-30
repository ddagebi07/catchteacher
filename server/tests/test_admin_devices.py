"""관리자 웹 등록 코드 발급과 기기 폐기(사용자 지시 2026-12-01)."""

from sqlalchemy import select

from app.models import AuditLog, PairingCode


def test_issue_codes_and_pair(world, bare_client, client):
    w = world
    h = w["admin"]
    r = bare_client.post("/api/admin/pair-codes", json={"target": "kiosk", "office_id": w["office"].id}, headers=h)
    assert r.status_code == 201 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["for_name"] == "교무실A" and len(body["code"]) == 9 and body["code"][4] == "-"
    # 코드 원문은 DB와 감사 기록에 없다
    raw = body["code"].replace("-", "")
    assert all(raw not in (p.code_hash or "") for p in w["db"].scalars(select(PairingCode)).all())
    assert all(raw not in str(a.detail) for a in w["db"].scalars(select(AuditLog)).all())
    r = client.post("/api/devices/pair", json={"code": body["code"], "client": "web"})
    assert r.json()["device_kind"] == "kiosk"


def test_teacher_code_and_validation(world, bare_client):
    w = world
    h = w["admin"]
    r = bare_client.post("/api/admin/pair-codes", json={"target": "teacher", "teacher_id": w["t1"].id}, headers=h)
    assert r.json()["for_name"] == "예시교사1T"
    assert bare_client.post("/api/admin/pair-codes", json={"target": "teacher"}, headers=h).json()["error"][
        "code"] == "wrong_teacher"
    assert bare_client.post("/api/admin/pair-codes", json={"target": "board"}, headers=h).json()["error"][
        "code"] == "wrong_office"
    assert bare_client.post("/api/admin/pair-codes", json={"target": "admin"}, headers=h).status_code == 201


def test_only_admin(world, bare_client):
    w = world
    for hh in (w["kiosk"], w["teacher1"], w["board"]):
        assert bare_client.post("/api/admin/pair-codes", json={"target": "admin"}, headers=hh).status_code == 403
        assert bare_client.get("/api/admin/devices", headers=hh).status_code == 403


def test_list_and_revoke(world, bare_client):
    w = world
    h = w["admin"]
    rows = bare_client.get("/api/admin/devices", headers=h).json()
    kiosk = next(d for d in rows if d["kind"] == "kiosk")
    me = next(d for d in rows if d["is_me"])
    assert kiosk["owner"] == "교무실A" and kiosk["state"] == "active"
    assert all("token" not in d for d in rows)
    rows = bare_client.post(f"/api/admin/devices/{kiosk['id']}/revoke", headers=h).json()
    assert next(d for d in rows if d["id"] == kiosk["id"])["state"] == "revoked"
    assert bare_client.get("/api/me", headers=w["kiosk"]).status_code == 401
    r = bare_client.post(f"/api/admin/devices/{me['id']}/revoke", headers=h)
    assert r.json()["error"]["code"] == "cannot_revoke_self"
