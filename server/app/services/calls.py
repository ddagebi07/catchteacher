"""호출 상태 기계(PLAN 3.2). 알림 단계는 services/escalation.py(PC → 휴대폰 → 교무실 화면).

교사의 모든 기기는 생성 즉시 call.created로 목록을 갱신한다. 소리·팝업은 단계별 call.alert에서만.
"""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, object_session

from app import clock
from app.config import Settings
from app.db import queue_event
from app.errors import ApiError
from app.models import Call, Device, Student, StudentBlock, Teacher
from app.security import mask_student_id
from app.services import events, policy
from app.services import presence as presence_service

log = logging.getLogger(__name__)

RESPOND = {"now": "ACCEPTED_NOW", "later": "ACCEPTED_LATER", "decline": "DECLINED"}
TERMINAL_FOR_COOLDOWN = ("ACCEPTED_NOW", "ACCEPTED_LATER", "DECLINED", "CANCELLED", "EXPIRED")


def category_label(call: Call) -> str:
    """학교가 정한 용건 이름(관리 화면)."""
    db = object_session(call)
    rows = policy.categories(policy.load(db, call.school_id) if db is not None else policy.Policy())
    return next(c["label"] for c in rows if c["code"] == call.category)


def to_dict(call: Call, teacher: Teacher | None = None, *, with_student: bool = True) -> dict:
    d = {
        "id": call.id,
        "teacher_id": call.teacher_id,
        "category": call.category,
        "category_label": category_label(call),
        "status": call.status,
        "auth_method": call.auth_method,
        "created_at": call.created_at.isoformat(),
        "expires_at": call.expires_at.isoformat(),
        "responded_at": call.responded_at.isoformat() if call.responded_at else None,
        "later_minutes": call.later_minutes,
        "level": call.level,
    }
    if teacher is not None:
        d["teacher_name"] = teacher.name
        d["office_id"] = teacher.office_id
    if with_student:
        d["student_id"] = call.student_id
    return d


def _targets(call: Call, teacher: Teacher) -> events.Target:
    return events.any_of(
        events.teacher_devices(teacher.id),
        events.device(call.origin_device_id),
        events.office_displays(teacher.office_id),
    )


def is_blocked(db: Session, school_id: int, student_id: str) -> bool:
    """학교별 학번 차단(T1)."""
    return db.get(StudentBlock, (school_id, student_id)) is not None


def notify_closed(db: Session, call: Call) -> None:
    teacher = db.get(Teacher, call.teacher_id)
    queue_event(db, "call.closed", to_dict(call, teacher), _targets(call, teacher))


