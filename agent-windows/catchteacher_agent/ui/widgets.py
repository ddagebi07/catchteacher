"""팝업과 알림 창이 같이 쓰는 작은 위젯."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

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


class CallCard(QFrame):
    """대기 호출 한 건: 학번, 용건, 경과, 응답 세 버튼(PLAN 3.2)."""

    def __init__(self, call: CallItem, respond: Callable[[str, str], None], kind: str = "list") -> None:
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
            button("5분 후", None, lambda: respond(call.id, "later")),
            button("어려움", "danger", lambda: respond(call.id, "decline")),
        ]
        for b in self.buttons:
            row.addWidget(b, 1)
        v.addLayout(row)

    def tick(self) -> None:
        self.timer_label.setText(elapsed(self.call.created_at))

    def set_busy(self, busy: bool) -> None:
        for b in self.buttons:
            b.setEnabled(not busy)


def clear_layout(layout) -> None:  # noqa: ANN001
    while layout.count():
        item = layout.takeAt(0)
        w: QWidget | None = item.widget()
        if w is not None:
            w.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())
