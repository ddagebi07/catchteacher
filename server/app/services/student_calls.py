"""교직원 → 학생 호출(docs/EBOARD_PLAN.md 4장).

단계: 1 학생 개인 기기 → 2 학급 전자칠판. 기존 교사 호출의 단계 알림(services/escalation.py)과 같은 규칙이다.
- 쓸 수 없는 단계는 skipped로 남기고 바로 다음 단계로 간다. 학생 앱·웹은 아직 없으므로 지금은 1단계가 늘 건너뛰어진다.
- 단계 상태는 DB(level, next_escalation_at)에만 두고, 조건부 UPDATE로 같은 단계를 두 번 보내지 않는다.
- 상태 전이는 UPDATE … WHERE status IN (…)의 변경 행 수로 판정한다. 먼저 도착한 요청만 성공하고 나머지는 409.

PENDING ─ 학생 '곧 갈게요' ─> COMING ─ 교사 '왔어요' ─> DONE
        ─ 교사 취소 ─> CANCELLED (COMING도)
        ─ 만료 ─> EXPIRED (COMING은 만료 때 DONE)
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, object_session

from app import clock
from app.config import Settings
from app.db import queue_event
from app.errors import ApiError
from app.models import CallPlace, Classroom, Device, Office, StudentCall, StudentCallDelivery, Teacher
from app.security import mask_student_id
from app.services import events, policy
from app.services.studentid import StudentNo

log = logging.getLogger(__name__)

LEVEL_STUDENT, LEVEL_BOARD = 1, 2
CHANNEL = {LEVEL_STUDENT: "student", LEVEL_BOARD: "board"}
OPEN = ("PENDING", "COMING")


def find_classroom(db: Session, school_id: int, no: StudentNo) -> Classroom:
    room = db.scalar(select(Classroom).where(
        Classroom.school_id == school_id, Classroom.grade == no.grade, Classroom.class_no == no.class_no))
    if room is None or not room.active:
        raise ApiError(404, "unknown_class", f"{no.grade}학년 {no.class_no}반 칠판이 등록되어 있지 않습니다.")
    return room


def to_dict(c: StudentCall, room: Classroom | None = None) -> dict:
    d = {
        "id": c.id,
        "student_id": c.student_id,
        "classroom_id": c.classroom_id,
        "number": c.number,
        "place_kind": c.place_kind,
        "place_id": c.place_id,
        "place_label": c.place_label,
        "teacher_id": c.teacher_id,
        "caller_name": c.caller_name,
        "status": c.status,
        "level": c.level,
        "created_at": c.created_at.isoformat(),
        "expires_at": c.expires_at.isoformat(),
        "responded_at": c.responded_at.isoformat() if c.responded_at else None,
        "responded_via": c.responded_via,
        "closed_at": c.closed_at.isoformat() if c.closed_at else None,
    }
    if room is not None:
        d["grade"], d["class_no"], d["class_label"] = room.grade, room.class_no, room.label
    return d


def resolve_place(
    db: Session, school_id: int, place_id: int | None, caller: Teacher | None
) -> tuple[str, str, int | None, int | None]:
    """→ (place_kind, 표시 이름, office_id, place_id). place_id가 없으면 부르는 교사의 교무실 자리(교사별)."""
    if place_id is not None:
        p = db.get(CallPlace, place_id)
        if p is None or not p.active or p.school_id != school_id:
            raise ApiError(400, "wrong_place", "호출 장소를 다시 고르세요.")
        return "place", p.name, None, p.id
    if caller is None:
        raise ApiError(400, "office_needs_teacher", "교무실 호출은 선생님 기기에서 보낼 수 있습니다. 장소를 고르세요.")
    office = db.get(Office, caller.office_id)
    label = f"{office.name} {caller.name}T" if office else f"{caller.name}T"
    return "office", label, caller.office_id, None


def _school(c: StudentCall) -> int:
    """호출의 학교 = 학급의 학교(학번은 학교 안에서만 유일하다, T1)."""
    return object_session(c).get(Classroom, c.classroom_id).school_id  # type: ignore[union-attr]


def _targets(c: StudentCall) -> events.Target:
    """호출의 모든 변경을 받을 곳: 부른 교사의 기기, 보낸 기기, (칠판 단계에 왔으면) 학급 칠판, 학생 기기."""
    ts = [events.device(c.origin_device_id), events.student_devices(_school(c), c.student_id)]
    if c.teacher_id is not None:
        ts.append(events.teacher_devices(c.teacher_id))
    if c.level >= LEVEL_BOARD:
        ts.append(events.classroom_boards(c.classroom_id))
    return events.any_of(*ts)


def _available(level: int, c: StudentCall) -> tuple[bool, str]:
    if level == LEVEL_STUDENT:
        ok = events.broker.connected(events.student_devices(_school(c), c.student_id))
        return ok, "" if ok else "학생 기기 접속 없음"
    ok = events.broker.connected(events.classroom_boards(c.classroom_id))
    return ok, "" if ok else "칠판 접속 없음"


def advance(db: Session, settings: Settings, c: StudentCall, start: int, now: datetime) -> bool:
    """start 단계부터 쓸 수 있는 첫 단계에 알린다. 칠판 단계는 접속이 없어도 level을 올려 둔다
    (칠판이 나중에 켜지면 snapshot으로 보인다)."""
    settings = policy.for_school(db, settings, _school(c))
    level = start
    while level <= LEVEL_BOARD:
        ok, why = _available(level, c)
        db.add(StudentCallDelivery(call_id=c.id, level=level, channel=CHANNEL[level],
                                   result="sent" if ok else "skipped", at=now, detail=why))
        c.level = level
        if ok or level == LEVEL_BOARD:
            c.next_escalation_at = (now + timedelta(seconds=settings.STUDENT_CALL_FALLBACK_S)
                                    if ok and level < LEVEL_BOARD else None)
            db.flush()
            room = db.get(Classroom, c.classroom_id)
            queue_event(db, "student_call.alert", to_dict(c, room),
                        events.classroom_boards(c.classroom_id) if level == LEVEL_BOARD
                        else events.student_devices(_school(c), c.student_id))
            return ok
        level += 1
    return False


def create(
    db: Session, settings: Settings, *, school_id: int, origin: Device, caller: Teacher | None, caller_name: str,
    no: StudentNo, place_id: int | None,
) -> StudentCall:
    now = clock.now()
    settings = policy.for_school(db, settings, school_id)
    room = find_classroom(db, school_id, no)
    existing = db.scalar(select(StudentCall).where(StudentCall.student_id == no.student_id, StudentCall.status.in_(OPEN)))
    if existing is not None:
        if caller is not None and existing.teacher_id == caller.id:
            return existing
        raise ApiError(409, "student_call_in_progress", "다른 선생님이 이미 이 학생을 부르고 있습니다.",
                       extra={"call": to_dict(existing, room)})
    if caller is not None:
        mine = db.scalar(select(func.count()).select_from(StudentCall).where(
            StudentCall.teacher_id == caller.id, StudentCall.status.in_(OPEN)))
        if mine >= settings.STUDENT_CALL_PENDING_MAX:
            raise ApiError(429, "too_many_student_calls", "진행 중인 학생 호출이 너무 많습니다. 끝난 호출을 정리해 주세요.")
    place_kind, label, office_id, pid = resolve_place(db, school_id, place_id, caller)
    c = StudentCall(
        id=str(uuid.uuid4()), student_id=no.student_id, classroom_id=room.id, number=no.number,
        place_kind=place_kind, office_id=office_id, place_id=pid, place_label=label,
        teacher_id=caller.id if caller else None, caller_name=caller_name, origin_device_id=origin.id,
        status="PENDING", level=0, created_at=now, expires_at=now + timedelta(seconds=settings.STUDENT_CALL_TTL_S),
    )
    db.add(c)
    try:
        db.flush()
    except IntegrityError as e:  # 동시에 같은 학생을 부름(부분 유니크 인덱스)
        db.rollback()
        raise ApiError(409, "student_call_in_progress", "이미 이 학생을 부르고 있습니다.") from e
    log.info("학생 호출: call=%s student=%s", c.id, mask_student_id(c.student_id))
    advance(db, settings, c, LEVEL_STUDENT, now)
    queue_event(db, "student_call.changed", to_dict(c, room), _targets(c))
    return c


def _transition(db: Session, call_id: str, from_states: tuple[str, ...], **values) -> StudentCall:  # noqa: ANN003
    res = db.execute(
        update(StudentCall).where(StudentCall.id == call_id, StudentCall.status.in_(from_states)).values(**values)
    )
    c = db.get(StudentCall, call_id)
    if c is None:
        raise ApiError(404, "not_found", "호출을 찾을 수 없습니다.")
    db.refresh(c)
    if res.rowcount != 1:
        raise ApiError(409, "student_call_closed", "이미 끝났거나 응답한 호출입니다.", extra={"call": to_dict(c)})
    return c


def _changed(db: Session, c: StudentCall) -> None:
    queue_event(db, "student_call.changed", to_dict(c, db.get(Classroom, c.classroom_id)), _targets(c))


def coming(db: Session, call_id: str, via: str) -> StudentCall:
    """학생이 '곧 갈게요'(칠판 또는 학생 기기)."""
    now = clock.now()
    c = _transition(db, call_id, ("PENDING",), status="COMING", responded_at=now, responded_via=via,
                    next_escalation_at=None)
    _changed(db, c)
    return c


def finish(db: Session, call_id: str, cancel: bool) -> StudentCall:
    """교사가 취소(cancel) 또는 '왔어요'(DONE)."""
    now = clock.now()
    if cancel:
        c = _transition(db, call_id, OPEN, status="CANCELLED", closed_at=now, next_escalation_at=None)
    else:
        c = _transition(db, call_id, OPEN, status="DONE", closed_at=now, next_escalation_at=None)
    _changed(db, c)
    return c


def escalate_due(db: Session, settings: Settings) -> int:
    now = clock.now()
    rows = db.execute(select(StudentCall.id, StudentCall.level, StudentCall.next_escalation_at).where(
        StudentCall.status == "PENDING", StudentCall.next_escalation_at.is_not(None),
        StudentCall.next_escalation_at <= now)).all()
    n = 0
    for cid, level, due in rows:
        res = db.execute(update(StudentCall).where(
            StudentCall.id == cid, StudentCall.status == "PENDING", StudentCall.level == level,
            StudentCall.next_escalation_at == due).values(next_escalation_at=None))
        if res.rowcount != 1:
            continue
        c = db.get(StudentCall, cid)
        db.refresh(c)
        advance(db, settings, c, level + 1, now)
        _changed(db, c)
        n += 1
    return n


def expire_due(db: Session) -> int:
    now = clock.now()
    n = 0
    for c in db.scalars(select(StudentCall).where(StudentCall.status.in_(OPEN), StudentCall.expires_at <= now)).all():
        new = "EXPIRED" if c.status == "PENDING" else "DONE"
        res = db.execute(update(StudentCall).where(StudentCall.id == c.id, StudentCall.status == c.status)
                         .values(status=new, closed_at=now, next_escalation_at=None))
        if res.rowcount == 1:
            db.refresh(c)
            _changed(db, c)
            n += 1
    return n


def open_for_classroom(db: Session, classroom_id: int) -> list[dict]:
    """칠판에 보일 호출: 칠판 단계에 온 기다림·곧 갈게요."""
    room = db.get(Classroom, classroom_id)
    rows = db.scalars(select(StudentCall).where(
        StudentCall.classroom_id == classroom_id, StudentCall.status.in_(OPEN), StudentCall.level >= LEVEL_BOARD,
    ).order_by(StudentCall.created_at)).all()
    return [to_dict(c, room) for c in rows]


def today_for(db: Session, teacher_id: int | None, device_id: int) -> list[dict]:
    day_start = clock.local_midnight_utc(clock.local_now().date())
    q = select(StudentCall).where(StudentCall.created_at >= day_start)
    q = q.where(StudentCall.teacher_id == teacher_id) if teacher_id is not None else q.where(
        StudentCall.origin_device_id == device_id)
    rooms = {r.id: r for r in db.scalars(select(Classroom)).all()}
    return [to_dict(c, rooms.get(c.classroom_id)) for c in db.scalars(q.order_by(StudentCall.created_at.desc())).all()]
