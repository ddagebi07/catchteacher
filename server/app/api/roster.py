"""교무실·선생님 명단 관리(관리자 웹). 사용자 지시 2026-12-01: CSV 대신 화면에서도 설정한다.

- 지우지 않고 active로 끈다(지난 호출 기록이 교사를 가리키므로).
- 활성 선생님 이름은 서로 달라야 한다(가져오기·등록 코드가 이름으로 찾음, PLAN 10).
- 선생님에게 관리자 권한(is_admin)을 줄 수 있다. 그 선생님의 웹·앱 기기로 관리 화면을 쓴다(2026-12-01).
- 선생님마다 '시간표 이름'(시간표 파일에 짧게 적힌 이름, 예: 명단 '티파니 존스' ↔ 파일 '티파니')을 둘 수 있다(2026-12-01).
- 선생님을 끄거나 다른 교무실로 옮기면 자리 배치에서 빼고, 기다리는 호출은 UNAVAILABLE로 끝낸다.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.api.auth import Auth, require_admin
from app.api.layout import layout_of
from app.db import get_session, queue_event
from app.errors import ApiError
from app.config import Settings, get_settings
from app.models import Office, Period, Seat, Teacher, TeacherAbsence
from app.schemas import Strict
from app.services import audit, events, tenancy
from app.services import presence as presence_service

router = APIRouter(prefix="/admin", tags=["명단(관리자)"])
ADMIN = require_admin()


class OfficeRow(BaseModel):
    id: int
    name: str
    active: bool
    location: str | None = None
    teacher_count: int


class AbsenceItem(Strict):
    """요일별 결근. from_period_no가 없으면 그 요일 하루 종일, 있으면 그 교시부터."""

    weekday: int = Field(ge=1, le=5, description="1=월 … 5=금")
    from_period_no: int | None = Field(default=None, ge=1, le=30)


class TeacherRow(BaseModel):
    id: int
    name: str
    office_id: int
    active: bool
    is_admin: bool
    timetable_name: str | None = None
    absences: list[AbsenceItem] = []


class PeriodChoice(BaseModel):
    """결근을 '몇 교시부터'로 고를 때 보여 줄 교시(요일별)."""

    weekday: int
    period_no: int
    label: str
    start_time: str


class RosterOut(BaseModel):
    offices: list[OfficeRow]
    teachers: list[TeacherRow]
    periods: list[PeriodChoice] = []


class OfficeCreate(Strict):
    name: str = Field(min_length=1, max_length=50)


class OfficePatch(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=50)
    active: bool | None = None
    location: str | None = Field(default=None, max_length=50, description="위치 안내(예: 2층). 빈 글이면 지운다")


class TeacherCreate(Strict):
    name: str = Field(min_length=1, max_length=50)
    office_id: int


class TeacherPatch(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=50)
    office_id: int | None = None
    active: bool | None = None
    is_admin: bool | None = None
    timetable_name: str | None = Field(default=None, max_length=50, description="빈 글이면 지운다")


def _clean(name: str) -> str:
    n = " ".join(name.split())
    if not n:
        raise ApiError(400, "invalid_request", "이름을 입력하세요.")
    return n


def roster(db: Session, sid: int) -> RosterOut:
    """이 학교의 명단(T1)."""
    counts = dict(
        db.execute(
            select(Teacher.office_id, func.count()).where(Teacher.school_id == sid, Teacher.active.is_(True))
            .group_by(Teacher.office_id)
        ).all()
    )
    offices = db.scalars(select(Office).where(Office.school_id == sid).order_by(Office.active.desc(), Office.name)).all()
    teachers = db.scalars(select(Teacher).where(Teacher.school_id == sid).order_by(Teacher.active.desc(), Teacher.name)).all()
    ids = [t.id for t in teachers]
    absences: dict[int, list[AbsenceItem]] = {}
    for a in db.scalars(select(TeacherAbsence).where(TeacherAbsence.teacher_id.in_(ids)).order_by(TeacherAbsence.weekday)).all():
        absences.setdefault(a.teacher_id, []).append(AbsenceItem(weekday=a.weekday, from_period_no=a.from_period_no))
    periods = db.scalars(
        select(Period).where(Period.school_id == sid, Period.weekday <= 5, Period.kind.in_(("class", "lunch", "after")))
        .order_by(Period.weekday, Period.start_time)
    ).all()
    return RosterOut(
        periods=[PeriodChoice(weekday=p.weekday, period_no=p.period_no, label=p.label,
                              start_time=p.start_time.strftime("%H:%M")) for p in periods],
        offices=[OfficeRow(id=o.id, name=o.name, active=o.active, location=o.location, teacher_count=counts.get(o.id, 0)) for o in offices],
        teachers=[TeacherRow(id=t.id, name=t.name, office_id=t.office_id, active=t.active, is_admin=t.is_admin,
                            timetable_name=t.timetable_name, absences=absences.get(t.id, [])) for t in teachers],
    )


def _changed(db: Session, sid: int) -> None:
    queue_event(db, "roster.changed", {}, events.school(sid))


def _office_or_404(db: Session, sid: int, office_id: int) -> Office:
    return tenancy.need_office(db, sid, office_id)


def _unique_office_name(db: Session, sid: int, name: str, except_id: int | None = None) -> None:
    q = select(Office.id).where(Office.school_id == sid, Office.name == name)
    if except_id is not None:
        q = q.where(Office.id != except_id)
    if db.scalar(q) is not None:
        raise ApiError(409, "duplicate_name", f"'{name}' 교무실이 이미 있습니다.")


def _unique_teacher_name(db: Session, sid: int, name: str, except_id: int | None = None) -> None:
    q = select(Teacher.id).where(Teacher.school_id == sid, Teacher.name == name, Teacher.active.is_(True))
    if except_id is not None:
        q = q.where(Teacher.id != except_id)
    if db.scalar(q) is not None:
        raise ApiError(409, "duplicate_name", f"'{name}' 선생님이 이미 있습니다. 동명이인이면 이름 뒤에 구분을 붙이세요.")


def set_timetable_name(db: Session, t: Teacher, alias: str | None) -> None:
    """시간표 이름을 정한다. 다른 선생님의 이름이나 시간표 이름과 겹치면 안 된다. 명단 이름과 같으면 둘 필요가 없어 지운다."""
    a = " ".join((alias or "").split()) or None
    if a == t.name:
        a = None
    if a is not None:
        other = db.scalar(select(Teacher).where(
            Teacher.school_id == t.school_id, Teacher.id != t.id, (Teacher.timetable_name == a) | ((Teacher.name == a) & Teacher.active.is_(True))))
        if other is not None:
            raise ApiError(409, "duplicate_name", f"'{a}'은(는) 이미 {other.name} 선생님의 이름이나 시간표 이름입니다.")
    t.timetable_name = a


def _remove_from_layout(db: Session, teacher: Teacher, office_id: int) -> None:
    res = db.execute(delete(Seat).where(Seat.teacher_id == teacher.id))
    if res.rowcount:
        db.flush()
        queue_event(db, "layout.changed", layout_of(db, office_id).model_dump(), events.school(teacher.school_id))


@router.get("/roster", response_model=RosterOut, summary="교무실·선생님 명단(꺼진 것 포함)")
def get_roster(auth: Auth = Depends(ADMIN), db: Session = Depends(get_session)) -> RosterOut:
    return roster(db, auth.school_id)


@router.post("/offices", response_model=RosterOut, status_code=201, summary="교무실 추가")
def add_office(body: OfficeCreate, auth: Auth = Depends(ADMIN), db: Session = Depends(get_session)) -> RosterOut:
    sid = auth.school_id
    name = _clean(body.name)
    _unique_office_name(db, sid, name)
    o = Office(school_id=sid, name=name, active=True)
    db.add(o)
    db.flush()
    audit.record(db, "office.added", f"office:{o.id}", None, auth.device.id)
    _changed(db, auth.school_id)
    return roster(db, auth.school_id)


@router.patch("/offices/{office_id}", response_model=RosterOut, summary="교무실 이름 바꾸기·끄기·켜기")
def patch_office(
    office_id: int, body: OfficePatch, auth: Auth = Depends(ADMIN), db: Session = Depends(get_session)
) -> RosterOut:
    sid = auth.school_id
    o = _office_or_404(db, sid, office_id)
    if body.name is not None:
        name = _clean(body.name)
        _unique_office_name(db, sid, name, office_id)
        o.name = name
    if body.active is False and o.active:
        n = db.scalar(select(func.count()).select_from(Teacher).where(
            Teacher.office_id == office_id, Teacher.active.is_(True)))
        if n:
            raise ApiError(409, "office_not_empty", f"선생님 {n}명이 있습니다. 먼저 다른 교무실로 옮기거나 끄세요.")
    if body.active is not None:
        o.active = body.active
    if body.location is not None:
        o.location = " ".join(body.location.split()) or None
    db.flush()
    audit.record(db, "office.changed", f"office:{o.id}", body.model_dump(exclude_none=True, exclude={"name"}),
                 auth.device.id)
    _changed(db, auth.school_id)
    return roster(db, auth.school_id)


@router.post("/teachers", response_model=RosterOut, status_code=201, summary="선생님 추가")
def add_teacher(body: TeacherCreate, auth: Auth = Depends(ADMIN), db: Session = Depends(get_session)) -> RosterOut:
    sid = auth.school_id
    name = _clean(body.name)
    o = _office_or_404(db, sid, body.office_id)
    if not o.active:
        raise ApiError(409, "office_inactive", "꺼진 교무실에는 선생님을 넣을 수 없습니다.")
    _unique_teacher_name(db, sid, name)
    t = Teacher(school_id=sid, name=name, office_id=o.id, active=True)
    db.add(t)
    db.flush()
    audit.record(db, "teacher.added", f"teacher:{t.id}", {"office_id": o.id}, auth.device.id)
    _changed(db, auth.school_id)
    return roster(db, auth.school_id)


@router.patch("/teachers/{teacher_id}", response_model=RosterOut, summary="선생님 이름·교무실 바꾸기, 끄기·켜기")
def patch_teacher(
    teacher_id: int, body: TeacherPatch, auth: Auth = Depends(ADMIN), db: Session = Depends(get_session)
) -> RosterOut:
    sid = auth.school_id
    t = tenancy.need_teacher(db, sid, teacher_id)
    old_office = t.office_id
    will_be_active = t.active if body.active is None else body.active
    if body.name is not None:
        t.name = _clean(body.name)
    if will_be_active:
        _unique_teacher_name(db, sid, t.name, t.id)
    if body.office_id is not None and body.office_id != t.office_id:
        o = _office_or_404(db, sid, body.office_id)
        if not o.active:
            raise ApiError(409, "office_inactive", "꺼진 교무실로는 옮길 수 없습니다.")
        t.office_id = o.id
    if body.active is not None:
        t.active = body.active
    if body.is_admin is not None:
        t.is_admin = body.is_admin
    if body.timetable_name is not None:
        set_timetable_name(db, t, body.timetable_name)
    db.flush()
    if (not t.active) or t.office_id != old_office:
        _remove_from_layout(db, t, old_office)
        presence_service._close_pending_as_unavailable(db, t)
    audit.record(db, "teacher.changed", f"teacher:{t.id}", body.model_dump(exclude_none=True, exclude={"name", "timetable_name"}),
                 auth.device.id)
    _changed(db, auth.school_id)
    return roster(db, auth.school_id)


@router.put("/teachers/{teacher_id}/absences", response_model=RosterOut, summary="요일별 결근 설정(그 시간에는 부재중)")
def put_absences(
    teacher_id: int,
    body: list[AbsenceItem],
    auth: Auth = Depends(ADMIN),
    db: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> RosterOut:
    sid = auth.school_id
    t = tenancy.need_teacher(db, sid, teacher_id)
    if len({a.weekday for a in body}) != len(body):
        raise ApiError(400, "invalid_request", "같은 요일은 한 번만 적을 수 있습니다.")
    for a in body:
        if a.from_period_no is not None and db.scalar(
            select(Period.id).where(Period.school_id == sid, Period.weekday == a.weekday,
                                    Period.period_no == a.from_period_no)
        ) is None:
            raise ApiError(400, "invalid_request", "그 요일에 없는 교시입니다.")
    db.execute(delete(TeacherAbsence).where(TeacherAbsence.teacher_id == t.id))
    for a in sorted(body, key=lambda x: x.weekday):
        db.add(TeacherAbsence(teacher_id=t.id, weekday=a.weekday, from_period_no=a.from_period_no))
    db.flush()
    if t.active:
        presence_service.recompute(db, t, settings)
    audit.record(db, "teacher.absences", f"teacher:{t.id}", {"count": len(body)}, auth.device.id)
    _changed(db, auth.school_id)
    return roster(db, auth.school_id)
