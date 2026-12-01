"""업무로 찾기(사용자 지시 2026-12-01): 관리자가 분류·업무·담당 선생님을 저장, 키오스크 snapshot에 보인다."""


def test_save_and_kiosk_snapshot(world, bare_client):
    w, h = world, world["admin"]
    t1, t2 = w["t1"].id, w["t2"].id
    body = {"duties": [
        {"category": "학적", "name": "전학·자퇴", "teacher_ids": [t1]},
        {"category": "학적", "name": "출결 서류", "teacher_ids": [t2, t1]},
        {"category": "방과후", "name": "방과후 신청", "teacher_ids": []},
    ]}
    r = bare_client.put("/api/admin/duties", json=body, headers=h)
    assert r.status_code == 200
    assert [(d["category"], d["name"], d["teacher_ids"]) for d in r.json()["duties"]] == [
        ("학적", "전학·자퇴", [t1]), ("학적", "출결 서류", [t2, t1]), ("방과후", "방과후 신청", [])]
    bare_client.patch(f"/api/admin/offices/{w['office'].id}", json={"location": "2층"}, headers=h)
    snap = bare_client.get("/api/snapshot", headers=w["kiosk"]).json()
    assert [d["name"] for d in snap["duties"]] == ["전학·자퇴", "출결 서류", "방과후 신청"]
    assert next(o for o in snap["offices"] if o["id"] == w["office"].id)["location"] == "2층"
    # 선생님을 끄면 키오스크에서는 빠진다
    bare_client.patch(f"/api/admin/teachers/{t2}", json={"active": False}, headers=h)
    snap = bare_client.get("/api/snapshot", headers=w["kiosk"]).json()
    assert snap["duties"][1]["teacher_ids"] == [t1]


def test_validation_and_admin_only(world, bare_client):
    w, h = world, world["admin"]
    assert bare_client.put("/api/admin/duties", json={"duties": []}, headers=w["kiosk"]).status_code == 403
    dup = {"duties": [{"category": "a", "name": "b"}, {"category": "a", "name": " b "}]}
    assert bare_client.put("/api/admin/duties", json=dup, headers=h).status_code == 400
    bad = {"duties": [{"category": "a", "name": "b", "teacher_ids": [99999]}]}
    assert bare_client.put("/api/admin/duties", json=bad, headers=h).status_code == 400
    # 빈 목록으로 저장하면 모두 지워진다
    bare_client.put("/api/admin/duties", json={"duties": [{"category": "a", "name": "b"}]}, headers=h)
    assert bare_client.put("/api/admin/duties", json={"duties": []}, headers=h).json() == {"duties": []}


def test_saving_back_the_loaded_list_works_and_validation_names_the_field(world, bare_client):
    """불러온 업무(id 포함)를 그대로 고쳐 저장해도 된다. 형식 오류는 어느 항목인지 알려 준다(2026-12-01 사용자 보고)."""
    h = world["admin"]
    t = world["t1"].id
    r = bare_client.put("/api/admin/duties", json={"duties": [{"category": "국제", "name": "ILN", "teacher_ids": [t]}]}, headers=h)
    assert r.status_code == 200
    loaded = bare_client.get("/api/admin/duties", headers=h).json()["duties"]
    assert "id" in loaded[0]
    loaded[0]["name"] = "ILN 운영"
    r = bare_client.put("/api/admin/duties", json={"duties": loaded}, headers=h)
    assert r.status_code == 200 and r.json()["duties"][0]["name"] == "ILN 운영"
    bad = bare_client.put("/api/admin/duties", json={"duties": [{"category": "국제", "name": "x", "teacher_ids": ["a"], "zzz": 1}]}, headers=h)
    e = bad.json()["error"]
    assert bad.status_code == 400 and e["code"] == "invalid_request"
    assert "duties.0.teacher_ids.0" in e["message"] and "duties.0.zzz" in e["message"]
