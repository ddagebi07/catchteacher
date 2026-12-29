from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.services import joincode, tenancy
from app.services.tenancy import first_school_id
from app import clock
from app.models import Device, Office, School, SchoolJoinCode, Teacher
from app.security import hash_secret
from app.services.devices import issue_pair_code


def teacher_code(db, ttl_h=24, kind="teacher"):
    t = db.scalar(select(Teacher).where(Teacher.name == "예시교사1"))
    code, _ = issue_pair_code(db, kind, teacher_id=t.id, school_id=first_school_id(db), ttl=timedelta(hours=ttl_h))
    db.commit()
    return code


def office_code(db, kind):
    o = db.scalar(select(Office).where(Office.name == "교무실A"))
    code, _ = issue_pair_code(db, kind, office_id=o.id, school_id=first_school_id(db), ttl=timedelta(hours=24))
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


# ── 학교 등록 코드와 이름으로 등록(사용자 승인 2026-12-29) ─────────────
@pytest.fixture
def join_code(seeded):
    code, _ = joincode.open_code(seeded, tenancy.first_school_id(seeded), 24)
    seeded.commit()
    return code


@pytest.fixture
def _by_name(join_code):
    def call(http, name, school_code=join_code, **kw):
        return http.post("/api/devices/pair-by-name", json={"name": name, "label": "PC", "school_code": school_code, **kw})

    return call


def test_name_alone_does_not_pair(seeded, client, bare_client, _by_name):
    """1단계 통과 조건: 코드 없이는 선생님으로 등록되지 않는다(PC 앱·웹·교사 앱 모두)."""
    for c in ("agent", "web", "app"):
        r = client.post("/api/devices/pair-by-name", json={"name": "예시교사1", "client": c})
        assert r.status_code == 403 and r.json()["error"]["code"] == "school_code_required"
        r = _by_name(client, "예시교사1", school_code="ABCD-EFGH", client=c)
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_school_code"
    assert seeded.scalar(select(func.count()).select_from(Device)) == 0


def test_join_code_expires_and_can_be_closed_or_replaced(world, bare_client):
    w = world
    pair = lambda code: bare_client.post("/api/devices/pair-by-name", json={"name": "예시교사1", "school_code": code})  # noqa: E731
    first = bare_client.post("/api/admin/join-code", headers=w["admin"], json={"hours": 2})
    assert first.status_code == 201 and first.headers["cache-control"] == "no-store"
    code1 = first.json()["code"]
    assert pair(code1).status_code == 200
    assert pair(code1.lower().replace("-", " ")).status_code == 200  # 여러 번, 띄어쓰기·소문자도
    # 다시 열면 이전 코드는 끝난다. 상태에는 코드가 없다
    code2 = bare_client.post("/api/admin/join-code", headers=w["admin"], json={"hours": 2}).json()["code"]
    assert pair(code1).status_code == 400 and pair(code2).status_code == 200
    assert set(bare_client.get("/api/admin/join-code", headers=w["admin"]).json()) == {"expires_at"}
    clock.advance(hours=2)
    assert pair(code2).status_code == 400
    assert bare_client.get("/api/admin/join-code", headers=w["admin"]).json() == {"expires_at": None}
    code3 = bare_client.post("/api/admin/join-code", headers=w["admin"], json={}).json()["code"]
    assert bare_client.delete("/api/admin/join-code", headers=w["admin"]).json() == {"expires_at": None}
    assert pair(code3).status_code == 400
    # 선생님·복도 기기는 코드를 열 수 없다
    for who in ("teacher1", "kiosk"):
        assert bare_client.post("/api/admin/join-code", headers=w[who], json={}).status_code == 403


def test_join_code_is_stored_hashed_only(seeded, join_code):
    row = seeded.scalar(select(SchoolJoinCode))
    assert join_code not in (row.code_hash, str(row.school_id)) and len(row.code_hash) == 64


def test_join_code_only_finds_teachers_of_its_school(seeded, bare_client, _by_name):
    other = School(name="다른 학교", active=True)
    seeded.add(other)
    seeded.flush()
    office = Office(school_id=other.id, name="교무실A")
    seeded.add(office)
    seeded.flush()
    seeded.add_all([Teacher(school_id=other.id, office_id=office.id, name="예시교사1"),
                    Teacher(school_id=other.id, office_id=office.id, name="다른학교교사")])
    seeded.commit()
    assert _by_name(bare_client, "예시교사1").status_code == 200  # 다른 학교의 같은 이름과 겹치지 않는다
    assert _by_name(bare_client, "다른학교교사").status_code == 404
    code, _ = joincode.open_code(seeded, other.id, 1)
    seeded.commit()
    assert _by_name(bare_client, "다른학교교사", school_code=code).status_code == 200
    other.active = False
    seeded.commit()
    assert _by_name(bare_client, "다른학교교사", school_code=code).status_code == 400


def test_name_pairing_registers_teacher_agent(seeded, bare_client, _by_name):
    r = _by_name(bare_client, " 예시 교사1 ")  # 공백이 달라도 같은 이름으로 본다
    assert r.status_code == 200, r.text
    assert r.json()["device_kind"] == "teacher_agent" and r.json()["token"]
    me = bare_client.get("/api/me", headers={"Authorization": f"Bearer {r.json()['token']}"})
    assert me.json()["teacher"]["name"] == "예시교사1"


