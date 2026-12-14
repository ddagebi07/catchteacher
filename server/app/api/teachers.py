"""현황 조회와 교사 설정. PLAN 3.1, 3.1.1, 5장."""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import TEACHER_KINDS, Auth, not_implemented, require
from app.config import Settings, get_settings
from app.db import get_session
from app.errors import ApiError
from app import clock
from app.models import Call, Office, Presence, Teacher
from app.services import presence as presence_service
from app.schemas import (
    AvailabilityRuleIn,
    AvailabilityRuleOut,
    CallModeIn,
    CallOut,
    CallRuleCell,
    CallRuleItem,
    OfficeOut,
    Ok,
    PhoneCodeOut,
    NoteIn,
    PresenceIn,
    PresenceOut,
    SignalIn,
    SlotCloseIn,
    SlotCreateIn,
    SlotOut,
    TeacherSettingsIn,
    TeacherStatusOut,
)

router = APIRouter(tags=["현황"])
teacher_router = APIRouter(prefix="/teacher", tags=["교사"])


def callable_now(p: Presence | None, t: Teacher) -> bool:
    """PLAN 3.1: status == PRESENT and call_mode == FREE."""
    return p is not None and p.status == "PRESENT" and p.call_mode == "FREE"


@router.get("/offices", response_model=list[OfficeOut], summary="교무실 목록")
def offices(auth: Auth = Depends(require()), db: Session = Depends(get_session)) -> list[OfficeOut]:
    rows = db.scalars(select(Office).where(Office.school_id == auth.school_id, Office.active.is_(True))
                      .order_by(Office.name)).all()
    return [OfficeOut(id=o.id, name=o.name) for o in rows]


@router.get("/offices/{office_id}/teachers", response_model=list[TeacherStatusOut], summary="교무실의 교사 상태")
def office_teachers(
    office_id: int, auth: Auth = Depends(require()), db: Session = Depends(get_session)
) -> list[TeacherStatusOut]:
    office = db.get(Office, office_id)
    if office is None or not office.active or office.school_id != auth.school_id:
        raise ApiError(404, "not_found", "교무실을 찾을 수 없습니다.")
    rows = db.execute(
        select(Teacher, Presence)
        .outerjoin(Presence, Presence.teacher_id == Teacher.id)
        .where(Teacher.office_id == office_id, Teacher.active.is_(True))
        .order_by(Teacher.name)
    ).all()
    # 재실 판정(M2)이 아직 없으면 presence 행이 없다. 그때는 부재·Free로 보여 준다.
    lv = presence_service.live(db, auth.school_id, get_settings())
    return [
        TeacherStatusOut(
            id=t.id,
            name=t.name,
            status=p.status if p else "AWAY",  # type: ignore[arg-type]
            call_mode=p.call_mode if p else "FREE",  # type: ignore[arg-type]
            callable=callable_now(p, t),
            note=(p.note or "") if p else "",
            note_until=p.note_until if p else None,
            class_place=lv.places.get(t.id) if p and p.status == "IN_CLASS" else None,
            after_class=bool(p) and presence_service.shows_after_class(p.status, p.source, t.id in lv.after_class),
        )
        for t, p in rows
    ]


# ── 교사 전용 ──────────────────────────────────────
TEACHER = require(*TEACHER_KINDS)


@teacher_router.get("/calls", response_model=list[CallOut], summary="내 호출 목록(pending 또는 오늘 전체)")
def my_calls(
    status: str = Query("pending", pattern="^(pending|all)$"),
    auth: Auth = Depends(TEACHER),
    db: Session = Depends(get_session),
) -> list[CallOut]:
    from app.api.calls import call_out

    q = select(Call).where(Call.teacher_id == auth.device.teacher_id)
    if status == "pending":
        q = q.where(Call.status == "PENDING")
    else:
        q = q.where(Call.created_at >= clock.local_midnight_utc(clock.local_now().date()))
    rows = db.scalars(q.order_by(Call.created_at.desc())).all()
    return [call_out(c, with_student=True) for c in rows]


@teacher_router.post("/signal", response_model=Ok, summary="노트북 신호(30초마다, 잠금·절전 즉시)")
def signal(_body: SignalIn, _: Auth = Depends(require("teacher_agent"))) -> Ok:
    raise not_implemented("M2")


def _presence_out(
    teacher: Teacher, st: presence_service.State, manual_until: datetime | None = None
) -> PresenceOut:
    return PresenceOut(
        presence_expires_at=manual_until,
        status=st.status, source=st.source, call_mode=st.call_mode,  # type: ignore[arg-type]
        call_mode_source=st.call_mode_source, callable=st.callable_for(teacher),  # type: ignore[arg-type]
        note=st.note, note_until=st.note_until,
    )


