"""기기 등록, /me, 푸시 구독. PLAN 4.3, 5장."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.auth import (
    STUDENT_KINDS,
    Auth,
    can_admin,
    client_ip,
    not_implemented,
    reject_foreign_origin,
    require,
    require_site_origin,
    set_device_cookie,
)
from app.config import Settings, get_settings
from app.db import get_session
from app.errors import ApiError
from app.models import Classroom, Office, School, Teacher
from app.schemas import (
    FcmTokenIn,
    ClassroomRef,
    MeOut,
    OfficeRef,
    Ok,
    PairByNameIn,
    PairIn,
    PairOut,
    PublicKeyOut,
    SchoolRef,
    TeacherRef,
    WebPushSubscriptionIn,
    WebPushUnsubscribeIn,
)
from app.services import devices as device_service
from app.services import joincode
from app.services.ratelimit import limiter

router = APIRouter(tags=["기기"])


@router.post("/devices/pair", response_model=PairOut, summary="코드로 기기 등록")
def pair(
    body: PairIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> PairOut:
    if body.client == "web":
        require_site_origin(request, settings)
    else:
        reject_foreign_origin(request, settings)
    ip = client_ip(request, settings)
    wait = limiter.retry_after("pair_fail", ip, settings.RL_PAIR_FAIL_PER_IP, settings.RL_PAIR_FAIL_WINDOW_S)
    if wait is not None:
        raise ApiError(429, "rate_limited", "시도가 너무 많습니다. 잠시 뒤 다시 해 주세요.", wait)
    issued = device_service.redeem_pair_code(db, body.code, body.client, body.label)
    if issued is None:
        limiter.hit("pair_fail", ip)
        raise ApiError(400, "invalid_code", "코드가 맞지 않거나 만료되었습니다.")
    # 응답을 보내기 전에 커밋한다. get_session의 커밋은 응답이 나간 뒤라서, 받은 토큰으로 바로 /me를 부르면
    # 아직 없는 기기로 보여 401이 날 수 있었다(CI에서 가끔 재현).
    db.commit()
    if body.client == "web":
        set_device_cookie(response, issued.token, settings.DEVICE_COOKIE_DAYS * 86400)
        return PairOut(device_kind=issued.device.kind)  # type: ignore[arg-type]
    return PairOut(device_kind=issued.device.kind, token=issued.token)  # type: ignore[arg-type]


@router.post("/devices/pair-by-name", response_model=PairOut, summary="학교 등록 코드와 선생님 이름으로 기기 등록(PC 앱·휴대폰 웹·교사 앱)")
def pair_by_name(
    body: PairByNameIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> PairOut:
    """관리자가 연 학교 등록 코드가 있어야 이름으로 등록한다(사용자 승인 2026-12-29). 틀린 코드는 코드 등록과 같은 속도 제한을 쓴다."""
    if body.client == "web":
        require_site_origin(request, settings)
    else:
        reject_foreign_origin(request, settings)
    ip = client_ip(request, settings)
    wait = limiter.retry_after("pair_fail", ip, settings.RL_PAIR_FAIL_PER_IP, settings.RL_PAIR_FAIL_WINDOW_S)
    if wait is not None:
        raise ApiError(429, "rate_limited", "시도가 너무 많습니다. 잠시 뒤 다시 해 주세요.", wait)
    if not body.school_code.strip():
        raise ApiError(403, "school_code_required", "학교 등록 코드도 넣어 주세요. 코드는 학교 관리자에게 받으세요.")
    school_id = joincode.school_for(db, body.school_code)
    if school_id is None:
        limiter.hit("pair_fail", ip)
        raise ApiError(400, "invalid_school_code", "학교 등록 코드가 맞지 않거나 끝났습니다. 관리자에게 새 코드를 받아 주세요.")
    wait = limiter.retry_after("pair_name", ip, settings.RL_PAIR_NAME_PER_IP, settings.RL_PAIR_FAIL_WINDOW_S)
    if wait is not None:
        raise ApiError(429, "rate_limited", "시도가 너무 많습니다. 잠시 뒤 다시 해 주세요.", wait)
    try:
        issued = device_service.pair_teacher_by_name(db, school_id, body.name, body.label, body.teacher_id, body.client)
    except ApiError as e:
        if e.code in ("unknown_teacher", "code_required"):
            limiter.hit("pair_name", ip)
        raise
    db.commit()
    if body.client == "web":
        set_device_cookie(response, issued.token, settings.DEVICE_COOKIE_DAYS * 86400)
        return PairOut(device_kind=issued.device.kind)  # type: ignore[arg-type]
    return PairOut(device_kind=issued.device.kind, token=issued.token)  # type: ignore[arg-type]


@router.get("/me", response_model=MeOut, summary="이 기기의 역할과 연결 대상")
def me(auth: Auth = Depends(require()), db: Session = Depends(get_session)) -> MeOut:
    d = auth.device
    out = MeOut(
        device_kind=d.kind,  # type: ignore[arg-type]
        label=d.label,
        shared=d.shared,
        expires_at=d.expires_at,
        student_id=d.student_id,
        can_admin=can_admin(db, d),
        operator=d.kind == "admin" and d.operator,
    )
    school = db.get(School, d.school_id)
    if school is not None:
        out.school = SchoolRef(id=school.id, name=school.name)
    if d.teacher_id is not None:
        t = db.get(Teacher, d.teacher_id)
        if t is not None:
            out.teacher = TeacherRef(id=t.id, name=t.name, office_id=t.office_id)
    office_id = d.office_id or (out.teacher.office_id if out.teacher else None)
    if office_id is not None:
        o = db.get(Office, office_id)
        if o is not None:
            out.office = OfficeRef(id=o.id, name=o.name)
    if d.classroom_id is not None:
        room = db.get(Classroom, d.classroom_id)
        if room is not None:
            out.classroom = ClassroomRef(id=room.id, grade=room.grade, class_no=room.class_no, label=room.label)
    return out


# ── 푸시 (M6, M7b) ─────────────────────────────────
@router.get("/push/public-key", response_model=PublicKeyOut, tags=["푸시"], summary="VAPID 공개키")
def push_public_key(_: Auth = Depends(require())) -> PublicKeyOut:
    raise not_implemented("M6")


@router.post("/push/subscriptions", response_model=Ok, tags=["푸시"], summary="웹푸시 구독 등록")
def push_subscribe(
    _body: WebPushSubscriptionIn, _: Auth = Depends(require("teacher_web", *STUDENT_KINDS))
) -> Ok:
    raise not_implemented("M6")


@router.delete("/push/subscriptions", response_model=Ok, tags=["푸시"], summary="웹푸시 구독 해제")
def push_unsubscribe(
    _body: WebPushUnsubscribeIn, _: Auth = Depends(require("teacher_web", *STUDENT_KINDS))
) -> Ok:
    raise not_implemented("M6")


@router.post("/push/fcm", response_model=Ok, tags=["푸시"], summary="FCM 토큰 등록")
def fcm_register(_body: FcmTokenIn, _: Auth = Depends(require("teacher_app"))) -> Ok:
    raise not_implemented("M7b")


@router.delete("/push/fcm", response_model=Ok, tags=["푸시"], summary="FCM 토큰 해제")
def fcm_unregister(_body: FcmTokenIn, _: Auth = Depends(require("teacher_app"))) -> Ok:
    raise not_implemented("M7b")

