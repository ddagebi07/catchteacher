"""다음 교시 수업 알림 창(사용자 지시 2026-12-01). 서버가 수업 시작 몇 분 전에 보낸 `class.upcoming`을 보여 준다.

호출 알림 창처럼 포커스를 빼앗지 않는 작은 창이고, 몇 초 뒤 스스로 사라진다. 시간표 판정은 서버가 한다.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from catchteacher_agent.ui.widgets import button, label

NOTICE_W = 320
AUTO_HIDE_MS = 30_000


def notice_text(data: dict) -> tuple[str, str]:
    """(제목, 본문). 장소가 시간표에 없으면 수업이 있다는 사실만 알린다."""
    mins = int(data.get("minutes") or 0)
    when = f"{mins}분 뒤({data.get('start', '')})" if mins > 0 else f"곧({data.get('start', '')})"
    place = str(data.get("place") or "").strip()
    title = "곧 수업이 있어요"
    body = f"{when} {place} 수업" if place else f"{when} 수업이 있어요."
    if place:
        body += "이 있어요."
    return title, body


def notice_key(data: dict) -> tuple:
    """같은 교시 알림이 두 번 와도(서버를 다시 켰을 때 등) 한 번만 보이게 하는 키."""
    return (data.get("period_no"), data.get("start"), data.get("place"))


class ClassNoticeWindow(QWidget):
    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedWidth(NOTICE_W)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setObjectName("card")
        outer.addWidget(frame)
        v = QVBoxLayout(frame)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(6)
        head = QHBoxLayout()
        self.title = label("", "title")
        head.addWidget(self.title, 1)
        head.addWidget(button("닫기", "link", self.hide))
        v.addLayout(head)
        self.body = label("")
        self.body.setWordWrap(True)
        v.addWidget(self.body)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_notice(self, data: dict) -> None:
        title, body = notice_text(data)
        self.title.setText(title)
        self.body.setText(body)
        self.adjustSize()
        self._timer.start(AUTO_HIDE_MS)
