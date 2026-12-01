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
    assert status_line(st) == "서버 연결 끊김"


def test_badge_text():
    assert [badge_text(n) for n in (0, 1, 9, 10, 37)] == ["", "1", "9", "9+", "9+"]


def test_status_line():
    st = ViewState(True, "PRESENT", "FREE", True, calls=(call(1), call(2, "EXPIRED")))
    assert status_line(st) == "재실 · 호출 가능 · 대기 호출 1건 · 부재중 1건"
    assert status_line(ViewState(True, "IN_CLASS")) == "수업 중 · 호출 불가"
    assert status_line(ViewState(True, "PRESENT", "DND")) == "재실 · 방해 금지"


def test_mask_student():
    assert mask_student("10203") == "10***"