def create(
    db: Session,
    settings: Settings,
    *,
    origin: Device,
    student_id: str,
    auth_method: str,
    teacher_id: int,
    category: str,
) -> Call:
    now = clock.now()
    teacher = db.get(Teacher, teacher_id)
    # 호출하는 기기와 같은 학교의 선생님만(T1)
    if teacher is None or not teacher.active or teacher.school_id != origin.school_id:
        raise ApiError(404, "not_found", "선생님을 찾을 수 없습니다.")
    sid = teacher.school_id
    settings = policy.for_school(db, settings, sid)
    if not policy.category_enabled(db, sid, category):
        raise ApiError(400, "category_disabled", "이 용건은 지금 쓰지 않습니다. 다른 용건을 골라 주세요.")
    student = db.get(Student, student_id)
    # 1. 학생 차단(학교별)
    if is_blocked(db, sid, student_id):
        raise ApiError(403, "student_blocked", "지금은 호출할 수 없습니다. 담당 선생님께 문의하세요.")
    # 2. 교사 호출 가능
    if not presence_service.get(db, teacher.id).callable_for(teacher):
        raise ApiError(409, "teacher_unavailable", "지금은 선생님을 호출할 수 없습니다.")
    # 3. 진행 중 호출
    if db.scalar(select(Call.id).where(Call.school_id == sid, Call.student_id == student_id, Call.status == "PENDING")):
        raise ApiError(409, "call_in_progress", "이미 기다리는 호출이 있습니다.")
    # 4. 재호출 대기: 같은 교사, 직전 호출이 끝난 시각부터(기본안 B5: UNAVAILABLE 제외)
    last_end = db.scalar(
        select(func.max(Call.responded_at)).where(
            Call.school_id == sid,
            Call.student_id == student_id,
            Call.teacher_id == teacher.id,
            Call.status.in_(TERMINAL_FOR_COOLDOWN),
        )
    )
    if last_end is not None:
        wait = int((last_end + timedelta(seconds=settings.CALL_COOLDOWN_S) - now).total_seconds())
        if wait > 0:
            raise ApiError(429, "cooldown", "같은 선생님은 잠시 뒤 다시 호출할 수 있습니다.", wait)
    # 5. 일일 한도(서울 자정 기준, 기본안 B7)
    day_start = clock.local_midnight_utc(clock.local_now().date())
    today = db.scalar(
        select(func.count()).select_from(Call).where(Call.school_id == sid, Call.student_id == student_id,
                                                     Call.created_at >= day_start)
    )
    if today >= settings.CALL_DAILY_LIMIT:
        raise ApiError(429, "daily_limit", "오늘 호출할 수 있는 횟수를 모두 썼습니다.")
    # 6. 교사 대기 한도
    pending = db.scalar(
        select(func.count()).select_from(Call).where(Call.teacher_id == teacher.id, Call.status == "PENDING")
    )
    if pending >= settings.TEACHER_PENDING_MAX:
        raise ApiError(409, "teacher_busy", "선생님께 기다리는 호출이 많습니다. 잠시 뒤 다시 해 주세요.")

    if student is None:
        db.add(Student(student_id=student_id, blocked=False, created_at=now))
        db.flush()  # 관계를 정의하지 않았으므로 학생 행을 먼저 넣는다(외래키)
    call = Call(
        id=str(uuid.uuid4()),
        school_id=sid,
        student_id=student_id,
        teacher_id=teacher.id,
        category=category,
        status="PENDING",
        auth_method=auth_method,
        created_at=now,
        expires_at=now + timedelta(seconds=settings.CALL_TTL_S),
        level=0,
        origin_device_id=origin.id,
    )
    db.add(call)
    try:
        db.flush()
    except IntegrityError as e:  # 같은 학생의 동시 생성: 부분 유니크 인덱스
        raise ApiError(409, "call_in_progress", "이미 기다리는 호출이 있습니다.") from e

    # 목록 갱신(소리 없음)을 먼저 보내고, 알림 단계를 1단계(교사 PC)부터 시작한다.
    from app.services import escalation

    data = to_dict(call, teacher)
    data["reachable"] = events.broker.connected(events.teacher_devices(teacher.id)) or events.broker.connected(
        events.office_displays(teacher.office_id))
    queue_event(db, "call.created", data, events.any_of(events.teacher_devices(teacher.id), events.device(origin.id)))
    escalation.advance(db, settings, call, teacher, escalation.LEVEL_LAPTOP, now)
    log.info("호출 생성: call=%s teacher=%s student=%s", call.id, teacher.id, mask_student_id(student_id))
    return call


LATER_DEFAULT_MIN = 5


def respond(db: Session, call_id: str, device: Device, action: str, minutes: int | None = None) -> Call:
    call = db.get(Call, call_id)
    if call is None or call.teacher_id != device.teacher_id:
        raise ApiError(404, "not_found", "호출을 찾을 수 없습니다.")
    now = clock.now()
    res = db.execute(
        update(Call)
        .where(Call.id == call_id, Call.status == "PENDING")
        .values(
            status=RESPOND[action], responded_at=now, responded_device_id=device.id, next_escalation_at=None,
            next_announce_at=None, later_minutes=(minutes or LATER_DEFAULT_MIN) if action == "later" else None,
        )
    )
    if res.rowcount != 1:
        raise ApiError(409, "already_closed", "이미 끝난 호출입니다.")
    db.refresh(call)
    notify_closed(db, call)
    if action == "decline":
        # '어려움'을 고르면 상태가 방해금지로 바뀐다(사용자 지시 2026-12-01). PC·휴대폰·웹 모두 같다.
        # 그때 기다리던 다른 호출은 UNAVAILABLE로 끝난다(presence.set_call_mode).
        teacher = db.get(Teacher, call.teacher_id)
        if teacher is not None:
            presence_service.set_call_mode(db, teacher, "DND")
    return call


