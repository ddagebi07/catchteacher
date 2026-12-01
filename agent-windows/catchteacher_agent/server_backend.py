"""서버 연결 백엔드(T2). DemoBackend와 같은 모양(state, changed, alert, closed, busy, set_mode, …).

- 상태는 서버 snapshot과 SSE 이벤트로만 바뀐다. 버튼은 요청만 보내고, 서버 응답(PresenceOut)으로 화면을 바꾼다(PLAN 3.1.1).
- 요청은 작업 스레드 하나에서 차례로 보낸다(화면이 멈추지 않게).
- 서버가 알림 1단계로 call.alert를 보내면 PC 알림을 낸다(2026-12-01 사용자 지시: PC → 휴대폰 → 교무실 화면).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from PySide6.QtCore import QObject, Signal

from catchteacher_agent.client import ApiClient, ApiError
from catchteacher_agent.state import (
    ViewState,
    apply_call,
    apply_teacher,
    apply_waitlist,
    call_from_dict,
    from_snapshot,
    mask_student,
)
from catchteacher_agent.stream import StreamWorker

log = logging.getLogger("catchteacher")


def mode_requests(mode: str, st: ViewState) -> list[tuple[str, str]]:
    """팝업 버튼 → 보낼 요청 목록 [(종류, 값)]. 판정은 서버가 하고 여기서는 요청만 고른다."""
    if mode == "present":
        reqs = [("presence", "PRESENT")]
        if st.call_mode == "DND":
            reqs.append(("call_mode", "FREE"))
        return reqs
    if mode == "dnd":
        reqs = [("call_mode", "DND")]
        if st.status == "AWAY":
            reqs.insert(0, ("presence", "PRESENT"))
        return reqs
    if mode == "away":
        return [("presence", "AWAY")]
    if mode == "auto":
        return [("presence", "AUTO"), ("call_mode", "SCHEDULE")]
    raise ValueError(mode)


class ServerBackend(QObject):
    changed = Signal(object)
    alert = Signal(object)
    closed = Signal(str)
    class_notice = Signal(dict)  # 서버가 보낸 다음 교시 수업 알림
    lunch_ask = Signal(dict)  # 점심에 PC를 5분 쓰면 서버가 보내는 호출 허용 확인
    busy = Signal(bool)
    error = Signal(str)
    unauthorized = Signal()
    _done = Signal(object, object)  # (적용 함수, 오류) → 화면 스레드에서 처리

    is_demo = False

    def __init__(self, server_url: str, token: str, teacher_name: str = "") -> None:
        super().__init__()
        self.server_url = server_url
        self.teacher_name = teacher_name
        self.teacher_id: int | None = None
        self.state = ViewState(connected=False)
        self.api = ApiClient(server_url, token)
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="api")
        self._done.connect(self._on_done)
        self.stream = StreamWorker(server_url, token)
        self.stream.event.connect(self._on_event)
        self.stream.connected.connect(self._on_connected)
        self.stream.unauthorized.connect(self.unauthorized)

    def start(self) -> None:
        self.stream.start()

    def stop(self) -> None:
        self.stream.stop()
        self._pool.shutdown(wait=False, cancel_futures=True)
        self.api.close()

    # ── 서버 이벤트 ──────────────────────────
    def _emit(self, st: ViewState) -> None:
        self.state = st
        self.changed.emit(st)

    def _on_connected(self, ok: bool) -> None:
        if not ok and self.state.connected:
            log.info("서버 연결 끊김")
            self._emit(replace(self.state, connected=False))

    def _on_event(self, name: str, data: dict) -> None:
        if name == "snapshot":
            t = data.get("teacher")
            if t:
                self.teacher_id = t["id"]
                self.teacher_name = t["name"]
            log.info("서버 연결(snapshot)")
            self._emit(from_snapshot(self.state, data))
        elif name == "presence.changed":
            if data.get("id") == self.teacher_id:
                self._emit(apply_teacher(self.state, data))
        elif name == "call.created":
            self._emit(apply_call(self.state, data))  # 목록만(소리 없음)
        elif name == "call.alert":
            # 서버 알림 1단계(PLAN 3.3: PC → 휴대폰 → 교무실 화면). 소리·알림 창은 여기서만.
            self._emit(apply_call(self.state, data))
            call = call_from_dict(data)
            if call.is_pending:
                log.info("호출 알림 %s %s", mask_student(call.student_id), call.category)
                self.alert.emit(call)
        elif name == "waitlist.changed":
            if data.get("teacher_id") == self.teacher_id:
                self.refresh_waitlist()  # 번호는 이벤트에 없다. 서버에서 다시 읽는다
        elif name == "class.upcoming":
            if data.get("teacher_id") == self.teacher_id:
                log.info("수업 알림 %s교시", data.get("period_no"))
                self.class_notice.emit(data)
        elif name == "lunch.ask":
            if data.get("teacher_id") == self.teacher_id:
                log.info("점심 호출 허용 확인")
                self.lunch_ask.emit(data)
        elif name == "call.closed":
            self._emit(apply_call(self.state, data))
            self.closed.emit(data["id"])

    # ── 요청 ─────────────────────────────────
    def _submit(self, work: Callable[[], Callable[[ViewState], ViewState]], quiet: bool = False) -> None:
        if not quiet:
            self.busy.emit(True)

        def run() -> None:
            try:
                self._done.emit(work(), None)
            except ApiError as e:
                self._done.emit(None, e)
            except Exception as e:  # noqa: BLE001 (예상 못 한 오류도 화면에 알린다)
                log.exception("요청 실패")
                self._done.emit(None, ApiError(0, "error", f"알 수 없는 오류: {type(e).__name__}"))

        self._pool.submit(run)

    def _on_done(self, apply, err) -> None:  # noqa: ANN001
        self.busy.emit(False)
        if err is not None:
            if err.unauthorized:
                self.unauthorized.emit()
            else:
                self.error.emit(err.message)
            return
        if apply is not None:
            self._emit(apply(self.state))

    def set_mode(self, mode: str) -> None:
        reqs = mode_requests(mode, self.state)

        def work():  # noqa: ANN202
            out = None
            for kind, value in reqs:
                out = self.api.put_presence(value) if kind == "presence" else self.api.put_call_mode(value)
            return lambda st: apply_teacher(st, out)

        self._submit(work)

    def set_note(self, text: str) -> None:
        def work():  # noqa: ANN202
            out = self.api.put_note(text[:30])
            return lambda st: apply_teacher(st, out)

        self._submit(work)

    def respond(self, call_id: str, action: str, minutes: int | None = None) -> None:
        def work():  # noqa: ANN202
            out = self.api.respond(call_id, action, minutes)
            mode = None
            if action == "decline":
                # '어려움'을 고르면 상태도 방해금지로 바꾼다(사용자 지시 2026-12-01). 바꿔 달라는 요청만 보내고 판정은 서버가 한다.
                try:
                    mode = self.api.put_call_mode("DND")
                except ApiError:
                    log.warning("어려움 뒤 방해금지로 바꾸지 못함")

            def apply(st: ViewState) -> ViewState:
                st = apply_call(st, out)
                return apply_teacher(st, mode) if mode else st

            return apply

        self._submit(work)
        # 응답 성공 뒤 서버가 call.closed를 보내므로 알림 창은 그때 닫힌다.

    def refresh_waitlist(self) -> None:
        def work():  # noqa: ANN202
            rows = self.api.waitlist()
            return lambda st: apply_waitlist(st, rows)

        self._submit(work, quiet=True)

    def waitlist_done(self, entry_id: int) -> None:
        """연락함: 서버가 행과 전화번호를 지운다. 성공하면 목록에서 뺀다."""

        def work():  # noqa: ANN202
            self.api.waitlist_done(entry_id)
            return lambda st: replace(st, waitlist=tuple(w for w in st.waitlist if w.id != entry_id))

        self._submit(work)

    def set_seen(self, seen: frozenset[str]) -> None:
        self._emit(replace(self.state, seen_missed=seen))
