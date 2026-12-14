"""SSE 구독자와 이벤트 발송(PLAN 5.1). 프로세스 메모리에 있으므로 uvicorn 워커는 1개여야 한다.

라우트(동기 함수, 스레드 풀)에서 publish()를 부르면, 각 구독자의 이벤트 루프로 안전하게 넘긴다.
구독자별 큐 크기를 제한하고, 넘치면 그 연결을 끊는다(클라이언트가 재연결해 snapshot을 다시 받는다).
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

QUEUE_MAX = 100
CLOSE = object()  # 큐에 넣으면 연결을 끊는다


@dataclass(eq=False)
class Subscriber:
    device_id: int
    kind: str
    teacher_id: int | None
    office_id: int | None
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(QUEUE_MAX))
    closed: bool = False
    classroom_id: int | None = None  # 학급 전자칠판(kind='classroom')
    student_id: str | None = None  # 학생 개인 기기(student_web)
    school_id: int = 0  # 기기의 학교(T1). 0이면 학교별 이벤트를 받지 않는다.


Target = Callable[[Subscriber], bool]


class Broker:
    def __init__(self) -> None:
        self._subs: set[Subscriber] = set()
        self._lock = threading.Lock()

    def subscribe(self, sub: Subscriber) -> None:
        with self._lock:
            self._subs.add(sub)

    def unsubscribe(self, sub: Subscriber) -> None:
        with self._lock:
            self._subs.discard(sub)

    def subscribers(self) -> list[Subscriber]:
        with self._lock:
            return list(self._subs)

    def connected(self, pred: Target) -> bool:
        return any(pred(s) for s in self.subscribers() if not s.closed)

    def _put(self, sub: Subscriber, item: Any) -> None:
        if sub.closed:
            return
        try:
            sub.queue.put_nowait(item)
        except asyncio.QueueFull:
            sub.closed = True
            # 꽉 찬 큐를 비우고 종료 신호만 남긴다.
            while not sub.queue.empty():
                sub.queue.get_nowait()
            sub.queue.put_nowait(CLOSE)

    def publish(self, event: str, data: dict[str, Any], target: Target) -> int:
        n = 0
        for sub in self.subscribers():
            if sub.closed or not target(sub):
                continue
            n += 1
            try:
                sub.loop.call_soon_threadsafe(self._put, sub, (event, data))
            except RuntimeError:  # 루프가 이미 닫힘
                sub.closed = True
        return n

    def close_device(self, device_id: int) -> None:
        """폐기된 기기의 연결을 끊는다(PLAN 13: 폐기 기기의 SSE 즉시 종료)."""
        for sub in self.subscribers():
            if sub.device_id == device_id:
                try:
                    sub.loop.call_soon_threadsafe(self._put, sub, CLOSE)
                except RuntimeError:
                    pass


broker = Broker()


# ── 대상 선택 ──────────────────────────────────────
DISPLAY = {"office_monitor", "board"}
TEACHER = {"teacher_agent", "teacher_web", "teacher_app"}


def school(school_id: int) -> Target:
    """그 학교의 모든 화면(T1). 학교 사이에는 이벤트가 오가지 않는다."""
    return lambda s: s.school_id == school_id


def teacher_devices(teacher_id: int) -> Target:
    return lambda s: s.kind in TEACHER and s.teacher_id == teacher_id


def teacher_agents(teacher_id: int) -> Target:
    """교사 PC 트레이 앱만(알림 1단계)."""
    return lambda s: s.kind == "teacher_agent" and s.teacher_id == teacher_id


def office_displays(office_id: int) -> Target:
    return lambda s: s.kind in DISPLAY and s.office_id == office_id


def device(device_id: int) -> Target:
    return lambda s: s.device_id == device_id


def any_of(*targets: Target) -> Target:
    return lambda s: any(t(s) for t in targets)


# ── 학급 전자칠판(docs/EBOARD_PLAN.md) ─────────────────
STAFF = TEACHER | {"admin"}


def classroom_boards(classroom_id: int) -> Target:
    return lambda s: s.kind == "classroom" and s.classroom_id == classroom_id


def all_classroom_boards(school_id: int) -> Target:
    return lambda s: s.kind == "classroom" and s.school_id == school_id


def student_devices(school_id: int, student_id: str) -> Target:
    """학생 개인 기기(학생 호출 1단계). 학번은 학교 안에서만 유일하다."""
    return lambda s: s.kind == "student_web" and s.school_id == school_id and s.student_id == student_id


def staff(school_id: int) -> Target:
    """교직원 화면(교사 기기·관리자). 칠판 상태 목록 갱신용."""
    return lambda s: s.kind in STAFF and s.school_id == school_id
