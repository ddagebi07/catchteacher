"""서버 REST 호출(PLAN 5장). Bearer 토큰, 오류는 서버의 한국어 메시지를 그대로 쓴다.

토큰과 코드는 URL 쿼리·로그에 넣지 않는다(CLAUDE.md).
"""

from __future__ import annotations

import platform
from dataclasses import dataclass
from typing import Any

import httpx

from catchteacher_agent import VERSION

TIMEOUT = httpx.Timeout(10.0, connect=5.0)
USER_AGENT = f"CatchTeacher-Agent/{VERSION} (Windows; {platform.release()})"


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, extra: dict | None = None) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.extra = extra or {}  # 예: 이름이 겹칠 때 {"choices": [...]}

    @property
    def unauthorized(self) -> bool:
        return self.status == 401


def normalize_server(url: str) -> str:
    url = url.strip().rstrip("/")
    if url and "://" not in url:
        url = "https://" + url
    return url


def _raise_for(resp: httpx.Response) -> None:
    if resp.is_success:
        return
    try:
        err = resp.json().get("error", {})
        code, message = err.get("code", "error"), err.get("message") or "요청이 실패했습니다."
        extra = {k: v for k, v in err.items() if k not in ("code", "message", "retry_after")}
    except ValueError:
        code, message, extra = "error", f"잠시 문제가 생겼어요. 잠시 후 다시 시도해 주세요. ({resp.status_code})", {}
    raise ApiError(resp.status_code, code, message, extra)


def _network_error(e: httpx.HTTPError) -> ApiError:
    return ApiError(0, "network", "지금은 연결이 어려워요. 인터넷을 확인하고 잠시만 기다린 뒤 다시 눌러 주세요.")


@dataclass(frozen=True)
class PairResult:
    device_kind: str
    token: str


class ApiClient:
    def __init__(self, server_url: str, token: str | None = None, transport: httpx.BaseTransport | None = None) -> None:
        self.server_url = normalize_server(server_url)
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._http = httpx.Client(base_url=self.server_url + "/api", headers=headers, timeout=TIMEOUT, transport=transport)

    def close(self) -> None:
        self._http.close()

    def _req(self, method: str, path: str, json: Any = None) -> Any:
        try:
            resp = self._http.request(method, path, json=json)
        except httpx.HTTPError as e:
            raise _network_error(e) from None
        _raise_for(resp)
        return resp.json() if resp.content else None  # 204는 본문이 없다

    # ── 등록 ─────────────────────────────────
    def pair(self, code: str, label: str) -> PairResult:
        code = "".join(code.split()).upper()
        out = self._req("POST", "/devices/pair", {"code": code, "label": label[:100], "client": "agent"})
        if out.get("device_kind") != "teacher_agent" or not out.get("token"):
            raise ApiError(400, "wrong_code", "선생님 PC용 코드가 아니에요. 관리자에게 '선생님 PC용 코드'를 다시 받아 주세요.")
        return PairResult(out["device_kind"], out["token"])

    def pair_by_name(self, name: str, school_code: str, label: str, teacher_id: int | None = None) -> PairResult:
        """이름과 학교 등록 코드로 등록(사용자 승인 2026-12-29). 이름이 겹치면 ApiError(code=ambiguous_name, extra['choices'])."""
        body: dict = {"name": name.strip(), "school_code": "".join(school_code.split()).upper(), "label": label[:100]}
        if teacher_id is not None:
            body["teacher_id"] = teacher_id
        out = self._req("POST", "/devices/pair-by-name", body)
        if out.get("device_kind") != "teacher_agent" or not out.get("token"):
            raise ApiError(400, "wrong_code", "등록하지 못했어요. 이름을 다시 확인해 주세요.")
        return PairResult(out["device_kind"], out["token"])

    def me(self) -> dict:
        return self._req("GET", "/me")

    def snapshot(self) -> dict:
        return self._req("GET", "/snapshot")

    # ── 교사 설정 ────────────────────────────
    def put_presence(self, status: str) -> dict:
        return self._req("PUT", "/teacher/presence", {"status": status})

    def put_call_mode(self, mode: str) -> dict:
        return self._req("PUT", "/teacher/call-mode", {"mode": mode})

    def waitlist(self) -> list[dict]:
        return self._req("GET", "/teacher/waitlist")

    def waitlist_done(self, entry_id: int) -> None:
        self._req("POST", f"/teacher/waitlist/{entry_id}/done")

    def put_note(self, text: str) -> dict:
        return self._req("PUT", "/teacher/note", {"text": text})

    def respond(self, call_id: str, action: str, minutes: int | None = None) -> dict:
        body: dict = {"action": action}
        if action == "later" and minutes is not None:
            body["minutes"] = int(minutes)  # "N분 뒤 나가기". 서버가 받는 필드(없으면 5분)
        return self._req("POST", f"/calls/{call_id}/respond", body)
