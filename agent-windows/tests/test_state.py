from datetime import datetime, timedelta, timezone

from catchteacher_agent.state import CallItem, ViewState, badge_text, icon_color, icon_spec, mask_student, status_line

T0 = datetime(2026, 12, 1, 1, 0, tzinfo=timezone.utc)


def call(i, status="PENDING", responded=False, minutes=0):
    return CallItem(
        id=f"c{i}", student_id="10203", category="question", status=status,
        created_at=T0 + timedelta(minutes=minutes), expires_at=T0 + timedelta(minutes=minutes + 3), responded=responded,
    )


def test_colors_follow_server_values():
    assert icon_color(ViewState(True, "PRESENT", "FREE", True)) == "blue"
    assert icon_color(ViewState(True, "PRESENT", "DND", False)) == "red"
    assert icon_color(ViewState(True, "IN_CLASS", "FREE", False)) == "red"
    # 재실·Free지만 서버가 호출 불가라고 하면(응답 어려움) 적색
    assert icon_color(ViewState(True, "PRESENT", "FREE", False)) == "red"
    assert icon_color(ViewState(True, "AWAY", "FREE", False)) == "gray"
    assert icon_color(ViewState(True, "AWAY", "DND", False)) == "gray"


def test_count_is_pending_plus_unseen_missed():
    st = ViewState(True, "PRESENT", "FREE", True, calls=(
        call(1), call(2, "EXPIRED"), call(3, "CANCELLED"), call(4, "UNAVAILABLE"),
        call(5, "DECLINED", responded=True), call(6, "ACCEPTED_NOW", responded=True),
    ), seen_missed=frozenset({"c3"}))
    assert [c.id for c in st.pending] == ["c1"]
    assert {c.id for c in st.missed} == {"c2", "c3", "c4"}
    assert icon_spec(st).count == 1 + 2


def test_disconnected_hides_state_and_count():
    st = ViewState(False, "PRESENT", "FREE", True, calls=(call(1),))
    spec = icon_spec(st)
    assert spec.hollow and spec.color == "gray" and spec.count == 0
    assert status_line(st) == "연결 중입니다 · 잠시만 기다려 주세요"


def test_badge_text():
    assert [badge_text(n) for n in (0, 1, 9, 10, 37)] == ["", "1", "9", "9+", "9+"]


def test_status_line():
    st = ViewState(True, "PRESENT", "FREE", True, calls=(call(1), call(2, "EXPIRED")))
    assert status_line(st) == "재실 · 호출 가능 · 대기 호출 1건 · 부재중 1건"
    assert status_line(ViewState(True, "IN_CLASS")) == "수업 중 · 호출 불가"
    assert status_line(ViewState(True, "PRESENT", "DND")) == "재실 · 방해금지"


def test_mask_student():
    assert mask_student("10203") == "10***"


def test_class_place_in_status_line_and_snapshot_waitlist():
    from catchteacher_agent.state import ViewState, apply_teacher, apply_waitlist, from_snapshot, status_label, status_line

    t = {"status": "IN_CLASS", "call_mode": "FREE", "callable": False, "note": "", "class_place": "1-1"}
    st = apply_teacher(ViewState(connected=True), t)
    assert status_label(st) == "1-1 수업 중" and status_line(st).startswith("1-1 수업 중 · 호출 불가")
    # 수업이 끝나면 장소는 따라 사라진다
    st = apply_teacher(st, {**t, "status": "PRESENT", "class_place": "1-1"})
    assert st.class_place == "" and status_label(st) == "재실"
    # 장소가 시간표에 없으면 그냥 '수업 중'
    st = apply_teacher(st, {**t, "class_place": None})
    assert status_label(st) == "수업 중"

    rows = [
        {"id": 2, "student_id": "20102", "created_at": "2027-03-08T01:05:00+00:00"},
        {"id": 1, "student_id": "10101", "created_at": "2027-03-08T01:00:00+00:00"},
    ]
    snap = {"teacher": t, "calls": [], "waitlist": rows}
    st = from_snapshot(ViewState(connected=False), snap)
    assert [w.id for w in st.waitlist] == [1, 2]  # 먼저 온 순
    assert "줄선 학생 2명" in status_line(apply_teacher(st, {**t, "status": "PRESENT", "callable": True}))
    assert apply_waitlist(st, []).waitlist == ()


def test_waitlist_students_add_to_badge_until_done():
    from datetime import datetime, timezone

    from catchteacher_agent.state import WaitItem, badge_count

    def w(i):
        return WaitItem(id=f"w{i}", student_id="10203", created_at=datetime(2026, 12, 1, tzinfo=timezone.utc))

    st = ViewState(True, "PRESENT", "FREE", True, calls=(call(1),))
    assert icon_spec(st).count == 1
    st = ViewState(True, "PRESENT", "FREE", True, calls=(call(1),), waitlist=(w(1), w(2)))
    assert badge_count(st) == 3 and icon_spec(st).count == 3  # 줄 선 학생마다 1씩 올라간다
    st = ViewState(True, "PRESENT", "FREE", True, waitlist=(w(1),), seen_missed=frozenset({"x"}))
    assert icon_spec(st).count == 1  # 호출 탭을 봐도 '확인' 전에는 안 빠진다
    st = ViewState(True, "PRESENT", "FREE", True, waitlist=())
    assert icon_spec(st).count == 0  # 확인 뒤에는 사라진다


def test_category_label_uses_school_name_when_given():
    from catchteacher_agent.state import call_from_dict

    d = {"id": "c", "student_id": "10203", "category": "consult", "status": "PENDING",
         "created_at": "2027-03-08T01:00:00+00:00", "expires_at": "2027-03-08T01:02:00+00:00"}
    assert call_from_dict(d).category_label == "상담"
    assert call_from_dict({**d, "category_label": "진로 상담"}).category_label == "진로 상담"