def cancel(db: Session, call_id: str, device: Device, student_id: str | None = None) -> Call:
    """호출 취소. 복도 단말기는 호출할 때 쓴 학번을 다시 받아 맞아야 취소된다(공용 기기라서)."""
    call = db.get(Call, call_id)
    if call is None or call.origin_device_id != device.id:
        raise ApiError(404, "not_found", "호출을 찾을 수 없습니다.")
    if device.kind == "kiosk" and student_id != call.student_id:
        raise ApiError(403, "student_mismatch", "호출할 때 입력한 학번과 달라요. 학번을 다시 확인해 주세요.")
    res = db.execute(
        update(Call).where(Call.id == call_id, Call.status == "PENDING")
        .values(status="CANCELLED", responded_at=clock.now(), next_escalation_at=None, next_announce_at=None)
    )
    if res.rowcount != 1:
        raise ApiError(409, "already_closed", "이미 끝난 호출입니다.")
    db.refresh(call)
    notify_closed(db, call)
    return call


def kiosk_history(db: Session, device: Device, limit: int = 30) -> list[Call]:
    """이 복도 단말기에서 오늘(서울 자정부터) 한 호출. 새것부터. 학번은 내보내지 않는다."""
    day_start = clock.local_midnight_utc(clock.local_now().date())
    return list(
        db.scalars(
            select(Call)
            .where(Call.origin_device_id == device.id, Call.created_at >= day_start)
            .order_by(Call.created_at.desc())
            .limit(limit)
        ).all()
    )


def first_announce_at(settings: Settings, now, *, teacher_reachable: bool):
    """교무실 공용 화면 음성 안내의 첫 시점(BOARD_TTS_MODE). None이면 읽지 않는다."""
    mode = settings.BOARD_TTS_MODE
    if mode == "off" or (mode == "unreachable" and teacher_reachable):
        return None
    return now  # 화면에 뜨는 순간 한 번. 다시 읽지 않는다(사용자 지시 2026-12-01)


def announce_due(db: Session, settings: Settings) -> int:
    """음성 안내 시점이 된 대기 호출을 교무실 공용 화면에 보낸다(call.announce). 스케줄러가 1초마다 부른다."""
    now = clock.now()
    rows = db.execute(
        select(Call.id, Call.announce_count).where(
            Call.status == "PENDING", Call.next_announce_at.is_not(None), Call.next_announce_at <= now
        )
    ).all()
    n = 0
    for cid, count in rows:
        count += 1
        res = db.execute(
            update(Call).where(Call.id == cid, Call.status == "PENDING", Call.announce_count == count - 1)
            .values(announce_count=count, next_announce_at=None)
        )
        if res.rowcount != 1:
            continue
        n += 1
        call = db.get(Call, cid)
        db.refresh(call)
        teacher = db.get(Teacher, call.teacher_id)
        data = to_dict(call, teacher)
        data["announce_count"] = count
        queue_event(db, "call.announce", data, events.office_displays(teacher.office_id))
    return n


def expire_due(db: Session) -> int:
    """TTL이 지난 대기 호출을 EXPIRED로. 스케줄러가 1초마다 부른다(DB 기준이라 재시작해도 이어진다)."""
    now = clock.now()
    ids = db.scalars(select(Call.id).where(Call.status == "PENDING", Call.expires_at <= now)).all()
    n = 0
    for cid in ids:
        res = db.execute(
            update(Call).where(Call.id == cid, Call.status == "PENDING")
            .values(status="EXPIRED", responded_at=now, next_escalation_at=None, next_announce_at=None)
        )
        if res.rowcount != 1:
            continue
        n += 1
        call = db.get(Call, cid)
        db.refresh(call)
        notify_closed(db, call)
    return n
