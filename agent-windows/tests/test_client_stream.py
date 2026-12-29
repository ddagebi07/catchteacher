import json

import httpx
import pytest

from catchteacher_agent.client import ApiClient, ApiError, normalize_server
from catchteacher_agent.server_backend import mode_requests
from catchteacher_agent.state import ViewState, apply_call, call_from_dict, from_snapshot
from catchteacher_agent.stream import backoff, parse_sse
from catchteacher_agent.ui.pair_dialog import clean_code


def transport(handler):
    return httpx.MockTransport(handler)


def test_normalize_server():
    assert normalize_server(" callt.example.kr/ ") == "https://callt.example.kr"
    assert normalize_server("http://127.0.0.1:8000") == "http://127.0.0.1:8000"


def test_pair_sends_agent_client_and_no_token_in_url():
    seen = {}

    def h(req: httpx.Request):
        seen["url"] = str(req.url)
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"device_kind": "teacher_agent", "token": "t" * 43})

    res = ApiClient("https://x.kr", transport=transport(h)).pair("ab2c 3d4e", "PC 1")
    assert res.token == "t" * 43
    assert seen["url"] == "https://x.kr/api/devices/pair"
    assert seen["body"] == {"code": "AB2C3D4E", "label": "PC 1", "client": "agent"}


def test_pair_rejects_non_teacher_code():
    h = lambda req: httpx.Response(200, json={"device_kind": "kiosk", "token": "x"})  # noqa: E731
    with pytest.raises(ApiError) as e:
        ApiClient("https://x.kr", transport=transport(h)).pair("AAAAAAAA", "PC")
    assert "선생님 PC용" in e.value.message


def test_server_error_message_is_kept():
    h = lambda req: httpx.Response(400, json={"error": {"code": "invalid_code", "message": "코드가 맞지 않거나 만료되었습니다."}})  # noqa: E731
    with pytest.raises(ApiError) as e:
        ApiClient("https://x.kr", transport=transport(h)).pair("AAAAAAAA", "PC")
    assert e.value.code == "invalid_code" and e.value.message.startswith("코드가")


def test_bearer_header_and_401():
    def h(req):
        assert req.headers["authorization"] == "Bearer tok"
        return httpx.Response(401, json={"error": {"code": "unauthorized", "message": "등록된 기기가 아닙니다."}})

    with pytest.raises(ApiError) as e:
        ApiClient("https://x.kr", "tok", transport=transport(h)).me()
    assert e.value.unauthorized


def test_network_error_is_korean():
    def h(req):
        raise httpx.ConnectError("boom")

    with pytest.raises(ApiError) as e:
        ApiClient("https://x.kr", transport=transport(h)).me()
    assert e.value.code == "network" and "연결" in e.value.message


def test_parse_sse():
    lines = [
        ": keepalive", "", "event: snapshot", 'data: {"a": 1}', "",
        "event: call.created", 'data: {"id":', 'data: "x"}', "", "event: bad", "data: {", "",
    ]
    evs = list(parse_sse(lines))
    assert [(e.event, e.data) for e in evs] == [("snapshot", {"a": 1}), ("call.created", {"id": "x"})]


def test_backoff():
    assert [backoff(i) for i in range(8)] == [1, 2, 4, 8, 16, 30, 30, 30]


def test_clean_code():
    assert clean_code("ab2c-3d4e ") == "AB2C3D4E"


CALL = {"id": "c1", "teacher_id": 1, "category": "consult", "status": "PENDING", "auth_method": "qr",
        "created_at": "2026-12-01T01:00:00+00:00", "expires_at": "2026-12-01T01:03:00+00:00",
        "responded_at": None, "level": 1, "student_id": "10203"}


