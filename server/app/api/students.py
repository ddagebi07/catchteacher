"""학생 기기 등록. PLAN 4.2."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.auth import (
    STUDENT_KINDS,
    Auth,
    clear_device_cookie,
    client_ip,
    ip_allowed,
    optional_auth,
    require,
    require_site_origin,
    set_device_cookie,
)
from app.config import Settings, get_settings
from app.db import get_session
from app.errors import ApiError
from app.schemas import MeOut, Ok, StudentRegisterIn
from app.services import devices as device_service
from app.services import tenancy
from app.services.ratelimit import limiter

router = APIRouter(prefix="/students", tags=["학생"])


@router.post("/register", response_model=MeOut, summary="학번 5자리로 이 기기 등록")
def register(
    body: StudentRegisterIn,
    request: Request,
    response: Response,
    current: Auth | None = Depends(optional_auth),
    db: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MeOut:
    require_site_origin(request, settings)
    ip = client_ip(request, settings)
    if not ip_allowed(ip, settings.STUDENT_ALLOWED_CIDRS):
        raise ApiError(403, "network_not_allowed", "학교 네트워크에서만 등록할 수 있습니다.")
    wait = limiter.check_and_hit(
        "student_register", ip, settings.RL_STUDENT_REGISTER_PER_IP, settings.RL_STUDENT_REGISTER_WINDOW_S
    )
    if wait is not None:
        raise ApiError(429, "rate_limited", "시도가 너무 많습니다. 잠시 뒤 다시 해 주세요.", wait)
    replace = current.device if current is not None and current.kind == "student_web" else None
    school_id = tenancy.pick_school(db, body.school_id)
    issued = device_service.register_student_device(db, settings, body.student_id, body.shared, replace, school_id)
    max_age = None if body.shared else settings.DEVICE_COOKIE_DAYS * 86400
    set_device_cookie(response, issued.token, max_age)
    d = issued.device
    return MeOut(
        device_kind="student_web", label=d.label, shared=d.shared, expires_at=d.expires_at,
        student_id=d.student_id,
    )


@router.post("/unregister", response_model=Ok, summary="이 기기 등록 해제")
def unregister(
    response: Response,
    auth: Auth = Depends(require(*STUDENT_KINDS)),
    db: Session = Depends(get_session),
) -> Ok:
    device_service.revoke_device(db, auth.device, "student_unregister", auth.device.id)
    clear_device_cookie(response)
    return Ok()
