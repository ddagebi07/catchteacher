"""사용자 요청(2026-11-30): 책상 크기 고정·회전, 교사 상태 메시지, 교무실 공용 화면 음성 안내 시점."""

from datetime import timedelta

import pytest

from app import clock
from app.db import session_scope
from app.main import create_app
from app.services.calls import announce_due
from app.services.presence import expire_notes
from tests.test_calls import _drain, _listen, call, present


@pytest.fixture
def app(settings, engine):
    # 시각을 직접 움직이며 시험하므로 스케줄러는 끈다.
    return create_app(settings, run_scheduler=False)


# ── 책상 ──────────────────────────────────────────
def test_desk_size_fixed_and_rotation(world, bare_client):
    w = world
    oid = w["office"].id
    body = {"seats": [
        {"teacher_id": w["t1"].id, "x": 10, "y": 10, "w": 999, "h": 999},  # 크기는 무시
        {"teacher_id": w["t2"].id, "x": 300, "y": 10, "rot": 90},
        {"label": "출입문", "x": 0, "y": 900, "w": 100, "h": 100, "rot": 90},  # 이름표는 회전 없음
    ]}
    r = bare_client.put(f"/api/admin/offices/{oid}/layout", json=body, headers=w["admin"])
    assert r.status_code == 200, r.text
    out = r.json()
    d = out["desk"]
    s1, s2, door = out["seats"]
    assert (s1["w"], s1["h"], s1["rot"]) == (d["w0"], d["h0"], 0)
    assert (s2["w"], s2["h"], s2["rot"]) == (d["w90"], d["h90"], 90)
    assert (door["w"], door["h"], door["rot"]) == (100, 100, 0)
    # 화면에서 같은 크기: 16:10 배치도에서 가로 단위 w0 == 세로 단위 h90 / 1.6
    assert d["w0"] == round(d["h90"] / 1.6) and d["w90"] == round(d["h0"] / 1.6)
    snap = bare_client.get("/api/snapshot", headers=w["kiosk"]).json()
    assert [s["rot"] for s in snap["layouts"][str(oid)]] == [0, 90, 0]


def test_desk_bounds_use_fixed_size(world, bare_client):
    w = world
    url = f"/api/admin/offices/{w['office'].id}/layout"
    r = bare_client.put(url, json={"seats": [{"teacher_id": w["t1"].id, "x": 950, "y": 0}]}, headers=w["admin"])
    assert r.json()["error"]["code"] == "out_of_bounds"
    r = bare_client.put(url, json={"seats": [{"label": "창", "x": 0, "y": 0}]}, headers=w["admin"])
    assert r.status_code == 400
    r = bare_client.put(url, json={"seats": [{"teacher_id": w["t1"].id, "x": 0, "y": 0, "rot": 45}]},
                        headers=w["admin"])
    assert r.status_code == 400


# ── 상태 메시지 ─────────────────────────────────────
def _note_of(c, w, tid):
    lst = c.get(f"/api/offices/{w['office'].id}/teachers", headers=w["kiosk"]).json()
    t = next(t for t in lst if t["id"] == tid)
    snap = c.get("/api/snapshot", headers=w["kiosk"]).json()
    st = next(t for t in snap["teachers"] if t["id"] == tid)
    assert st["note"] == t["note"]
    return t["note"]


def test_note_set_shown_and_cleared(world, bare_client):
    w = world
    r = bare_client.put("/api/teacher/note", json={"text": "  회의 중  "}, headers=w["teacher1"])
    assert r.status_code == 200 and r.json()["note"] == "회의 중"
    assert _note_of(bare_client, w, w["t1"].id) == "회의 중"
    # 다른 상태를 바꿔도 메시지는 남는다
    present(bare_client, w["teacher1"])
    assert _note_of(bare_client, w, w["t1"].id) == "회의 중"
    bare_client.put("/api/teacher/note", json={"text": ""}, headers=w["teacher1"])
    assert _note_of(bare_client, w, w["t1"].id) == ""


def test_note_expires_and_broadcasts(world, bare_client):
    w = world
    until = (clock.now() + timedelta(minutes=30)).isoformat()
    r = bare_client.put("/api/teacher/note", json={"text": "13시 복귀", "until": until}, headers=w["teacher1"])
    assert r.json()["note_until"] is not None
    loop, sub = _listen("kiosk", device_id=w["kiosk_dev"].id, teacher_id=None, office_id=w["office"].id)
    clock.advance(minutes=29)
    with session_scope() as db:
        assert expire_notes(db) == 0
    clock.advance(minutes=1)
    with session_scope() as db:
        assert expire_notes(db) == 1
    assert _drain(loop, sub) == ["presence.changed"]
    assert _note_of(bare_client, w, w["t1"].id) == ""


