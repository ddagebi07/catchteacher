"""점심시간 호출 허용 확인 창(사용자 지시 2026-12-01). 서버가 점심에 PC 사용 5분을 보고 보낸 `lunch.ask`를 보여 준다.

"허용"은 재실로 바꾸는 것이고(점심이 끝날 때까지), "아니요"는 부재를 유지한다. 둘 다 이번 점심에는 다시 묻지 않는다(서버가 점심마다 한 번만 보낸다).
창은 점심이 끝나면(until) 스스로 닫힌다. 판정과 시각은 서버가 정한다.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from catchteacher_agent.ui.widgets import button, label

ASK_W = 320
MAX_SHOW_MS = 50 * 60_000  # 점심은 길어야 한 시간 안쪽. until을 읽지 못해도 이만큼만 둔다


def ask_text(data: dict) -> tuple[str, str]:
    until = str(data.get("until") or "").strip()
    body = "점심시간에 컴퓨터를 쓰고 계시네요. 허용하면 재실로 바뀌어 학생이 호출할 수 있어요."
    if until:
        body += f" ({until}까지)"
    return "학생 호출을 허용하시겠어요?", body


def show_ms(data: dict, now: datetime) -> int:
    """until(HH:MM)까지 남은 시간. 읽을 수 없거나 이미 지났으면 최대치/0."""
    try:
        h, m = str(data.get("until", "")).split(":")
        end = now.replace(hour=int(h), minute=int(m), second=0, microsecond=0)
    except ValueError:
        return MAX_SHOW_MS
    return max(0, min(MAX_SHOW_MS, int((end - now).total_seconds() * 1000)))


class LunchAskWindow(QWidget):
    def __init__(self, on_answer: Callable[[bool], None]) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedWidth(ASK_W)
        self._on_answer = on_answer
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setObjectName("card")
        outer.addWidget(frame)
        v = QVBoxLayout(frame)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(8)
        self.title = label("", "title")
        v.addWidget(self.title)
        self.body = label("")
        self.body.setWordWrap(True)
        v.addWidget(self.body)
        row = QHBoxLayout()
        self.no_btn = button("아니요", None, lambda: self._answer(False))
        self.yes_btn = button("허용", "primary", lambda: self._answer(True))
        row.addWidget(self.no_btn, 1)
        row.addWidget(self.yes_btn, 1)
        v.addLayout(row)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_ask(self, data: dict, now: datetime) -> None:
        title, body = ask_text(data)
        self.title.setText(title)
        self.body.setText(body)
        self.setFixedHeight(self.layout().heightForWidth(ASK_W))  # 줄바꿈하는 본문이 잘리지 않게
        self._timer.start(show_ms(data, now))

    def _answer(self, allow: bool) -> None:
        self._timer.stop()
        self.hide()
        self._on_answer(allow)
