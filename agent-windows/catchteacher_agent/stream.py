"""SSE 수신(PLAN 5.1). 연결 직후 snapshot, 이후 변경 이벤트. 45초 동안 아무것도 없으면 다시 연결한다.

재연결 간격 1, 2, 4, 8, 16, 30초. 401이면 토큰이 폐기된 것이므로 멈추고 알린다(다시 등록).
네트워크는 별도 스레드에서 하고, 결과는 Qt 시그널로 화면 스레드에 넘긴다.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

import httpx
from PySide6.QtCore import QObject, Signal

from catchteacher_agent.client import USER_AGENT, normalize_server

log = logging.getLogger("catchteacher")

IDLE_TIMEOUT_S = 45
BACKOFF_S = (1, 2, 4, 8, 16, 30)


@dataclass(frozen=True)
class SseEvent:
    event: str
    data: dict


def parse_sse(lines: Iterable[str]) -> Iterator[SseEvent]:
    """text/event-stream 줄 → 이벤트. 주석(:keepalive)은 건너뛴다. data가 JSON이 아니면 버린다."""
    event, data = "message", []
    for raw in lines:
        line = raw.rstrip("\r")
        if line == "":
            if data:
                try:
                    yield SseEvent(event, json.loads("\n".join(data)))
                except ValueError:
                    log.warning("SSE 데이터 해석 실패(%s)", event)
            event, data = "message", []
            continue
        if line.startswith(":"):
            continue
        field, _, value = line.partition(":")
        value = value[1:] if value.startswith(" ") else value
        if field == "event":
            event = value
        elif field == "data":
            data.append(value)


def backoff(attempt: int) -> int:
    return BACKOFF_S[min(attempt, len(BACKOFF_S) - 1)]


class StreamWorker(QObject):
    event = Signal(str, dict)
    connected = Signal(bool)
    unauthorized = Signal()

    def __init__(self, server_url: str, token: str, transport: httpx.BaseTransport | None = None) -> None:
        super().__init__()
        self._url = normalize_server(server_url) + "/api/stream"
        self._headers = {"Authorization": f"Bearer {token}", "Accept": "text/event-stream", "User-Agent": USER_AGENT}
        self._transport = transport
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="sse", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        attempt = 0
        timeout = httpx.Timeout(10.0, read=IDLE_TIMEOUT_S)
        with httpx.Client(timeout=timeout, transport=self._transport) as http:
            while not self._stop.is_set():
                got_any = False
                try:
                    with http.stream("GET", self._url, headers=self._headers) as resp:
                        if resp.status_code == 401:
                            self.connected.emit(False)
                            self.unauthorized.emit()
                            return
                        resp.raise_for_status()
                        for ev in parse_sse(resp.iter_lines()):
                            if self._stop.is_set():
                                return
                            if not got_any:
                                got_any, attempt = True, 0
                                self.connected.emit(True)
                            self.event.emit(ev.event, ev.data)
                except httpx.HTTPError as e:
                    log.info("SSE 끊김: %s", type(e).__name__)
                self.connected.emit(False)
                wait = backoff(attempt)
                attempt += 1
                if self._stop.wait(wait):
                    return