def test_note_validation(world, bare_client):
    w = world
    h = w["teacher1"]
    assert bare_client.put("/api/teacher/note", json={"text": "가" * 31}, headers=h).status_code == 400
    past = (clock.now() - timedelta(minutes=1)).isoformat()
    assert bare_client.put("/api/teacher/note", json={"text": "x", "until": past}, headers=h).json()["error"][
        "code"] == "invalid_until"
    far = (clock.now() + timedelta(hours=25)).isoformat()
    assert bare_client.put("/api/teacher/note", json={"text": "x", "until": far}, headers=h).status_code == 400
    # 학생·복도 기기는 쓸 수 없다
    assert bare_client.put("/api/teacher/note", json={"text": "x"}, headers=w["kiosk"]).status_code == 403


# ── 음성 안내 ──────────────────────────────────────
def _board(w):
    return _listen("board", device_id=w["board_dev"].id, teacher_id=None, office_id=w["office"].id)


def _tick(settings):
    with session_scope() as db:
        return announce_due(db, settings)


def test_tts_unanswered_repeats_until_answer(world, bare_client, settings):
    settings.BOARD_TTS_MODE, settings.BOARD_TTS_DELAY_S, settings.BOARD_TTS_REPEAT = "unanswered", 60, 3
    w = world
    present(bare_client, w["teacher1"])
    loop, sub = _board(w)
    cid = call(bare_client, w).json()["id"]
    assert _tick(settings) == 0
    clock.advance(seconds=59)
    assert _tick(settings) == 0
    clock.advance(seconds=1)
    assert _tick(settings) == 1
    clock.advance(seconds=60)
    assert _tick(settings) == 1
    bare_client.post(f"/api/calls/{cid}/respond", json={"action": "now"}, headers=w["teacher1"])
    clock.advance(seconds=60)
    assert _tick(settings) == 0  # 응답하면 멈춘다
    assert _drain(loop, sub) == ["call.alert", "call.announce", "call.announce", "call.closed"]


def test_tts_unanswered_stops_at_repeat_limit(world, bare_client, settings):
    settings.BOARD_TTS_MODE, settings.BOARD_TTS_DELAY_S, settings.BOARD_TTS_REPEAT = "unanswered", 30, 2
    w = world
    present(bare_client, w["teacher1"])
    call(bare_client, w)
    counts = []
    for _ in range(4):
        clock.advance(seconds=30)
        counts.append(_tick(settings))
    assert counts == [1, 1, 0, 0]


def test_tts_immediate_once(world, bare_client, settings):
    settings.BOARD_TTS_MODE = "immediate"
    w = world
    present(bare_client, w["teacher1"])
    call(bare_client, w)
    assert _tick(settings) == 1
    clock.advance(seconds=120)
    assert _tick(settings) == 0


def test_tts_unreachable_only_when_teacher_offline(world, bare_client, settings):
    settings.BOARD_TTS_MODE = "unreachable"
    w = world
    present(bare_client, w["teacher1"])
    present(bare_client, w["teacher2"])
    tloop, tsub = _listen("teacher_web", device_id=999, teacher_id=w["t1"].id, office_id=None)
    call(bare_client, w, sid="10111", teacher=w["t1"])  # 교사1 화면 연결됨 → 읽지 않음
    call(bare_client, w, sid="20222", teacher=w["t2"])  # 교사2 연결 없음 → 바로 읽음
    assert _tick(settings) == 1
    _drain(tloop, tsub)


def test_tts_off(world, bare_client, settings):
    settings.BOARD_TTS_MODE = "off"
    w = world
    present(bare_client, w["teacher1"])
    call(bare_client, w)
    clock.advance(seconds=100)
    assert _tick(settings) == 0


def test_tts_unanswered_once_after_one_minute(world, bare_client, settings):
    # 선택 설정(unanswered): 화면 단계에 온 뒤 1분간 응답이 없으면 한 번 읽는다. 기본은 immediate(화면에 뜨는 순간).
    settings.BOARD_TTS_MODE, settings.BOARD_TTS_DELAY_S, settings.BOARD_TTS_REPEAT = "unanswered", 60, 1
    w = world
    present(bare_client, w["teacher1"])
    call(bare_client, w)
    clock.advance(seconds=59)
    assert _tick(settings) == 0
    clock.advance(seconds=1)
    assert _tick(settings) == 1
    clock.advance(seconds=60)
    assert _tick(settings) == 0
