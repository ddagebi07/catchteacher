"""팝업·알림 창을 화면 없이(offscreen) 띄워 동작을 확인한다. 실제 Windows 결과가 아니다."""

from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton

from catchteacher_agent.demo import RESPONSE_DELAY_MS, DemoBackend
from catchteacher_agent.ui.popup import Popup, selected_mode
from catchteacher_agent.state import ViewState


def make(qapp):
    b = DemoBackend()
    p = Popup(b, {"sound": lambda on: None, "autostart": lambda on: None, "quit": lambda: None, "unregister": lambda: None,
                       "auto_update": lambda on: None, "update_now": lambda: None, "guide": lambda: None})
    b.changed.connect(p.render)
    b.busy.connect(p.set_busy)
    p.render(b.state)
    return b, p


def test_three_tabs_switch(qapp):
    _, p = make(qapp)
    assert [b.text() for b in p.tab_buttons] == ["상태", "호출", "설정"]
    for i in (1, 2, 0):
        p.tab_buttons[i].click()
        assert p.stack.currentIndex() == i


def test_mode_change_waits_for_backend(qapp):
    b, p = make(qapp)
    assert p.mode_buttons["present"].isChecked()
    p.mode_buttons["dnd"].click()
    # 응답 전: 아직 재실이 눌린 상태, 버튼 잠김(PLAN 3.1.1)
    assert p.mode_buttons["present"].isChecked() and not p.mode_buttons["dnd"].isChecked()
    assert not p.mode_buttons["away"].isEnabled()
    QTest.qWait(RESPONSE_DELAY_MS + 100)
    assert p.mode_buttons["dnd"].isChecked() and not p.mode_buttons["present"].isChecked()
    assert b.state.call_mode == "DND"


def test_dnd_closes_pending_calls(qapp):
    b, p = make(qapp)
    closed = []
    b.closed.connect(closed.append)
    b.create_test_call()
    assert len(b.state.pending) == 1
    b.set_mode("dnd")
    QTest.qWait(RESPONSE_DELAY_MS + 100)
    assert b.state.pending == [] and len(closed) == 1
    assert b.state.missed[0].status == "UNAVAILABLE"


def test_respond_removes_card(qapp):
    b, p = make(qapp)
    b.create_test_call()
    assert len(p.cards) == 1 and p.tab_buttons[1].text() == "호출 1"
    p.cards[0].buttons[0].click()
    QTest.qWait(RESPONSE_DELAY_MS + 100)
    assert p.cards == [] and b.state.missed == []


def test_selected_mode():
    assert selected_mode(ViewState(True, "IN_CLASS")) is None
    assert selected_mode(ViewState(True, "AWAY", "DND")) == "away"


def test_class_notice_text_with_and_without_place():
    from catchteacher_agent.ui.notice import notice_key, notice_text

    t, b = notice_text({"minutes": 3, "start": "10:00", "place": "2-3"})
    assert t == "곧 수업이 있어요" and b == "3분 뒤(10:00) 2-3 수업이 있어요."
    assert notice_text({"minutes": 1, "start": "10:00", "place": None})[1] == "1분 뒤(10:00) 수업이 있어요."
    assert notice_key({"period_no": 4, "start": "10:00", "place": "2-3"}) == notice_key({"period_no": 4, "start": "10:00", "place": "2-3"})


def test_class_notice_window_shows_and_hides(qapp):
    from catchteacher_agent.ui.notice import ClassNoticeWindow

    w = ClassNoticeWindow()
    w.show_notice({"minutes": 2, "start": "10:00", "place": "1-1"})
    w.show()
    assert "1-1" in w.body.text() and w.isVisible()
    w._timer.timeout.emit()
    assert not w.isVisible()
    w.deleteLater()


def test_server_backend_emits_notice_only_for_me(qapp):
    from catchteacher_agent.server_backend import ServerBackend

    b = ServerBackend("https://x.example", "tok", "예시")
    b.teacher_id = 7
    got = []
    b.class_notice.connect(got.append)
    b._on_event("class.upcoming", {"teacher_id": 8, "start": "10:00"})
    b._on_event("class.upcoming", {"teacher_id": 7, "start": "10:00", "place": "2-3"})
    assert len(got) == 1 and got[0]["place"] == "2-3"
    b.stop()
    b.deleteLater()


def test_waitlist_rows_and_done(qapp):
    b, p = make(qapp)
    p.tab_buttons[1].click()
    b.create_test_waitlist()
    b.create_test_waitlist()
    texts = [lb.text() for lb in p.findChildren(type(p.title))]
    assert any("미리 줄 선 학생 2명" in t for t in texts)
    assert [x for x in p.findChildren(QPushButton) if x.text() == "확인"]
    b.waitlist_done(b.state.waitlist[0].id)
    assert len(b.state.waitlist) == 1
    assert any("미리 줄 선 학생 1명" in lb.text() for lb in p.findChildren(type(p.title)))


