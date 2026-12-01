"""기기 인증과 권한 의존성. PLAN 4.1.

- 웹: `__Host-device` 쿠키. 트레이·모니터·교사 앱: `Authorization: Bearer`.
- 쿠키 인증의 POST/PUT/DELETE는 Origin이 https://DOMAIN 인지 검사한다.
- 모든 객체 접근은 "이 토큰의 주인이 당사자인가"를 각 라우트에서 다시 검사한다.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from fastapi import Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.config import Settings, get_settings
from app.db import get_session
from app.errors import ApiError
from app.models import Device, School, Teacher
from app.security import hash_secret

COOKIE_NAME = "__Host-device"
DEV_COOKIE_NAME = "tc_device"  # DEV_INSECURE_HTTP 전용(HTTP에서는 __Host- 쿠키를 쓸 수 없다)


def cookie_name(settings: Settings | None = None) -> str:
    s = settings or get_settings()
    return DEV_COOKIE_NAME if s.DEV_INSECURE_HTTP else COOKIE_NAME
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
LAST_SEEN_UPDATE_S = 60

TEACHER_KINDS = ("teacher_agent", "teacher_web", "teacher_app")
STUDENT_KINDS = ("student_web",)
KIOSK_KINDS = ("kiosk",)
DISPLAY_KINDS = ("office_monitor", "board")
ADMIN_KINDS = ("admin",)
CLASSROOM_KINDS = ("classroom",)  # 학급 전자칠판(docs/EBOARD_PLAN.md)
STAFF_KINDS = TEACHER_KINDS + ADMIN_KINDS  # 교직원 화면(학생 호출·공지·칠판 목록). 모든 선생님(사용자 답 2026-12-01)
ALL_KINDS = TEACHER_KINDS + STUDENT_KINDS + KIOSK_KINDS + DISPLAY_KINDS + ADMIN_KINDS + CLASSROOM_KINDS


@dataclass
class Auth:
    device: Device
    via: Literal["cookie", "bearer"]

    @property
    def kind(self) -> str:
        return self.device.kind

    @property
    def school_id(self) -> int:
        """이 기기의 학교(T1). 모든 조회·변경은 이 학교 안에서만 한다."""
        return self.device.school_id


def client_ip(request: Request, settings: Settings) -> str:
    """Caddy(신뢰 프록시)를 거친 경우에만 X-Forwarded-For의 마지막 값을 쓴다."""
    peer = request.client.host if request.client else ""
    if peer in settings.TRUSTED_PROXIES:
        xff = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[-1].strip()
    return peer


def ip_allowed(ip: str, cidrs: list[str]) -> bool:
    if not cidrs:
        return True
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in ipaddress.ip_network(c, strict=False) for c in cidrs)


def require_site_origin(request: Request, settings: Settings) -> None:
    """쿠키를 쓰거나 받는 쓰기 요청: Origin이 https://DOMAIN 이어야 한다."""
    if request.headers.get("origin") != settings.site_origin:
        raise ApiError(403, "bad_origin", "허용되지 않은 출처의 요청입니다.")


def reject_foreign_origin(request: Request, settings: Settings) -> None:
    """토큰을 받는 요청: Origin이 있으면 사이트나 교사 앱 출처여야 한다(없으면 브라우저 밖 클라이언트)."""
    origin = request.headers.get("origin")
    if origin is not None and origin not in {settings.site_origin, *settings.APP_ORIGINS}:
        raise ApiError(403, "bad_origin", "허용되지 않은 출처의 요청입니다.")


def _token_from_request(request: Request, settings: Settings) -> tuple[str, Literal["cookie", "bearer"]] | None:
    authz = request.headers.get("authorization")
    if authz:
        scheme, _, value = authz.partition(" ")
        if scheme.lower() == "bearer" and value.strip():
            return value.strip(), "bearer"
        return None
    cookie = request.cookies.get(cookie_name(settings))
    if cookie:
        return cookie, "cookie"
    return None


