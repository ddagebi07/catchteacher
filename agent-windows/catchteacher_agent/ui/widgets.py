"""팝업과 알림 창이 같이 쓰는 작은 위젯."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout, QWidget

from catchteacher_agent.state import CallItem


def elapsed(since: datetime, now: datetime | None = None) -> str:
    s = max(0, int(((now or datetime.now(timezone.utc)) - since).total_seconds()))
    return f"{s // 60}:{s % 60:02d}"


def local_hhmm(t: datetime) -> str:
    return t.astimezone().strftime("%H:%M")


def label(text: str = "", name: str | None = None, muted: bool = False) -> QLabel:
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    if muted:
        lb.setProperty("muted", True)
    return lb


def button(text: str, kind: str | None = None, on_click: Callable[[], None] | None = None) -> QPushButton:
    b = QPushButton(text)
    if kind:
        b.setProperty("kind", kind)
    if on_click:
        b.clicked.connect(lambda _=False: on_click())
    return b


LATER_MIN, LATER_MAX, LATER_DEFAULT = 1, 60, 5


class LaterPref:
    """"N분 뒤 나가기"의 분. 마지막에 쓴 값을 기억해(설정 파일) 다음 호출 카드가 그 값으로 시작한다."""

    minutes = LATER_DEFAULT
    on_change: Callable[[int], None] | None = None

    @classmethod
    def set(cls, minutes: int) -> None:
        minutes = max(LATER_MIN, min(LATER_MAX, int(minutes)))
        if minutes != cls.minutes:
            cls.minutes = minutes
            if cls.on_change:
                cls.on_change(minutes)


class CallCard(QFrame):
    """대기 호출 한 건: 학번, 용건, 경과, 응답 버튼(PLAN 3.2). 나가는 시각은 "N분 뒤 나가기"에서 분을 정한다."""

    def __init__(self, call: CallItem, respond: Callable[..., None], kind: str = "list") -> None:
        super().__init__()
        self.call = call
        self.setObjectName("callCard")
        self.setProperty("kind", kind)
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 10, 12, 12)
        v.setSpacing(8)
        top = QHBoxLayout()
        top.addWidget(label(call.student_id, "bigNum"))
        meta = f"{call.category_label}" + (" · QR 확인" if call.auth_method == "qr" else "")
        top.addWidget(label(meta, muted=True))
        top.addStretch(1)
        self.timer_label = label(elapsed(call.created_at), muted=True)
        top.addWidget(self.timer_label)
        v.addLayout(top)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.buttons = [
            button("지금 나감", "primary", lambda: respond(call.id, "now")),
            button("어려움", "danger", lambda: respond(call.id, "decline")),
        ]
        for b in self.buttons:
            row.addWidget(b, 1)
        v.addLayout(row)
        later = QHBoxLayout()
        later.setSpacing(6)
        # 알림 창은 포커스를 받지 않아 글자 입력이 안 되므로 화살표(누르고 있으면 빨라짐)로도 고를 수 있게 한다.
        self.minutes = QSpinBox()
        self.minutes.setRange(LATER_MIN, LATER_MAX)
        self.minutes.setAccelerated(True)
        self.minutes.setSuffix(" 분 뒤")
        self.minutes.setValue(LaterPref.minutes)
        self.minutes.valueChanged.connect(LaterPref.set)
        later.addWidget(self.minutes)
        self.later_button = button("나가기", None, lambda: respond(call.id, "later", self.minutes.value()))
        self.buttons.append(self.later_button)
        later.addWidget(self.later_button, 1)
        v.addLayout(later)

    def tick(self) -> None:
        self.timer_label.setText(elapsed(self.call.created_at))

    def set_busy(self, busy: bool) -> None:
        for b in self.buttons:
            b.setEnabled(not busy)
        self.minutes.setEnabled(not busy)


def clear_layout(layout) -> None:  # noqa: ANN001
    while layout.count():
        item = layout.takeAt(0)
        w: QWidget | None = item.widget()
        if w is not None:
            w.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())