def test_waitlist_changed_event_refetches_and_done_removes(qapp, monkeypatch):
    from catchteacher_agent.server_backend import ServerBackend

    rows = [{"id": 5, "student_id": "10101", "created_at": "2027-03-08T01:00:00+00:00"}]
    b = ServerBackend("https://x.example", "tok", "예시")
    b.teacher_id = 7
    monkeypatch.setattr(b.api, "waitlist", lambda: rows)
    done = []
    monkeypatch.setattr(b.api, "waitlist_done", lambda i: done.append(i))
    b._on_event("waitlist.changed", {"teacher_id": 8, "count": 1})  # 남의 것은 무시
    b._on_event("waitlist.changed", {"teacher_id": 7, "count": 1})
    for _ in range(50):
        QTest.qWait(20)
        if b.state.waitlist:
            break
    assert [w.id for w in b.state.waitlist] == [5]
    b.waitlist_done(5)
    for _ in range(50):
        QTest.qWait(20)
        if not b.state.waitlist:
            break
    assert done == [5] and b.state.waitlist == ()
    b.stop()
    b.deleteLater()


def test_later_button_sends_chosen_minutes_and_remembers(qapp):
    from datetime import datetime, timedelta, timezone

    from catchteacher_agent.state import CallItem
    from catchteacher_agent.ui.widgets import CallCard, LaterPref

    LaterPref.minutes, LaterPref.on_change = 5, None
    saved, sent = [], []
    LaterPref.on_change = saved.append
    now = datetime.now(timezone.utc)
    c = CallItem("c1", "10101", "question", "PENDING", now, now + timedelta(minutes=3))
    card = CallCard(c, lambda *a: sent.append(a))
    assert card.minutes.value() == 5 and card.minutes.suffix() == " 분 뒤"
    card.later_button.click()
    assert sent == [("c1", "later", 5)]
    card.minutes.setValue(12)
    card.later_button.click()
    assert sent[-1] == ("c1", "later", 12) and saved == [12]
    # 다음 카드는 마지막에 쓴 값으로 시작하고, 범위를 넘는 값은 맞춘다
    other = CallCard(c, lambda *a: None)
    assert other.minutes.value() == 12
    other.deleteLater()
    LaterPref.set(999)
    assert LaterPref.minutes == 60
    LaterPref.set(0)
    assert LaterPref.minutes == 1
    # 지금 나감·어려움은 분이 없다
    card.buttons[0].click()
    card.buttons[1].click()
    assert sent[-2:] == [("c1", "now"), ("c1", "decline")]
    card.set_busy(True)
    assert not card.minutes.isEnabled() and not card.later_button.isEnabled()
    card.deleteLater()
    LaterPref.minutes, LaterPref.on_change = 5, None


def test_guide_pages_and_buttons(qapp):
    from catchteacher_agent.ui.guide import PAGES, GuideDialog

    g = GuideDialog(first_run=True)
    assert len(PAGES) == 5 and g.step.text() == "1 / 5" and g.prev.isHidden()
    for _ in range(len(PAGES) - 1):
        g.go(1)
    assert g.next.text() == "시작하기" and not g.prev.isHidden()
    all_text = " ".join(lb.text() for lb in g.findChildren(type(g.title)))
    assert "^" in all_text and "끌어서" in all_text  # 숨겨진 아이콘 안내
    g.go(-1)
    assert g.next.text() == "다음"
    g.go(1), g.go(1)
    assert g.result() == g.DialogCode.Accepted
    g.deleteLater()


def test_guide_color_page_lists_three_colors(qapp):
    from catchteacher_agent.ui.guide import GuideDialog

    g = GuideDialog()
    g.show_page(1)
    texts = [lb.text() for lb in g.findChildren(type(g.title))]
    assert any(t.startswith("파랑") for t in texts) and any(t.startswith("빨강") for t in texts) and any(t.startswith("회색") for t in texts)
    g.deleteLater()


def test_settings_has_guide_button(qapp):
    b, p = make(qapp)
    assert any(x.text() == "사용 안내 보기" for x in p.findChildren(QPushButton))


def test_ensure_autostart_registers_when_on_and_skips_when_off(qapp, monkeypatch, tmp_path):
    from catchteacher_agent import app as app_mod, win_signals

    calls = []
    monkeypatch.setattr(win_signals, "autostart_supported", lambda: True)
    monkeypatch.setattr(win_signals, "set_autostart", lambda on, exe: calls.append((on, exe)))
    monkeypatch.setattr(app_mod.config, "app_dir", lambda: tmp_path)
    t = app_mod.TrayApp(qapp, DemoBackend())
    try:
        calls.clear()
        t.settings.autostart = True
        t.ensure_autostart()
        assert len(calls) == 1 and calls[0][0] is True
        calls.clear()
        t.set_autostart(False)  # 사용자가 끄면 기록하고, 다음부터 다시 켜지 않는다
        assert calls[-1][0] is False and t.settings.autostart is False
        calls.clear()
        t.ensure_autostart()
        assert calls == []
    finally:
        t.tray.hide()
        t.ticker.stop()
        t.popup.deleteLater()
        t.alert.deleteLater()
        t.notice.deleteLater()