def test_snapshot_and_call_updates():
    snap = {"teacher": {"id": 1, "name": "김T", "status": "PRESENT", "call_mode": "FREE", "callable": True, "note": "회의"},
            "calls": [CALL]}
    st = from_snapshot(ViewState(False), snap)
    assert st.connected and st.callable and st.note == "회의" and len(st.pending) == 1
    st = apply_call(st, {**CALL, "status": "EXPIRED"})
    assert st.pending == [] and [c.id for c in st.missed] == ["c1"]
    st = apply_call(st, {**CALL, "id": "c2", "status": "DECLINED"})
    assert len(st.calls) == 2 and call_from_dict({**CALL, "status": "DECLINED"}).responded


def test_mode_requests():
    free = ViewState(True, "PRESENT", "FREE", True)
    dnd = ViewState(True, "PRESENT", "DND", False)
    away = ViewState(True, "AWAY", "FREE", False)
    assert mode_requests("present", free) == [("presence", "PRESENT")]
    assert mode_requests("present", dnd) == [("presence", "PRESENT"), ("call_mode", "FREE")]
    assert mode_requests("dnd", free) == [("call_mode", "DND")]
    assert mode_requests("dnd", away) == [("presence", "PRESENT"), ("call_mode", "DND")]
    assert mode_requests("away", dnd) == [("presence", "AWAY")]
    assert mode_requests("auto", dnd) == [("presence", "AUTO"), ("call_mode", "SCHEDULE")]


def test_waitlist_requests_and_204():
    import httpx

    from catchteacher_agent.client import ApiClient

    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, req.url.path))
        if req.method == "GET":
            return httpx.Response(200, json=[{"id": 1, "student_id": "10101", "created_at": "2027-03-08T01:00:00+00:00"}])
        return httpx.Response(204)

    api = ApiClient("https://x.example", "tok", transport=httpx.MockTransport(handler))
    assert api.waitlist()[0]["id"] == 1
    assert api.waitlist_done(1) is None
    assert seen == [("GET", "/api/teacher/waitlist"), ("POST", "/api/teacher/waitlist/1/done")]
    api.close()


def test_respond_sends_minutes_only_for_later():
    import json

    import httpx

    from catchteacher_agent.client import ApiClient

    bodies = []

    def handler(req: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(req.content))
        return httpx.Response(200, json={})

    api = ApiClient("https://x.example", "tok", transport=httpx.MockTransport(handler))
    api.respond("c1", "later", 15)
    api.respond("c1", "later")
    api.respond("c1", "now", 15)  # 분은 '나중에'에서만 보낸다
    assert bodies == [{"action": "later", "minutes": 15}, {"action": "later"}, {"action": "now"}]
    api.close()


def test_pair_by_name_sends_name_and_optional_teacher_id():
    seen = []

    def h(req: httpx.Request):
        seen.append((str(req.url), json.loads(req.content)))
        return httpx.Response(200, json={"device_kind": "teacher_agent", "token": "t" * 43})

    api = ApiClient("https://x.kr", transport=transport(h))
    assert api.pair_by_name(" 홍길동 ", "abcd 2345", "PC 1").token == "t" * 43
    api.pair_by_name("홍길동", "ABCD2345", "PC 1", teacher_id=7)
    assert seen[0] == ("https://x.kr/api/devices/pair-by-name", {"name": "홍길동", "school_code": "ABCD2345", "label": "PC 1"})
    assert seen[1][1]["teacher_id"] == 7


def test_ambiguous_name_error_carries_choices():
    choices = [{"teacher_id": 1, "name": "홍길동", "office": "교무실A"}, {"teacher_id": 2, "name": "홍길동", "office": "교무실B"}]

    def h(req: httpx.Request):
        return httpx.Response(409, json={"error": {"code": "ambiguous_name", "message": "여러 분", "choices": choices}})

    with pytest.raises(ApiError) as e:
        ApiClient("https://x.kr", transport=transport(h)).pair_by_name("홍길동", "ABCD2345", "PC")
    assert e.value.code == "ambiguous_name" and e.value.extra["choices"] == choices


def test_register_picks_name_or_code_by_hangul():
    from catchteacher_agent.ui.pair_dialog import has_hangul

    assert has_hangul("홍길동") and has_hangul("Kim 김") and not has_hangul("AB2C3D4E") and not has_hangul("ab2c-3d4e")
