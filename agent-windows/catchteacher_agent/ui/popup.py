"""아이콘 위 작은 팝업: 탭 상태 · 호출 · 설정(2026-12-01 사용자 선택). PLAN 7.1."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from catchteacher_agent import APP_NAME, VERSION
from catchteacher_agent.icon import render
from catchteacher_agent.state import ViewState, badge_count, icon_spec, status_label, status_line
from catchteacher_agent.ui.widgets import CallCard, button, clear_layout, label, local_hhmm

from PySide6.QtGui import QPixmap

TABS = ("상태", "호출", "설정")
POPUP_W = 340
POPUP_H = 420
RESULT_LABEL = {"EXPIRED": "응답 없이 끝남", "CANCELLED": "학생이 취소", "UNAVAILABLE": "방해금지로 종료"}


def selected_mode(st: ViewState) -> str | None:
    """상태 탭에서 눌린 것으로 보일 버튼. 수업 중은 서버가 정한 것이라 어느 버튼도 아니다."""
    if st.status == "AWAY":
        return "away"
    if st.status == "PRESENT":
        return "dnd" if st.call_mode == "DND" else "present"
    return None


def _phone_text(phone: str) -> str:
    """01012345678 → 010-1234-5678(읽기 쉽게). 모르는 모양이면 그대로."""
    if len(phone) == 11 and phone.isdigit():
        return f"{phone[:3]}-{phone[3:7]}-{phone[7:]}"
    if len(phone) == 10 and phone.isdigit():
        return f"{phone[:3]}-{phone[3:6]}-{phone[6:]}"
    return phone


class Popup(QWidget):
    tab_changed = Signal(int)

    def __init__(self, backend, actions: dict[str, Callable[[], None]]) -> None:  # noqa: ANN001
        super().__init__(None, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(POPUP_W, POPUP_H)
        self.backend = backend
        self.actions = actions
        self.cards: list[CallCard] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("card")
        outer.addWidget(card)
        v = QVBoxLayout(card)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)

        head = QHBoxLayout()
        self.dot = label()
        head.addWidget(self.dot)
        self.title = label("", "title")
        head.addWidget(self.title, 1)
        if getattr(backend, "is_demo", False):
            head.addWidget(label("시험판", "chip"))
        v.addLayout(head)

        tabs = QFrame()
        tabs.setObjectName("tabs")
        th = QHBoxLayout(tabs)
        th.setContentsMargins(3, 3, 3, 3)
        th.setSpacing(2)
        self.tab_group = QButtonGroup(self)
        self.tab_buttons: list[QPushButton] = []
        for i, name in enumerate(TABS):
            b = QPushButton(name)
            b.setProperty("tab", True)
            b.setCheckable(True)
            self.tab_group.addButton(b, i)
            self.tab_buttons.append(b)
            th.addWidget(b, 1)
        self.tab_group.idClicked.connect(self.show_tab)
        v.addWidget(tabs)

        self.error_label = label("")
        self.error_label.setObjectName("error")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        v.addWidget(self.error_label)
        self._error_timer = QTimer(self)
        self._error_timer.setSingleShot(True)
        self._error_timer.timeout.connect(self.error_label.hide)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._status_page())
        self.stack.addWidget(self._calls_page())
        self.stack.addWidget(self._settings_page())
        v.addWidget(self.stack, 1)
        self.show_tab(0)

    # ── 탭 ───────────────────────────────────
    def show_tab(self, i: int) -> None:
        self.tab_buttons[i].setChecked(True)
        self.stack.setCurrentIndex(i)
        self.tab_changed.emit(i)

    def _status_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("page")
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(False)
        self.mode_buttons: dict[str, QPushButton] = {}
        row = QHBoxLayout()
        row.setSpacing(6)
        for key, text in (("present", "재실"), ("dnd", "방해금지"), ("away", "부재")):
            b = QPushButton(text)
            b.setProperty("mode", key)
            b.setCheckable(True)
            b.setMinimumHeight(48)
            b.clicked.connect(lambda _=False, k=key: self._mode_clicked(k))
            self.mode_buttons[key] = b
            row.addWidget(b, 1)
        v.addLayout(row)
        self.mode_hint = label("", muted=True)
        self.mode_hint.setWordWrap(True)
        v.addWidget(self.mode_hint)
        auto = button("시간표대로 되돌리기", "link", lambda: self.backend.set_mode("auto"))
        v.addWidget(auto, 0, Qt.AlignmentFlag.AlignLeft)
        v.addSpacing(4)
        v.addWidget(label("학생에게 보여 줄 한마디 (30자까지)", muted=True))
        nrow = QHBoxLayout()
        self.note_edit = QLineEdit()
        self.note_edit.setMaxLength(30)
        self.note_edit.setPlaceholderText("예: 회의 중, 13시 복귀")
        self.note_edit.returnPressed.connect(self._save_note)
        nrow.addWidget(self.note_edit, 1)
        nrow.addWidget(button("저장", None, self._save_note))
        v.addLayout(nrow)
        v.addStretch(1)
        return page

    def _calls_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("page")
        self.calls_layout = QVBoxLayout(inner)
        self.calls_layout.setContentsMargins(0, 0, 4, 0)
        self.calls_layout.setSpacing(8)
        scroll.setWidget(inner)
        return scroll

    def _settings_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("page")
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        self.sound_box = QCheckBox("호출 알림음")
        self.sound_box.toggled.connect(lambda on: self.actions["sound"](on))
        v.addWidget(self.sound_box)
        self.autostart_box = QCheckBox("컴퓨터를 켜면 자동으로 시작")
        self.autostart_box.toggled.connect(lambda on: self.actions["autostart"](on))
        v.addWidget(self.autostart_box)
        self.update_box = QCheckBox("새 버전이 나오면 알아서 업데이트")
        self.update_box.toggled.connect(lambda on: self.actions["auto_update"](on))
        v.addWidget(self.update_box)
        upd = QHBoxLayout()
        self.update_label = label("", muted=True)
        self.update_label.setWordWrap(True)
        upd.addWidget(self.update_label, 1)
        self.update_btn = button("지금 확인", None, self.actions["update_now"])
        upd.addWidget(self.update_btn)
        v.addLayout(upd)
        v.addWidget(button("사용 안내 보기", None, self.actions["guide"]))
        row = QHBoxLayout()
        sched = button("시간표 설정 열기")
        phone = button("휴대폰 등록")
        for b in (sched, phone):
            b.setEnabled(False)
            b.setToolTip("준비 중입니다")
            row.addWidget(b, 1)
        v.addLayout(row)
        if not getattr(self.backend, "is_demo", False):
            who = QHBoxLayout()
            self.identity_label = label("", muted=True)
            self.identity_label.setWordWrap(True)
            who.addWidget(self.identity_label, 1)
            who.addWidget(button("이 PC 연결 끊기", None, self.actions["unregister"]))
            v.addLayout(who)
        self.signal_label = label("", muted=True)
        self.signal_label.setWordWrap(True)
        self.signal_label.setVisible(bool(getattr(self.backend, "is_demo", False)))  # 개발용 정보라 일반 사용자에게는 숨긴다
        v.addWidget(self.signal_label)
        if getattr(self.backend, "is_demo", False):
            v.addWidget(label("시험 도구(서버에 연결하지 않음)", muted=True))
            trow = QHBoxLayout()
            trow.addWidget(button("시험 호출 만들기", None, self.backend.create_test_call), 1)
            trow.addWidget(button("연결 끊김 흉내", None, self.backend.toggle_connection), 1)
            v.addLayout(trow)
            v.addWidget(button("수업 알림 시험", None, self.backend.create_test_class_notice))
            v.addWidget(button("점심 허용 확인 시험", None, self.backend.create_test_lunch_ask))
            v.addWidget(button("줄서기 시험", None, self.backend.create_test_waitlist))
        v.addStretch(1)
        bottom = QHBoxLayout()
        bottom.addWidget(label(f"{APP_NAME} {VERSION}", muted=True), 1)
        bottom.addWidget(button("프로그램 끝내기", "danger", self.actions["quit"]))
        v.addLayout(bottom)
        return page

    # ── 동작 ─────────────────────────────────
    def _mode_clicked(self, key: str) -> None:
        # 서버 응답 전에는 바뀐 것으로 보이지 않게 체크를 되돌려 둔다(PLAN 3.1.1).
        self.render(self.backend.state)
        self.backend.set_mode(key)

    def _save_note(self) -> None:
        self.backend.set_note(self.note_edit.text().strip())

    def set_busy(self, busy: bool) -> None:
        for b in self.mode_buttons.values():
            b.setEnabled(not busy)
        for c in self.cards:
            c.set_busy(busy)

    def show_error(self, text: str) -> None:
        self.error_label.setText(text)
        self.error_label.show()
        self._error_timer.start(6000)

    def set_identity(self, text: str) -> None:
        if hasattr(self, "identity_label"):
            self.identity_label.setText(text)

    def set_update(self, auto: bool, available: bool, text: str) -> None:
        """자동 업데이트 칸. 시험 모드(서버 없음)에서는 숨긴다."""
        self.update_box.blockSignals(True)
        self.update_box.setChecked(auto)
        self.update_box.blockSignals(False)
        for w in (self.update_box, self.update_label, self.update_btn):
            w.setVisible(available)
        self.update_label.setText(text)

    def set_update_text(self, text: str) -> None:
        self.update_label.setText(text)

    def set_signal_text(self, text: str) -> None:
        self.signal_label.setText(text)

    def set_settings(self, sound: bool, autostart: bool | None) -> None:
        self.sound_box.blockSignals(True)
        self.sound_box.setChecked(sound)
        self.sound_box.blockSignals(False)
        self.autostart_box.blockSignals(True)
        self.autostart_box.setEnabled(autostart is not None)
        self.autostart_box.setChecked(bool(autostart))
        if autostart is None:
            self.autostart_box.setToolTip("설치한 exe에서만 바꿀 수 있습니다")
        self.autostart_box.blockSignals(False)

    def tick(self) -> None:
        for c in self.cards:
            c.tick()

    def render(self, st: ViewState) -> None:
        self.dot.setPixmap(QPixmap.fromImage(render(icon_spec(st), 22)))
        self.title.setText("연결 중…" if not st.connected else status_line(st).split(" · 대기")[0].split(" · 부재중")[0])
        sel = selected_mode(st) if st.connected else None
        for key, b in self.mode_buttons.items():
            b.setChecked(key == sel)
        if not st.connected:
            self.mode_hint.setText("연결되면 바로 바꿀 수 있어요. 잠시만 기다려 주세요.")
        elif st.status == "IN_CLASS":
            self.mode_hint.setText("지금은 수업 시간이라 호출을 받지 않습니다. 받으려면 재실을 누르세요.")
        else:
            self.mode_hint.setText(f"지금: {status_label(st)}" + (f" · “{st.note}”" if st.note else ""))
        n = badge_count(st)
        self.tab_buttons[1].setText(f"호출 {n}" if n and st.connected else "호출")
        self._render_calls(st)

    def _render_waitlist(self, st: ViewState) -> None:
        """복도 단말기에서 미리 줄 선 학생. 전화한 뒤 '연락함'을 누르면 서버가 번호까지 지운다."""
        self.calls_layout.addWidget(label(f"미리 줄 선 학생 {len(st.waitlist)}명", "title"))
        if not st.waitlist:
            self.calls_layout.addWidget(label("줄 선 학생이 없습니다.", muted=True))
        for w in st.waitlist:
            row = QFrame()
            row.setObjectName("missRow")
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 6, 0, 6)
            h.addWidget(label(f"{w.student_id}  {_phone_text(w.phone)}"), 1)
            h.addWidget(label(local_hhmm(w.created_at), muted=True))
            h.addWidget(button("연락함", None, lambda wid=w.id: self.backend.waitlist_done(wid)))
            self.calls_layout.addWidget(row)

    def _render_calls(self, st: ViewState) -> None:
        clear_layout(self.calls_layout)
        self.cards = []
        if not st.connected:
            self.calls_layout.addWidget(label("연결이 잠시 끊겼어요. 잠시만 기다려 주세요. 연결되면 호출이 자동으로 보입니다.", muted=True))
            self.calls_layout.addStretch(1)
            return
        self.calls_layout.addWidget(label(f"대기 호출 {len(st.pending)}건", "title"))
        if not st.pending:
            self.calls_layout.addWidget(label("기다리는 학생이 없습니다.", muted=True))
        for c in st.pending:
            card = CallCard(c, self.backend.respond)
            self.cards.append(card)
            self.calls_layout.addWidget(card)
        self.calls_layout.addSpacing(6)
        self._render_waitlist(st)
        self.calls_layout.addSpacing(6)
        self.calls_layout.addWidget(label(f"오늘 부재중 {len(st.missed)}건", "title"))
        if not st.missed:
            self.calls_layout.addWidget(label("놓친 호출이 없습니다.", muted=True))
        for c in st.missed:
            row = QFrame()
            row.setObjectName("missRow")
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 6, 0, 6)
            new = "● " if c.id not in st.seen_missed else ""
            h.addWidget(label(f"{new}{c.student_id}  {c.category_label}"), 1)
            h.addWidget(label(f"{local_hhmm(c.created_at)} · {RESULT_LABEL.get(c.status, c.status)}", muted=True))
            self.calls_layout.addWidget(row)
        self.calls_layout.addStretch(1)