def test_pair_dialog_accepts_korean_name_or_code(qapp):
    from catchteacher_agent.ui.pair_dialog import PairDialog

    d = PairDialog("https://x.kr")
    d.code.setText("홍")
    d._on_edit("홍")
    d.school_code.setText("ABCD2345")
    d._on_edit("홍")
    assert not d.ok.isEnabled()  # 한 글자는 이름으로 보지 않는다
    d.school_code.setText("")
    d.code.setText("홍길동")
    d._on_edit("홍길동")
    assert not d.ok.isEnabled() and not d.school_code.isHidden()  # 이름만으로는 등록하지 못한다
    d.school_code.setText("ab2c-3d4e")
    d._on_edit_school("ab2c-3d4e")
    assert d.school_code.text() == "AB2C3D4E"
    assert d.ok.isEnabled() and d.code.text() == "홍길동"  # 한글은 그대로 둔다
    d.code.setText("ab2c 3d4e")
    d._on_edit("ab2c 3d4e")
    assert d.code.text() == "AB2C3D4E" and d.ok.isEnabled()
    assert d.school_code.isHidden()  # 1회용 코드는 학교 코드가 필요 없다
    d.deleteLater()


def test_waitlist_raises_calls_tab_count_and_done_lowers_it(qapp):
    b, p = make(qapp)
    b.create_test_waitlist()
    b.create_test_waitlist()
    assert p.tab_buttons[1].text() == "호출 2"
    b.waitlist_done(b.state.waitlist[0].id)
    assert p.tab_buttons[1].text() == "호출 1"
    b.waitlist_done(b.state.waitlist[0].id)
    assert p.tab_buttons[1].text() == "호출"


def test_alert_progress_bar_runs_over_30_seconds(qapp):
    from datetime import datetime, timedelta, timezone

    from catchteacher_agent.ui.alert import PROGRESS_STEPS, WAIT_S, AlertWindow, progress_value

    t0 = datetime(2026, 12, 1, 5, 0, tzinfo=timezone.utc)
    assert WAIT_S == 30
    assert progress_value(t0, t0) == 0
    assert progress_value(t0, t0 + timedelta(seconds=15)) == PROGRESS_STEPS // 2
    assert progress_value(t0, t0 + timedelta(seconds=30)) == PROGRESS_STEPS
    assert progress_value(t0, t0 + timedelta(seconds=300)) == PROGRESS_STEPS  # 넘으면 가득 찬 채
    assert progress_value(t0, t0 - timedelta(seconds=5)) == 0  # 시계가 어긋나도 음수는 없다

    b, p = make(qapp)
    b.create_test_call()
    a = AlertWindow(b.respond, lambda: None)
    a.show_call(b.state.pending[0], 1)
    assert a.bar.maximum() == PROGRESS_STEPS and a.bar.height() <= 3
    a.show()
    a.hide()
    assert not a._bar_timer.isActive()  # 닫으면 타이머도 멈춘다
    a.deleteLater()


def test_decline_switches_status_to_dnd_in_demo(qapp):
    b, p = make(qapp)
    b.create_test_call()
    p.cards[0].buttons[1].click()  # '어려움'
    QTest.qWait(RESPONSE_DELAY_MS + 100)
    assert b.state.call_mode == "DND" and not b.state.callable
    assert p.mode_buttons["dnd"].isChecked()


def test_lunch_ask_text_and_show_ms():
    from datetime import datetime

    from catchteacher_agent.ui.lunch import MAX_SHOW_MS, ask_text, show_ms

    title, body = ask_text({"until": "13:40"})
    assert title == "학생 호출을 허용하시겠어요?" and "13:40까지" in body
    now = datetime(2027, 3, 8, 13, 10)
    assert show_ms({"until": "13:40"}, now) == 30 * 60_000
    assert show_ms({"until": "13:00"}, now) == 0
    assert show_ms({}, now) == MAX_SHOW_MS


def test_lunch_ask_buttons_answer(qapp):
    from datetime import datetime

    from catchteacher_agent.ui.lunch import LunchAskWindow

    got = []
    w = LunchAskWindow(got.append)
    w.show_ask({"until": "13:40"}, datetime(2027, 3, 8, 13, 10))
    w.show()
    w.yes_btn.click()
    assert got == [True] and not w.isVisible()
    w.show()
    w.no_btn.click()
    assert got == [True, False] and not w.isVisible()
    w.deleteLater()


def test_server_backend_emits_lunch_ask_only_for_me(qapp):
    from catchteacher_agent.server_backend import ServerBackend

    b = ServerBackend("https://x.example", "tok", "예시")
    b.teacher_id = 7
    got = []
    b.lunch_ask.connect(got.append)
    b._on_event("lunch.ask", {"teacher_id": 8, "until": "13:40"})
    b._on_event("lunch.ask", {"teacher_id": 7, "until": "13:40"})
    assert len(got) == 1
    b.stop()
    b.deleteLater()
