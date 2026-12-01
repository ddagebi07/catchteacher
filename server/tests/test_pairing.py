from datetime import timedelta

from sqlalchemy import select

from app import clock
from app.models import Device, Office, Teacher
from app.security import hash_secret
from app.services.devices import issue_pair_code


def teacher_code(db, ttl_h=24, kind="teacher"):
    t = db.scalar(select(Teacher).where(Teacher.name == "예시교사1"))
    code, _ = issue_pair_code(db, kind, teacher_id=t.id, ttl=timedelta(hours=ttl_h))
    db.commit()
    return code


def office_code(db, kind):
    o = db.scalar(select(Office).where(Office.name == "교무실A"))
    code, _ = issue_pair_code(db, kind, office_id=o.id, ttl=timedelta(hours=24))
    db.commit()
    return code


def test_agent_pairs_with_token_and_token_is_hashed(seeded, bare_client):
    code = teacher_code(seeded)
    r = bare_client.post("/api/devices/pair", json={"code": code.lower(), "label": "노트북", "client": "agent"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["device_kind"] == "teacher_agent" and body["token"]
    tokens = seeded.scalars(select(Device.token_hash)).all()
    assert body["token"] not in tokens and hash_secret(body["token"]) in tokens
    me = bare_client.get("/api/me", headers={"Authorization": f"Bearer {body['token']}"})
    assert me.json()["teacher"]["name"] == "예시교사1"
    assert me.json()["office"]["name"] == "교무실A"


def test_code_formatted_with_hyphen_is_accepted(seeded, bare_client):
    code = teacher_code(seeded)
    r = bare_client.post("/api/devices/pair", json={"code": f"{code[:4]}-{code[4:]}", "client": "app"})
    assert r.status_code == 200 and r.json()["device_kind"] == "teacher_app"


def test_reused_code_rejected(seeded, bare_client):
    code = teacher_code(seeded)
    assert bare_client.post("/api/devices/pair", json={"code": code, "client": "agent"}).status_code == 200
    r = bare_client.post("/api/devices/pair", json={"code": code, "client": "agent"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_code"


def test_expired_code_rejected(seeded, bare_client):
    code = teacher_code(seeded)
    clock.advance(hours=24, seconds=1)
    r = bare_client.post("/api/devices/pair", json={"code": code, "client": "agent"})
    assert r.status_code == 400


def test_wrong_client_for_kind(seeded, bare_client):
    code = office_code(seeded, "kiosk")
    r = bare_client.post("/api/devices/pair", json={"code": code, "client": "agent"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "wrong_client"


def test_web_pair_sets_cookie_and_needs_site_origin(seeded, client, bare_client):
    code = office_code(seeded, "kiosk")
    assert bare_client.post("/api/devices/pair", json={"code": code, "client": "web"}).status_code == 403
    r = client.post("/api/devices/pair", json={"code": code, "client": "web"})
    assert r.status_code == 200 and r.json() == {"device_kind": "kiosk", "token": None}
    set_cookie = r.headers["set-cookie"]
    assert "__Host-device=" in set_cookie and "Secure" in set_cookie and "HttpOnly" in set_cookie
    assert "Max-Age=15552000" in set_cookie
    assert client.get("/api/me").json()["device_kind"] == "kiosk"


def test_foreign_origin_rejected_for_token_pairing(seeded, bare_client):
    code = teacher_code(seeded)
    r = bare_client.post(
        "/api/devices/pair", json={"code": code, "client": "app"}, headers={"Origin": "https://evil.example"}
    )
    assert r.status_code == 403
    ok = bare_client.post(
        "/api/devices/pair", json={"code": code, "client": "app"}, headers={"Origin": "https://localhost"}
    )
    assert ok.status_code == 200


def test_failed_attempts_rate_limited_per_ip(seeded, bare_client):
    for _ in range(10):
        assert bare_client.post("/api/devices/pair", json={"code": "WRONG234", "client": "agent"}).status_code == 400
    code = teacher_code(seeded)
    r = bare_client.post("/api/devices/pair", json={"code": code, "client": "agent"})
    assert r.status_code == 429 and r.json()["error"]["retry_after"] > 0
    clock.advance(minutes=10, seconds=1)
    assert bare_client.post("/api/devices/pair", json={"code": code, "client": "agent"}).status_code == 200


def test_second_agent_revokes_first(seeded, bare_client):
    t1 = bare_client.post("/api/devices/pair", json={"code": teacher_code(seeded), "client": "agent"}).json()["token"]
    t2 = bare_client.post("/api/devices/pair", json={"code": teacher_code(seeded), "client": "agent"}).json()["token"]
    assert bare_client.get("/api/me", headers={"Authorization": f"Bearer {t1}"}).status_code == 401
    assert bare_client.get("/api/me", headers={"Authorization": f"Bearer {t2}"}).status_code == 200


def test_revoked_device_is_401(seeded, bare_client):
    tok = bare_client.post("/api/devices/pair", json={"code": teacher_code(seeded), "client": "app"}).json()["token"]
    dev = seeded.scalar(select(Device).where(Device.token_hash == hash_secret(tok)))
    dev.revoked_at = clock.now()
    seeded.commit()
    assert bare_client.get("/api/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401


def test_new_agent_revokes_old_and_closes_its_stream(seeded, bare_client):
    """교사당 PC 1대(B10): 새로 등록하면 이전 PC는 폐기되고 열려 있던 SSE도 바로 끊긴다(PLAN 13)."""
    import asyncio

    from app.services.events import CLOSE, Subscriber, broker

    first = bare_client.post("/api/devices/pair", json={"code": teacher_code(seeded), "client": "agent"}).json()["token"]
    old = seeded.scalar(select(Device).where(Device.token_hash == hash_secret(first)))
    loop = asyncio.new_event_loop()
    sub = Subscriber(device_id=old.id, kind="teacher_agent", teacher_id=old.teacher_id, office_id=None, loop=loop)
    broker.subscribe(sub)
    try:
        r = bare_client.post("/api/devices/pair", json={"code": teacher_code(seeded), "client": "agent"})
        assert r.status_code == 200
        loop.run_until_complete(asyncio.sleep(0.01))
        items = []
        while not sub.queue.empty():
            items.append(sub.queue.get_nowait())
        assert CLOSE in items
    finally:
        broker.unsubscribe(sub)
        loop.close()
    me = bare_client.get("/api/me", headers={"Authorization": f"Bearer {first}"})
    assert me.status_code == 401
