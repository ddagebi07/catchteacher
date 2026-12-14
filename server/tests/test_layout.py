from app.services.tenancy import first_school_id

def seats(w, **over):
    s = [{"teacher_id": w["t1"].id, "x": 10, "y": 10, "w": 150, "h": 100},
         {"teacher_id": w["t2"].id, "x": 200, "y": 10, "w": 150, "h": 100},
         {"label": "출입문", "x": 0, "y": 900, "w": 100, "h": 100}]
    return {"seats": s}


def test_admin_saves_layout_and_everyone_reads(world, bare_client):
    w = world
    oid = w["office"].id
    r = bare_client.put(f"/api/admin/offices/{oid}/layout", json=seats(w), headers=w["admin"])
    assert r.status_code == 200, r.text
    got = bare_client.get(f"/api/offices/{oid}/layout", headers=w["kiosk"]).json()
    assert [s["teacher_id"] for s in got["seats"]] == [w["t1"].id, w["t2"].id, None]
    snap = bare_client.get("/api/snapshot", headers=w["kiosk"]).json()
    assert len(snap["layouts"][str(oid)]) == 3


def test_only_admin_can_save(world, bare_client):
    w = world
    for h in (w["kiosk"], w["teacher1"], w["board"]):
        assert bare_client.put(f"/api/admin/offices/{w['office'].id}/layout", json=seats(w), headers=h).status_code == 403


def test_layout_validation(world, bare_client):
    w = world
    oid = w["office"].id
    url = f"/api/admin/offices/{oid}/layout"
    dup = {"seats": [{"teacher_id": w["t1"].id, "x": 0, "y": 0, "w": 50, "h": 50}] * 2}
    assert bare_client.put(url, json=dup, headers=w["admin"]).json()["error"]["code"] == "duplicate_teacher"
    from sqlalchemy import select

    from app.models import Teacher
    other = w["db"].scalar(select(Teacher).where(Teacher.name == "예시교사3"))
    bad = {"seats": [{"teacher_id": other.id, "x": 0, "y": 0, "w": 50, "h": 50}]}
    assert bare_client.put(url, json=bad, headers=w["admin"]).json()["error"]["code"] == "wrong_teacher"
    out = {"seats": [{"label": "창", "x": 950, "y": 0, "w": 100, "h": 50}]}
    assert bare_client.put(url, json=out, headers=w["admin"]).json()["error"]["code"] == "out_of_bounds"
    nolabel = {"seats": [{"x": 0, "y": 0, "w": 50, "h": 50}]}
    assert bare_client.put(url, json=nolabel, headers=w["admin"]).json()["error"]["code"] == "label_required"


def test_admin_pairing_via_cli_code(seeded, client):
    from datetime import timedelta

    from app.services.devices import issue_pair_code
    code, _ = issue_pair_code(seeded, "admin", school_id=first_school_id(seeded), ttl=timedelta(hours=1))
    seeded.commit()
    r = client.post("/api/devices/pair", json={"code": code, "client": "web"})
    assert r.json()["device_kind"] == "admin"
    assert client.get("/api/admin/teachers").status_code == 200
