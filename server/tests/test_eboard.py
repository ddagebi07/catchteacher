"""학급 전자칠판(docs/EBOARD_PLAN.md): 학번 해석, 하루 진행, 학생 호출, 공지, 학교 정보, NEIS."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app import clock
from app.config import get_settings
from app.errors import ApiError
from app.models import Classroom, StudentCall, StudentCallDelivery, TimetableEntry
from app.services import announcements, classday, classrooms, neis, studentid
from app.services import student_calls as sc_service
from app.services.events import Subscriber, broker
from tests.conftest import make_device

SEOUL_0930 = datetime(2027, 3, 2, 0, 30, tzinfo=UTC)  # 화요일 09:30(1교시 중)


@pytest.fixture(autouse=True)
def _reset_caches():
    announcements.reset_cache()
    classrooms.reset_cache()
    yield


@pytest.fixture
def eb(world):
    """1학년 1·2반, 2학년 1반 학급과 1-2 칠판, 호출 장소 하나."""
    w = world
    db = w["db"]
    from app.services import tenancy

    sid = tenancy.first_school_id(db)
    rooms = {}
    for g, c in ((1, 1), (1, 2), (2, 1)):
        r = Classroom(school_id=sid, grade=g, class_no=c, label=f"{g}-{c}", active=True)
        db.add(r)
        rooms[f"{g}-{c}"] = r
    db.commit()
    board, board_dev = make_device(db, "classroom")
    board_dev.classroom_id = rooms["1-2"].id
    other, other_dev = make_device(db, "classroom")
    other_dev.classroom_id = rooms["1-1"].id
    db.commit()
    return dict(w, sid=sid, rooms=rooms, cboard=board, cboard_dev=board_dev, other=other, other_dev=other_dev)


def _listen(kind, **kw):
    loop = asyncio.new_event_loop()
    sub = Subscriber(device_id=kw.pop("device_id", 0), kind=kind, teacher_id=kw.pop("teacher_id", None),
                     office_id=None, loop=loop, school_id=kw.pop("school_id", 1), **kw)
    broker.subscribe(sub)
    return loop, sub


def _drain(loop, sub):
    loop.run_until_complete(asyncio.sleep(0.01))
    out = []
    while not sub.queue.empty():
        out.append(sub.queue.get_nowait())
    broker.unsubscribe(sub)
    loop.close()
    return out


# ── 학번 ───────────────────────────────────────────
def test_student_id_parsed_by_named_groups(settings):
    no = studentid.parse(settings, "10203")
    assert (no.grade, no.class_no, no.number) == (1, 2, 3)
    with pytest.raises(ApiError) as e:
        studentid.parse(settings, "41203")
    assert e.value.code == "bad_student_id"


def test_student_id_layout_is_configurable(settings, monkeypatch):
    # 다른 학교: 학년 1자리 + 반 1자리 + 번호 2자리(4자리 학번)
    monkeypatch.setenv("TC_STUDENT_ID_REGEX", r"^(?P<grade>[1-6])(?P<class>[1-9])(?P<number>\d{2})$")
    get_settings.cache_clear()
    s = get_settings()
    no = studentid.parse(s, "3412")
    assert (no.grade, no.class_no, no.number) == (3, 4, 12)
    monkeypatch.setenv("TC_STUDENT_ID_REGEX", r"^\d{5}$")
    get_settings.cache_clear()
    with pytest.raises(ApiError) as e:
        studentid.parse(get_settings(), "10203")
    assert e.value.code == "student_id_format"
    get_settings.cache_clear()


# ── 하루 진행(순수 함수) ───────────────────────────
def _t(h, m):
    return datetime(2027, 3, 2, h, m, tzinfo=clock.TZ).astimezone(UTC)


SLOTS = [
    classday.Slot(1, "class", "1교시", _t(9, 0), _t(9, 50)),
    classday.Slot(2, "class", "2교시", _t(10, 0), _t(10, 50)),  # 09:50~10:00은 적지 않은 빈틈 → 쉬는 시간
    classday.Slot(3, "lunch", "점심", _t(10, 50), _t(11, 40)),
    classday.Slot(4, "class", "3교시", _t(11, 40), _t(12, 30)),
]


@pytest.mark.parametrize(
    ("hm", "phase", "cur", "nxt"),
    [
        ((8, 30), "before", None, 1),
        ((9, 0), "class", 1, 2),  # 시작 포함
        ((9, 50), "break", None, 2),  # 끝 제외, 빈틈은 쉬는 시간
        ((10, 55), "lunch", 3, 4),
        ((12, 30), "after", None, None),
    ],
)
def test_day_state_phases(hm, phase, cur, nxt):
    st = classday.day_state(_t(*hm), SLOTS)
    assert st.phase == phase
    assert (st.current.period_no if st.current else None) == cur
    assert (st.next_class.period_no if st.next_class else None) == nxt
    assert st.total_classes == 3
    assert st.last_end == _t(12, 30)


def test_day_state_remaining_ratio_and_spans():
    st = classday.day_state(_t(9, 25), SLOTS)
    assert st.span_start == _t(9, 0) and st.span_end == _t(9, 50)
    assert st.remaining_ratio == pytest.approx(0.5)
    st = classday.day_state(_t(9, 55), SLOTS)  # 쉬는 시간 09:50~10:00
    assert st.span_start == _t(9, 50) and st.span_end == _t(10, 0)
    assert st.remaining_ratio == pytest.approx(0.5)


def test_day_state_off_when_not_workday():
    assert classday.day_state(_t(9, 25), SLOTS, workday=False).phase == "off"
    assert classday.day_state(_t(9, 25), []).phase == "off"


def test_class_slots_from_existing_timetable_and_lesson_places(eb):
    from app.models import LessonPlace

    db = eb["db"]
    room = eb["rooms"]["1-2"]
    db.add(TimetableEntry(teacher_id=eb["t1"].id, weekday=2, period_no=2, place="1-2", subject="국어"))  # 1교시(순번 2)
    db.add(TimetableEntry(teacher_id=eb["t2"].id, weekday=2, period_no=4, place="1-2", subject="수학"))
    db.add(LessonPlace(classroom_id=room.id, weekday=2, period_no=4, place="과학실"))
    db.commit()
    st = classday.state_for(db, room, SEOUL_0930)
    assert st.phase == "class"
    assert st.current.subject == "국어" and st.current.teacher_name == "예시교사1T" and st.current.place == "1-2"
    assert st.next_class.subject == "수학" and st.next_class.place == "과학실"
    assert st.total_classes == 7


# ── 등록 ───────────────────────────────────────────
def test_admin_issues_classroom_code_and_board_pairs(eb, client):
    w = eb
    room = w["rooms"]["2-1"]
    r = client.post("/api/admin/pair-codes", json={"target": "classroom", "classroom_id": room.id}, headers=w["admin"])
    assert r.status_code == 201, r.text
    assert r.json()["for_name"] == "2학년 1반 전자칠판"
    code = r.json()["code"]
    r = client.post("/api/devices/pair", json={"code": code, "client": "web", "label": "2-1 칠판"})
    assert r.status_code == 200, r.text
    me = client.get("/api/me").json()
    assert me["device_kind"] == "classroom"
    assert me["classroom"] == {"id": room.id, "grade": 2, "class_no": 1, "label": "2-1"}


# ── 학생 호출 ──────────────────────────────────────
def test_student_lookup(eb, bare_client):
    r = bare_client.get("/api/staff/students/10203", headers=eb["teacher1"])
    assert r.json() == {"student_id": "10203", "grade": 1, "class_no": 2, "number": 3,
                        "classroom_id": eb["rooms"]["1-2"].id, "board_online": False}
    r = bare_client.get("/api/staff/students/10503", headers=eb["teacher1"])
    assert r.json()["error"]["code"] == "unknown_class"
    assert bare_client.get("/api/staff/students/10203", headers=eb["kiosk"]).status_code == 403


def test_call_goes_to_board_when_no_student_device(eb, bare_client):
    """학생 앱이 없으면 1단계를 건너뛰고 바로 칠판(2단계)으로. 다른 학급 칠판에는 가지 않는다."""
    w = eb
    loop, sub = _listen("classroom", device_id=w["cboard_dev"].id, classroom_id=w["rooms"]["1-2"].id)
    oloop, osub = _listen("classroom", device_id=w["other_dev"].id, classroom_id=w["rooms"]["1-1"].id)
    r = bare_client.post("/api/staff/student-calls", json={"student_id": "10203"}, headers=w["teacher1"])
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["status"] == "PENDING" and c["level"] == 2
    assert c["place_kind"] == "office" and c["place_label"] == "교무실A 예시교사1T"
    assert c["caller_name"] == "예시교사1" and c["class_label"] == "1-2" and c["number"] == 3
    events = [e for e, _ in _drain(loop, sub)]
    assert "student_call.alert" in events
    assert _drain(oloop, osub) == []
    dels = w["db"].scalars(select(StudentCallDelivery).order_by(StudentCallDelivery.level)).all()
    assert [(d.channel, d.result) for d in dels] == [("student", "skipped"), ("board", "sent")]


def test_board_snapshot_and_coming_reaches_teacher(eb, bare_client):
    w = eb
    cid = bare_client.post("/api/staff/student-calls", json={"student_id": "10203"}, headers=w["teacher1"]).json()["id"]
    today = bare_client.get("/api/classroom/today", headers=w["cboard"]).json()
    assert [x["id"] for x in today["student_calls"]] == [cid]
    assert today["classroom"]["label"] == "1-2" and today["day"]["phase"] == "class"
    # 다른 학급 칠판은 응답할 수 없다
    assert bare_client.post(f"/api/classroom/student-calls/{cid}/coming", headers=w["other"]).status_code == 404
    tloop, tsub = _listen("teacher_web", device_id=999, teacher_id=w["t1"].id)
    r = bare_client.post(f"/api/classroom/student-calls/{cid}/coming", headers=w["cboard"])
    assert r.json()["status"] == "COMING" and r.json()["responded_via"] == "board"
    got = _drain(tloop, tsub)
    assert ("student_call.changed", "COMING") in [(e, d["status"]) for e, d in got]
    # 두 번째 응답은 409
    assert bare_client.post(f"/api/classroom/student-calls/{cid}/coming", headers=w["cboard"]).status_code == 409
    # 교사가 '왔어요'
    assert bare_client.post(f"/api/staff/student-calls/{cid}/done", headers=w["teacher1"]).json()["status"] == "DONE"
    assert bare_client.get("/api/classroom/today", headers=w["cboard"]).json()["student_calls"] == []


def test_same_student_twice(eb, bare_client):
    w = eb
    first = bare_client.post("/api/staff/student-calls", json={"student_id": "10203"}, headers=w["teacher1"]).json()
    again = bare_client.post("/api/staff/student-calls", json={"student_id": "10203"}, headers=w["teacher1"])
    assert again.json()["id"] == first["id"]  # 같은 선생님이면 기존 호출
    other = bare_client.post("/api/staff/student-calls", json={"student_id": "10203"}, headers=w["teacher2"])
    assert other.status_code == 409 and other.json()["error"]["code"] == "student_call_in_progress"
    # 다른 선생님은 취소할 수 없다
    assert bare_client.post(f"/api/staff/student-calls/{first['id']}/cancel", headers=w["teacher2"]).status_code == 403
    assert bare_client.post(f"/api/staff/student-calls/{first['id']}/cancel",
                            headers=w["teacher1"]).json()["status"] == "CANCELLED"


def test_call_place_from_admin_list(eb, bare_client):
    w = eb
    places = bare_client.put("/api/admin/call-places", json={"places": [{"name": "상담실"}, {"name": "보건실"}]},
                             headers=w["admin"]).json()
    assert [p["name"] for p in places] == ["상담실", "보건실"]
    meta = bare_client.get("/api/staff/meta", headers=w["teacher1"]).json()
    assert [p["name"] for p in meta["places"]] == ["상담실", "보건실"]
    assert meta["office_place"] == "교무실A 예시교사1T"
    r = bare_client.post("/api/staff/student-calls", json={"student_id": "20107", "place_id": places[1]["id"]},
                         headers=w["teacher1"])
    assert r.json()["place_kind"] == "place" and r.json()["place_label"] == "보건실"
    # 장소를 끄면 고를 수 없다
    bare_client.put("/api/admin/call-places", json={"places": [places[0]]}, headers=w["admin"])
    r = bare_client.post("/api/staff/student-calls", json={"student_id": "10101", "place_id": places[1]["id"]},
                         headers=w["teacher1"])
    assert r.json()["error"]["code"] == "wrong_place"


def test_student_device_first_then_fallback_to_board(eb, bare_client, settings):
    """학생 기기가 접속해 있으면 1단계, 응답이 없으면 STUDENT_CALL_FALLBACK_S 뒤 칠판으로."""
    w = eb
    sloop, ssub = _listen("student_web", device_id=555, student_id="10203")
    c = bare_client.post("/api/staff/student-calls", json={"student_id": "10203"}, headers=w["teacher1"]).json()
    assert c["level"] == 1
    assert bare_client.get("/api/classroom/today", headers=w["cboard"]).json()["student_calls"] == []
    clock.set_now(SEOUL_0930 + timedelta(seconds=settings.STUDENT_CALL_FALLBACK_S + 1))
    db = w["db"]
    assert sc_service.escalate_due(db, settings) == 1
    db.commit()
    assert sc_service.escalate_due(db, settings) == 0  # 같은 단계를 두 번 보내지 않음
    _drain(sloop, ssub)
    assert [x["id"] for x in bare_client.get("/api/classroom/today", headers=w["cboard"]).json()["student_calls"]] == [c["id"]]


def test_student_call_expires(eb, bare_client, settings):
    w = eb
    a = bare_client.post("/api/staff/student-calls", json={"student_id": "10203"}, headers=w["teacher1"]).json()
    b = bare_client.post("/api/staff/student-calls", json={"student_id": "10204"}, headers=w["teacher1"]).json()
    bare_client.post(f"/api/classroom/student-calls/{b['id']}/coming", headers=w["cboard"])
    clock.set_now(SEOUL_0930 + timedelta(seconds=settings.STUDENT_CALL_TTL_S + 1))
    db = w["db"]
    assert sc_service.expire_due(db) == 2
    db.commit()
    assert db.get(StudentCall, a["id"]).status == "EXPIRED"
    assert db.get(StudentCall, b["id"]).status == "DONE"


# ── 공지 ───────────────────────────────────────────
def _post_notice(client, headers, **kw):
    body = {"title": "알림", "body": "내용", "scope": "school", **kw}
    return client.post("/api/staff/announcements", json=body, headers=headers)


def test_announcement_targets(eb, bare_client):
    w = eb
    assert _post_notice(bare_client, w["teacher1"], title="전체").status_code == 201
    assert _post_notice(bare_client, w["teacher1"], title="1학년", scope="grade", grade=1).status_code == 201
    assert _post_notice(bare_client, w["teacher1"], title="1-1", scope="class", grade=1, class_no=1).status_code == 201
    assert _post_notice(bare_client, w["teacher1"], title="2학년", scope="grade", grade=2).status_code == 201
    r = _post_notice(bare_client, w["teacher1"], title="없는 반", scope="class", grade=1, class_no=9)
    assert r.json()["error"]["code"] == "wrong_target"
    titles = {a["title"] for a in bare_client.get("/api/classroom/today", headers=w["cboard"]).json()["announcements"]}
    assert titles == {"전체", "1학년"}
    titles = {a["title"] for a in bare_client.get("/api/classroom/today", headers=w["other"]).json()["announcements"]}
    assert titles == {"전체", "1학년", "1-1"}


def test_announcement_live_and_expiry(eb, bare_client):
    w = eb
    db = w["db"]
    announcements.refresh_due(db)  # 기준 목록
    loop, sub = _listen("classroom", device_id=w["cboard_dev"].id, classroom_id=w["rooms"]["1-2"].id)
    end = (SEOUL_0930 + timedelta(minutes=10)).isoformat()
    r = _post_notice(bare_client, w["teacher1"], ends_at=end)
    assert r.status_code == 201, r.text
    got = _drain(loop, sub)
    assert [(e, len(d["announcements"])) for e, d in got] == [("announcement.changed", 1)]
    announcements.refresh_due(db)
    loop, sub = _listen("classroom", device_id=w["cboard_dev"].id, classroom_id=w["rooms"]["1-2"].id)
    clock.set_now(SEOUL_0930 + timedelta(minutes=11))
    from app.db import session_scope

    with session_scope() as s:  # 스케줄러처럼: 커밋 뒤에 이벤트를 보낸다
        assert announcements.refresh_due(s) == 1
    got = _drain(loop, sub)
    assert [(e, len(d["announcements"])) for e, d in got] == [("announcement.changed", 0)]


def test_announcement_edit_permissions(eb, bare_client):
    w = eb
    aid = _post_notice(bare_client, w["teacher1"]).json()["id"]
    body = {"title": "고침", "body": "", "scope": "school"}
    assert bare_client.put(f"/api/staff/announcements/{aid}", json=body, headers=w["teacher2"]).status_code == 403
    assert bare_client.put(f"/api/staff/announcements/{aid}", json=body, headers=w["teacher1"]).json()["title"] == "고침"
    assert bare_client.delete(f"/api/staff/announcements/{aid}", headers=w["admin"]).json() == {"ok": True}
    assert bare_client.get("/api/classroom/today", headers=w["cboard"]).json()["announcements"] == []


# ── 칠판 상태·학교 정보 ─────────────────────────────
def test_board_status_listed_for_staff(eb, bare_client):
    w = eb
    sloop, ssub = _listen("teacher_web", device_id=998, teacher_id=w["t2"].id)
    r = bare_client.post("/api/classroom/status", json={"mode": "ticker", "overlay_ok": True, "app_version": "0.1"},
                         headers=w["cboard"])
    assert r.json() == {"ok": True}
    assert [e for e, _ in _drain(sloop, ssub)] == ["classroom.status"]
    rows = bare_client.get("/api/staff/classrooms", headers=w["teacher2"]).json()
    row = next(x for x in rows if x["label"] == "1-2")
    assert row["boards"][0]["mode"] == "ticker" and row["boards"][0]["overlay_ok"] is True
    assert row["online"] is False  # SSE 접속은 없음


def test_site_settings_not_hardcoded(eb, bare_client):
    w = eb
    s = bare_client.get("/api/admin/site", headers=w["admin"]).json()
    assert s["school_name"] == "" and s["service_name"] == "" and s["neis_enabled"] is False
    s = bare_client.put("/api/admin/site", json={"school_name": "시험고등학교", "service_name": "서비스"},
                        headers=w["admin"]).json()
    assert s["school_name"] == "시험고등학교"
    assert bare_client.get("/api/classroom/today", headers=w["cboard"]).json()["site"]["school_name"] == "시험고등학교"
    assert bare_client.put("/api/admin/site", json={"school_name": "x"}, headers=w["teacher1"]).status_code == 403


def test_admin_classrooms_bulk(eb, bare_client):
    w = eb
    rows = [{"grade": 1, "class_no": n} for n in (1, 2, 3)]
    out = bare_client.put("/api/admin/classrooms", json={"classrooms": rows}, headers=w["admin"]).json()
    assert [(r["label"], r["active"]) for r in out] == [("1-1", True), ("1-2", True), ("1-3", True), ("2-1", False)]


# ── NEIS ───────────────────────────────────────────
def _fake(responses):
    calls = []

    def fetch(url):
        calls.append(url)
        for service, body in responses.items():
            if f"/{service}?" in url:
                return json.dumps(body).encode()
        raise AssertionError(url)

    return fetch, calls


MEAL = {"mealServiceDietInfo": [
    {"head": [{"list_total_count": 1}, {"RESULT": {"CODE": "INFO-000", "MESSAGE": "정상"}}]},
    {"row": [{"MLSV_YMD": "20270302", "MMEAL_SC_NM": "중식", "DDISH_NM": "쌀밥 <br/>미역국 (5.6.13)<br/>김치(9)",
              "CAL_INFO": "800 Kcal"}]},
]}
SCHED = {"SchoolSchedule": [
    {"head": [{"list_total_count": 2}, {"RESULT": {"CODE": "INFO-000"}}]},
    {"row": [{"AA_YMD": "20270302", "EVENT_NM": "입학식", "SBTR_DD_SC_NM": "해당없음"},
             {"AA_YMD": "20270306", "EVENT_NM": "토요휴업일", "SBTR_DD_SC_NM": "휴업일"}]},
]}


def test_neis_needs_key_and_codes(eb, settings):
    db = eb["db"]
    assert neis.enabled(db, settings, eb["sid"]) is False
    with pytest.raises(neis.NeisError):
        neis.call(settings, "mealServiceDietInfo", {})


def test_neis_refresh_parses_and_caches(eb, settings, monkeypatch, bare_client):
    from app.services import site

    w = eb
    db = w["db"]
    monkeypatch.setattr(settings, "NEIS_API_KEY", "k")
    site.update(db, w["sid"], {"neis_office_code": "X00", "neis_school_code": "1234567"})
    fetch, calls = _fake({"mealServiceDietInfo": MEAL, "SchoolSchedule": SCHED})
    neis.refresh(db, settings, w["sid"], SEOUL_0930.astimezone(clock.TZ).date(), fetch=fetch)
    db.commit()
    assert all("ATPT_OFCDC_SC_CODE=X00" in u and "SD_SCHUL_CODE=1234567" in u for u in calls)
    assert neis.cached(db, w["sid"], "meal", "2027-03-02") == [{"meal": "중식", "dishes": ["쌀밥", "미역국", "김치"], "kcal": "800 Kcal"}]
    today = bare_client.get("/api/classroom/today", headers=w["cboard"]).json()
    assert today["meal"][0]["dishes"] == ["쌀밥", "미역국", "김치"]
    assert today["schedule"] == [{"date": "2027-03-02", "name": "입학식", "kind": "해당없음"}]


def test_neis_no_data_and_error_hide_url(settings, monkeypatch):
    monkeypatch.setattr(settings, "NEIS_API_KEY", "secret-key")
    fetch, _ = _fake({"schoolInfo": {"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}}})
    assert neis.find_school(settings, "없는학교", fetch=fetch) == []

    def boom(url):
        raise OSError(url)

    with pytest.raises(neis.NeisError) as e:
        neis.call(settings, "schoolInfo", {}, fetch=boom)
    assert "secret-key" not in str(e.value)


def test_schools_are_isolated(eb, bare_client):
    """한 서버에 여러 학교(사용자 결정 2026-12-01): 다른 학교의 학급·공지·장소는 보이지 않는다."""
    from app.models import CallPlace, School

    w = eb
    db = w["db"]
    other = School(name="다른 학교", active=True)
    db.add(other)
    db.flush()
    room = Classroom(school_id=other.id, grade=3, class_no=1, label="3-1", active=True)
    db.add(room)
    db.add(CallPlace(school_id=other.id, name="다른 학교 상담실", sort=0, active=True))
    db.commit()
    board, dev = make_device(db, "classroom")
    dev.classroom_id = room.id
    db.commit()
    # 첫 학교 선생님은 다른 학교 학급(3학년 1반)을 부를 수 없다
    r = bare_client.post("/api/staff/student-calls", json={"student_id": "30101"}, headers=w["teacher1"])
    assert r.json()["error"]["code"] == "unknown_class"
    assert bare_client.get("/api/staff/meta", headers=w["teacher1"]).json()["places"] == []
    # 첫 학교의 학교 전체 공지는 다른 학교 칠판에 보이지 않는다
    _post_notice(bare_client, w["teacher1"], title="첫 학교 공지")
    assert bare_client.get("/api/classroom/today", headers=board).json()["announcements"] == []
    assert len(bare_client.get("/api/classroom/today", headers=w["cboard"]).json()["announcements"]) == 1
    # 관리자는 다른 학교 학급의 칠판 코드를 발급할 수 없다
    r = bare_client.post("/api/admin/pair-codes", json={"target": "classroom", "classroom_id": room.id}, headers=w["admin"])
    assert r.json()["error"]["code"] == "wrong_classroom"