def test_name_pairing_replaces_previous_agent(seeded, bare_client, _by_name):
    first = _by_name(bare_client, "예시교사1").json()["token"]
    _by_name(bare_client, "예시교사1")
    assert bare_client.get("/api/me", headers={"Authorization": f"Bearer {first}"}).status_code == 401


def test_name_pairing_unknown_name(seeded, bare_client, _by_name):
    r = _by_name(bare_client, "없는선생")
    assert r.status_code == 404 and r.json()["error"]["code"] == "unknown_teacher"


def test_name_pairing_inactive_teacher_not_matched(seeded, bare_client, _by_name):
    t = seeded.scalar(select(Teacher).where(Teacher.name == "예시교사1"))
    t.active = False
    seeded.commit()
    assert _by_name(bare_client, "예시교사1").status_code == 404


def test_name_pairing_duplicate_names_need_choice(seeded, bare_client, _by_name):
    t = seeded.scalar(select(Teacher).where(Teacher.name == "예시교사1"))
    other = seeded.scalars(select(Office).where(Office.name != "교무실A")).first()
    twin = Teacher(school_id=other.school_id, office_id=other.id, name="예시교사1")
    seeded.add(twin)
    seeded.commit()
    r = _by_name(bare_client, "예시교사1")
    err = r.json()["error"]
    assert r.status_code == 409 and err["code"] == "ambiguous_name"
    assert {c["teacher_id"] for c in err["choices"]} == {t.id, twin.id}
    assert {c["office"] for c in err["choices"]} == {"교무실A", other.name}
    ok = _by_name(bare_client, "예시교사1", teacher_id=twin.id)
    assert ok.status_code == 200
    me = bare_client.get("/api/me", headers={"Authorization": f"Bearer {ok.json()['token']}"})
    assert me.json()["office"]["name"] == other.name
    # 이름과 맞지 않는 teacher_id는 받지 않는다
    t2 = seeded.scalar(select(Teacher).where(Teacher.name == "예시교사2"))
    assert _by_name(bare_client, "예시교사1", teacher_id=t2.id).status_code == 404


def test_wrong_school_codes_are_rate_limited(seeded, bare_client, _by_name):
    for _ in range(10):
        assert _by_name(bare_client, "예시교사1", school_code="ABCDEFGH").status_code == 400
    assert _by_name(bare_client, "예시교사1").status_code == 429


def test_name_typos_do_not_lock_out_the_school(seeded, bare_client, _by_name, settings):
    """온 학교가 한 IP를 쓴다. 이름을 틀린 선생님 때문에 다른 선생님이 막히지 않아야 한다."""
    for _ in range(15):
        assert _by_name(bare_client, "없는선생").status_code == 404
    assert _by_name(bare_client, "예시교사1").status_code == 200
    settings.RL_PAIR_NAME_PER_IP = 15
    assert _by_name(bare_client, "예시교사1").status_code == 429


def test_name_pairing_web_sets_cookie_and_keeps_other_devices(seeded, client, bare_client, _by_name, join_code):
    # 휴대폰 웹: 쿠키로 teacher_web이 되고, PC 앱 등록은 폐기되지 않는다(여러 대 가능)
    agent = _by_name(bare_client, "예시교사1").json()["token"]
    r = client.post("/api/devices/pair-by-name", json={"name": "예시교사1", "label": "휴대폰", "client": "web", "school_code": join_code})
    assert r.status_code == 200, r.text
    assert r.json()["device_kind"] == "teacher_web" and r.json().get("token") is None
    assert client.get("/api/me").json()["teacher"]["name"] == "예시교사1"
    assert bare_client.get("/api/me", headers={"Authorization": f"Bearer {agent}"}).status_code == 200


def test_name_pairing_web_needs_site_origin(seeded, bare_client):
    r = bare_client.post("/api/devices/pair-by-name", json={"name": "예시교사1", "client": "web"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_name_pairing_web_duplicate_names_need_choice(seeded, client, _by_name, join_code):
    t = seeded.scalar(select(Teacher).where(Teacher.name == "예시교사1"))
    other = seeded.scalars(select(Office).where(Office.name != "교무실A")).first()
    twin = Teacher(school_id=other.school_id, office_id=other.id, name="예시교사1")
    seeded.add(twin)
    seeded.commit()
    r = client.post("/api/devices/pair-by-name", json={"name": "예시교사1", "client": "web", "school_code": join_code})
    assert r.status_code == 409 and r.json()["error"]["code"] == "ambiguous_name"
    ok = client.post("/api/devices/pair-by-name", json={"name": "예시교사1", "client": "web", "school_code": join_code, "teacher_id": twin.id})
    assert ok.status_code == 200 and client.get("/api/me").json()["office"]["name"] == other.name
    assert t.id != twin.id


def test_name_pairing_refuses_admin_teacher_on_web_and_app_but_not_agent(seeded, client, bare_client, _by_name, join_code):
    t = seeded.scalar(select(Teacher).where(Teacher.name == "예시교사1"))
    t.is_admin = True
    seeded.commit()
    for c in ("web", "app"):
        r = client.post("/api/devices/pair-by-name", json={"name": "예시교사1", "client": c, "school_code": join_code})
        assert r.status_code == 403 and r.json()["error"]["code"] == "code_required"
    assert _by_name(bare_client, "예시교사1").status_code == 200  # PC 앱은 관리 화면을 못 연다
