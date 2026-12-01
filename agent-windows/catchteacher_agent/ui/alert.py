"""호출 알림 창(PLAN 3.3의 1단계, 7.1): 아이콘 근처 항상 위 작은 창 + 응답 버튼 3개.

Windows 기본 알림(토스트)은 집중 모드·발표 중에 막힐 수 있어 쓰지 않는다.
포커스를 빼앗지 않는다(타이핑 중인 선생님의 입력이 창으로 들어가지 않게).
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from catchteacher_agent.state import CallItem
from catchteacher_agent.ui.widgets import CallCard, button, label

ALERT_W = 340


class AlertWindow(QWidget):
    def __init__(self, respond: Callable[[str, str], None], open_popup: Callable[[], None]) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedWidth(ALERT_W)
        self.respond = respond
        self.call: CallItem | None = None
        self.card: CallCard | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setObjectName("card")
        outer.addWidget(frame)
        self.v = QVBoxLayout(frame)
        self.v.setContentsMargins(14, 12, 14, 12)
        self.v.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(label("학생 호출", "title"), 1)
        self.more = label("", muted=True)
        head.addWidget(self.more)
        head.addWidget(button("열기", "link", open_popup))
        head.addWidget(button("닫기", "link", self.hide))
        self.v.addLayout(head)

    def show_call(self, call: CallItem, waiting: int) -> None:
        """가장 오래 기다린 대기 호출 한 건을 보인다. 나머지는 '외 n건'."""
        if self.card is not None:
            self.card.deleteLater()
        self.call = call
        self.card = CallCard(call, self.respond, kind="alert")
        self.v.addWidget(self.card)
        self.more.setText(f"외 {waiting - 1}건" if waiting > 1 else "")
        self.adjustSize()

    def tick(self) -> None:
        if self.card is not None:
            self.card.tick()

    def set_busy(self, busy: bool) -> None:
        if self.card is not None:
            self.card.set_busy(busy)
