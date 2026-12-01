"""T0 시험 모드 백엔드: 서버에 연결하지 않고 화면·아이콘·알림을 시험한다.

실제 판정은 서버가 한다. 여기서는 버튼에 따라 서버가 돌려줄 법한 값을 흉내 낼 뿐이며,
T2에서 같은 인터페이스(Backend)의 서버 연결 구현으로 바꾼다.
"""

from __future__ import annotations

import random
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QObject, QTimer, Signal

from catchteacher_agent.state import CallItem, ViewState, WaitItem

CALL_TTL = timedelta(seconds=60)  # 시험용으로 짧게(서버 기본값과 다름)
RESPONSE_DELAY_MS = 250  # 서버 응답을 기다리는 동안 버튼을 잠그는 모습을 보려고


def _now() -> datetime:
    return datetime.now(timezone.utc)


class DemoBackend(QObject):
    changed = Signal(object)  # ViewState
    alert = Signal(object)  # CallItem: PC 알림 1단계(PLAN 3.3)
    closed = Signal(str)  # call id
    class_notice = Signal(dict)  # 다음 교시 수업 알림(시험용)
    lunch_ask = Signal(dict)  # 점심 호출 허용 확인(시험용)
    busy = Signal(bool)

    is_demo = True

    def __init__(self) -> None:
        super().__init__()
        self.state = ViewState(connected=True, status="PRESENT", call_mode="FREE", callable=True)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._expire)
        self._timer.start(1000)

    # ── 요청(서버라면 HTTP) ─────────────────────
    def _later(self, fn) -> None:  # noqa: ANN001
        self.busy.emit(True)

        def run() -> None:
            fn()
            self.busy.emit(False)
            self.changed.emit(self.state)

        QTimer.singleShot(RESPONSE_DELAY_MS, run)

    def set_mode(self, mode: str) -> None:
        """mode: present / dnd / away / auto"""
        table = {
            "present": ("PRESENT", "FREE", True),
            "dnd": ("PRESENT", "DND", False),
            "away": ("AWAY", self.state.call_mode, False),
            "auto": ("PRESENT", "FREE", True),
        }
        status, call_mode, callable_ = table[mode]

        def apply() -> None:
            calls = self.state.calls
            if call_mode == "DND":  # 방해금지가 되는 순간 대기 호출은 UNAVAILABLE(PLAN 3.1.1)
                calls = tuple(replace(c, status="UNAVAILABLE") if c.is_pending else c for c in calls)
                for c in self.state.pending:
                    self.closed.emit(c.id)
            self.state = replace(self.state, status=status, call_mode=call_mode, callable=callable_, calls=calls)

        self._later(apply)

    def set_note(self, text: str) -> None:
        self._later(lambda: setattr(self, "state", replace(self.state, note=text[:30])))

    def respond(self, call_id: str, action: str, minutes: int | None = None) -> None:
        status = {"now": "ACCEPTED_NOW", "later": "ACCEPTED_LATER", "decline": "DECLINED"}[action]

        def apply() -> None:
            self.state = replace(
                self.state,
                calls=tuple(
                    replace(c, status=status, responded=True) if c.id == call_id and c.is_pending else c
                    for c in self.state.calls
                ),
            )
            if action == "decline":  # '어려움'을 고르면 방해금지로 바뀐다
                self.state = replace(self.state, call_mode="DND", callable=False)
            self.closed.emit(call_id)

        self._later(apply)

    def set_seen(self, seen: frozenset[str]) -> None:
        self.state = replace(self.state, seen_missed=seen)
        self.changed.emit(self.state)

    # ── 시험 도구 ─────────────────────────────
    def waitlist_done(self, entry_id: int) -> None:
        self.state = replace(self.state, waitlist=tuple(w for w in self.state.waitlist if w.id != entry_id))
        self.changed.emit(self.state)

    def refresh_waitlist(self) -> None:
        pass

    def create_test_waitlist(self) -> None:
        n = max((w.id for w in self.state.waitlist), default=0) + 1
        item = WaitItem(n, f"{random.randint(1, 3)}{random.randint(1, 9):02d}{random.randint(1, 30):02d}", "01012345678", _now())
        self.state = replace(self.state, waitlist=(*self.state.waitlist, item))
        self.changed.emit(self.state)

    def create_test_class_notice(self) -> None:
        self.class_notice.emit({"teacher_id": 1, "period_no": 4, "label": "2교시", "start": "10:00", "minutes": 3, "place": "2-3"})

    def create_test_lunch_ask(self) -> None:
        self.lunch_ask.emit({"teacher_id": 1, "until": "13:40"})

    def create_test_call(self) -> None:
        now = _now()
        call = CallItem(
            id=str(uuid.uuid4()),
            student_id=f"{random.randint(1, 3)}{random.randint(1, 9):02d}{random.randint(1, 30):02d}",
            category=random.choice(["question", "consult", "submit", "etc"]),
            status="PENDING",
            created_at=now,
            expires_at=now + CALL_TTL,
            auth_method=random.choice(["manual", "qr"]),
        )
        self.state = replace(self.state, calls=(*self.state.calls, call))
        self.changed.emit(self.state)
        self.alert.emit(call)

    def toggle_connection(self) -> None:
        self.state = replace(self.state, connected=not self.state.connected)
        self.changed.emit(self.state)

    def _expire(self) -> None:
        now = _now()
        expired = [c for c in self.state.pending if c.expires_at <= now]
        if not expired:
            return
        ids = {c.id for c in expired}
        self.state = replace(
            self.state, calls=tuple(replace(c, status="EXPIRED") if c.id in ids else c for c in self.state.calls)
        )
        for i in ids:
            self.closed.emit(i)
        self.changed.emit(self.state)