def _my_teacher(auth: Auth, db: Session) -> Teacher:
    t = db.get(Teacher, auth.device.teacher_id)
    if t is None or not t.active:
        raise ApiError(403, "forbidden", "등록된 선생님 기기가 아닙니다.")
    return t


@teacher_router.get("/presence", response_model=PresenceOut, summary="내 현재 상태")
def get_presence(auth: Auth = Depends(TEACHER), db: Session = Depends(get_session)) -> PresenceOut:
    t = _my_teacher(auth, db)
    return _presence_out(t, presence_service.get(db, t.id), presence_service.override_until(db, t.id))


@teacher_router.put("/presence", response_model=PresenceOut, summary="재실 수동 전환")
def put_presence(
    body: PresenceIn,
    auth: Auth = Depends(TEACHER),
    db: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> PresenceOut:
    """PRESENT/AWAY는 다음 교시 경계까지 수동 전환, AUTO는 시간표대로(PLAN 3.1)."""
    t = _my_teacher(auth, db)
    st = presence_service.set_status(db, t, body.status, settings, auth.device.id)
    return _presence_out(t, st, presence_service.override_until(db, t.id))


@teacher_router.put("/call-mode", response_model=PresenceOut, summary="Free/방해 금지 즉시 전환")
def put_call_mode(body: CallModeIn, auth: Auth = Depends(TEACHER), db: Session = Depends(get_session)) -> PresenceOut:
    t = _my_teacher(auth, db)
    return _presence_out(t, presence_service.set_call_mode(db, t, body.mode))


@teacher_router.put("/note", response_model=PresenceOut, summary="상태 메시지(예: 회의 중, 13시 복귀)")
def put_note(body: NoteIn, auth: Auth = Depends(TEACHER), db: Session = Depends(get_session)) -> PresenceOut:
    t = _my_teacher(auth, db)
    until = body.until
    if until is not None:
        if until.tzinfo is None:
            raise ApiError(400, "invalid_request", "지울 시각에 시간대가 필요합니다.")
        now = clock.now()
        if not (now < until <= now + timedelta(hours=24)):
            raise ApiError(400, "invalid_until", "지울 시각은 지금부터 24시간 안이어야 합니다.")
    return _presence_out(t, presence_service.set_note(db, t, body.text, until))


@teacher_router.get("/call-rules", response_model=list[CallRuleCell], summary="주간 칸별 호출 설정")
def get_call_rules(_: Auth = Depends(TEACHER)) -> list[CallRuleCell]:
    raise not_implemented("M2")


@teacher_router.put("/call-rules", response_model=list[CallRuleCell], summary="주간 칸별 호출 설정 저장")
def put_call_rules(_body: list[CallRuleItem], _: Auth = Depends(TEACHER)) -> list[CallRuleCell]:
    raise not_implemented("M2")


@teacher_router.post("/phone-code", response_model=PhoneCodeOut, summary="휴대폰·시간표 화면용 1회용 코드(10분)")
def phone_code(_: Auth = Depends(require("teacher_agent"))) -> PhoneCodeOut:
    raise not_implemented("M5")


@teacher_router.put("/settings", response_model=Ok, summary="예약 자동 승인")
def put_settings(_body: TeacherSettingsIn, _: Auth = Depends(TEACHER)) -> Ok:
    raise not_implemented("M8")


@teacher_router.get("/availability", response_model=list[AvailabilityRuleOut], summary="예약 반복 규칙 목록")
def list_availability(_: Auth = Depends(TEACHER)) -> list[AvailabilityRuleOut]:
    raise not_implemented("M8")


@teacher_router.post("/availability", response_model=AvailabilityRuleOut, summary="예약 반복 규칙 추가(14일치 slot 생성)")
def add_availability(_body: AvailabilityRuleIn, _: Auth = Depends(TEACHER)) -> AvailabilityRuleOut:
    raise not_implemented("M8")


@teacher_router.delete("/availability/{rule_id}", response_model=Ok, summary="예약 반복 규칙 삭제")
def delete_availability(rule_id: int, _: Auth = Depends(TEACHER)) -> Ok:
    raise not_implemented("M8")


@teacher_router.post("/slots", response_model=SlotOut, summary="일회성 slot 추가")
def add_slot(_body: SlotCreateIn, _: Auth = Depends(TEACHER)) -> SlotOut:
    raise not_implemented("M8")


@teacher_router.post("/slots/{slot_id}/close", response_model=Ok, summary="slot 닫기(예약이 있으면 confirm 필요)")
def close_slot(slot_id: int, _body: SlotCloseIn, _: Auth = Depends(TEACHER)) -> Ok:
    raise not_implemented("M8")