def lookup_device(db: Session, token: str) -> Device | None:
    now = clock.now()
    dev = db.scalar(select(Device).where(Device.token_hash == hash_secret(token)))
    if dev is None or dev.revoked_at is not None:
        return None
    if dev.expires_at is not None and dev.expires_at <= now:
        return None
    school = db.get(School, dev.school_id)
    if school is None or not school.active:  # 서버 운영자가 끈 학교의 기기(T1)
        return None
    return dev


def optional_auth(
    request: Request,
    db: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Auth | None:
    found = _token_from_request(request, settings)
    if found is None:
        return None
    token, via = found
    dev = lookup_device(db, token)
    if dev is None:
        return None
    if via == "cookie" and request.method in WRITE_METHODS:
        require_site_origin(request, settings)
    now = clock.now()
    if dev.last_seen_at is None or now - dev.last_seen_at >= timedelta(seconds=LAST_SEEN_UPDATE_S):
        dev.last_seen_at = now
    return Auth(device=dev, via=via)


def require(*kinds: str) -> Callable[..., Auth]:
    """지정한 종류의 기기만 허용하는 의존성."""
    allowed = set(kinds or ALL_KINDS)

    def dep(auth: Auth | None = Depends(optional_auth)) -> Auth:
        if auth is None:
            raise ApiError(401, "unauthorized", "등록된 기기가 아닙니다. 다시 등록해 주세요.")
        if auth.kind not in allowed:
            raise ApiError(403, "forbidden", "이 기기에서는 할 수 없는 작업입니다.")
        return auth

    return dep


# 관리자 권한을 받은 선생님이 관리 화면을 쓸 수 있는 기기(트레이 프로그램은 제외).
ADMIN_TEACHER_KINDS = ("teacher_web", "teacher_app")


def can_admin(db: Session, device: Device) -> bool:
    """관리자 기기이거나, 관리자 권한을 받은 활성 선생님의 웹·앱 기기."""
    if device.kind in ADMIN_KINDS:
        return True
    if device.kind in ADMIN_TEACHER_KINDS and device.teacher_id is not None:
        t = db.get(Teacher, device.teacher_id)
        return bool(t and t.active and t.is_admin and t.school_id == device.school_id)
    return False


def require_operator() -> Callable[..., Auth]:
    """서버 운영자 기기(학교 추가). 관리자 기기 중 서버에서 `teachercall operator`로 정한 것만."""

    def dep(auth: Auth | None = Depends(optional_auth)) -> Auth:
        if auth is None:
            raise ApiError(401, "unauthorized", "등록된 기기가 아닙니다. 다시 등록해 주세요.")
        if auth.kind not in ADMIN_KINDS or not auth.device.operator:
            raise ApiError(403, "forbidden", "서버 운영자 기기만 할 수 있습니다.")
        return auth

    return dep


def require_admin() -> Callable[..., Auth]:
    """관리 화면 API의 의존성. 권한은 요청마다 DB에서 다시 확인한다(권한을 빼면 바로 막힘)."""

    def dep(auth: Auth | None = Depends(optional_auth), db: Session = Depends(get_session)) -> Auth:
        if auth is None:
            raise ApiError(401, "unauthorized", "등록된 기기가 아닙니다. 다시 등록해 주세요.")
        if not can_admin(db, auth.device):
            raise ApiError(403, "forbidden", "관리자 권한이 없습니다.")
        return auth

    return dep


def set_device_cookie(response: Response, token: str, max_age: int | None) -> None:
    """max_age=None이면 세션 쿠키(공용 컴퓨터)."""
    s = get_settings()
    response.set_cookie(
        cookie_name(s),
        token,
        max_age=max_age,
        path="/",
        secure=not s.DEV_INSECURE_HTTP,
        httponly=True,
        samesite="lax",
    )


def clear_device_cookie(response: Response) -> None:
    s = get_settings()
    response.delete_cookie(cookie_name(s), path="/", secure=not s.DEV_INSECURE_HTTP, httponly=True, samesite="lax")


def not_implemented(milestone: str) -> ApiError:
    return ApiError(501, "not_implemented", f"아직 구현하지 않은 기능입니다({milestone}).")
