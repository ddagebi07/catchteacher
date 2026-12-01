"""호출 알림 창(PLAN 3.3의 1단계, 7.1): 아이콘 근처 항상 위 작은 창 + 응답 버튼 3개.

Windows 기본 알림(토스트)은 집중 모드·발표 중에 막힐 수 있어 쓰지 않는다.
포커스를 빼앗지 않는다(타이핑 중인 선생님의 입력이 창으로 들어가지 않게).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QProgressBar, QVBoxLayout, QWidget

from catchteacher_agent.state import CallItem
from catchteacher_agent.ui.widgets import CallCard, button, label

ALERT_W = 340
# 서버가 교무실 화면에서 음성으로 부르기 전까지 기다리는 시간(서버 ESCALATION_STEP_S와 같다, 사용자 지시 2026-12-01).
WAIT_S = 30
PROGRESS_STEPS = 1000


def progress_value(created_at: datetime, now: datetime | None = None, wait_s: int = WAIT_S) -> int:
    """호출이 온 뒤 흐른 시간을 0~PROGRESS_STEPS로. wait_s가 지나면 가득 찬 채로 둔다."""
    s = max(0.0, ((now or datetime.now(timezone.utc)) - created_at).total_seconds())
    return min(PROGRESS_STEPS, int(s / wait_s * PROGRESS_STEPS))


class AlertWindow(QWidget):
    def __init__(self, respond: Callable[..., None], open_popup: Callable[[], None]) -> None:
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
        self.bar = QProgressBar()  # 30초 동안 천천히 지나가는 얇은 막대
        self.bar.setObjectName("alertProgress")
        self.bar.setRange(0, PROGRESS_STEPS)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(3)
        self.v.addWidget(self.bar)
        self._bar_timer = QTimer(self)
        self._bar_timer.timeout.connect(self._update_bar)

    def show_call(self, call: CallItem, waiting: int) -> None:
        """가장 오래 기다린 대기 호출 한 건을 보인다. 나머지는 '외 n건'."""
        if self.card is not None:
            self.card.deleteLater()
        self.call = call
        self.card = CallCard(call, self.respond, kind="alert")
        self.v.addWidget(self.card)
        self.more.setText(f"외 {waiting - 1}건" if waiting > 1 else "")
        self._update_bar()
        self._bar_timer.start(100)
        self.adjustSize()

    def _update_bar(self) -> None:
        if self.call is None:
            return
        v = progress_value(self.call.created_at)
        self.bar.setValue(v)
        if v >= PROGRESS_STEPS:
            self._bar_timer.stop()

    def hideEvent(self, event) -> None:  # noqa: ANN001, N802
        self._bar_timer.stop()
        super().hideEvent(event)

    def tick(self) -> None:
        if self.card is not None:
            self.card.tick()

    def set_busy(self, busy: bool) -> None:
        if self.card is not None:
            self.card.set_busy(busy)
