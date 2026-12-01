"""시간표·근무 시간 계산(PLAN 3.1). 학교 시각(Asia/Seoul) 기준.

- 근무일: 달력의 holiday는 쉬는 날, use_weekday는 주말이어도 근무일이며 그 요일의 시간표를 쓴다. 그 밖에는 월~금.
- 교시 판정: 시작 포함, 종료 제외.
- 수동 전환 만료(경계): 지금 이후 가장 가까운 교시 시작·종료 또는 근무 시작·종료 시각. 없으면 그날 23:59:59.
- 교시표·학사일정은 학교마다 다르다(T1). 모든 함수는 학교(sid)를 받고, 교사 행은 그 학교 교사만 본다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.models import CalendarDay, Period, Teacher, TeacherAbsence, TimetableEntry


@dataclass(frozen=True)
class DayInfo:
    workday: bool
    weekday: int  # 시간표에 쓸 요일(1=월 … 7=일)
    holiday: bool = False


def _hhmm(v: str) -> time:
    h, m = v.split(":")
    return time(int(h), int(m))


def day_info(db: Session, sid: int, d: date) -> DayInfo:
    cal = db.get(CalendarDay, (sid, d))
    if cal is not None and cal.type == "holiday":
        return DayInfo(workday=False, weekday=d.isoweekday(), holiday=True)
    if cal is not None and cal.type == "use_weekday" and cal.use_weekday:
        return DayInfo(workday=True, weekday=cal.use_weekday)
    return DayInfo(workday=d.isoweekday() <= 5, weekday=d.isoweekday())


def periods_of(db: Session, sid: int, weekday: int) -> list[Period]:
    return list(db.scalars(select(Period).where(Period.school_id == sid, Period.weekday == weekday)
                           .order_by(Period.start_time)).all())


def _teachers(sid: int):
    return select(Teacher.id).where(Teacher.school_id == sid)


def current_period(periods: list[Period], t: time) -> Period | None:
    for p in periods:
        if p.start_time <= t < p.end_time:
            return p
    return None


@dataclass(frozen=True)
class Context:
    """한 시각의 학교 상황. 교사마다 다른 것은 수업 여부뿐이라 한 번 계산해 여러 교사에 쓴다."""

    in_hours: bool
    weekday: int
    period: Period | None
    school_id: int


def context(db: Session, sid: int, now: datetime, work_start: str, work_end: str) -> Context:
    local = now.astimezone(clock.TZ)
    info = day_info(db, sid, local.date())
    t = local.time()
    in_hours = info.workday and _hhmm(work_start) <= t < _hhmm(work_end)
    period = current_period(periods_of(db, sid, info.weekday), t) if info.workday else None
    return Context(in_hours=in_hours, weekday=info.weekday, period=period, school_id=sid)


def teaching_ids(db: Session, ctx: Context) -> set[int]:
    """지금 수업 교시인 교사 id."""
    if ctx.period is None or ctx.period.kind != "class":
        return set()
    return set(
        db.scalars(
            select(TimetableEntry.teacher_id).where(
                TimetableEntry.teacher_id.in_(_teachers(ctx.school_id)),
                TimetableEntry.weekday == ctx.weekday, TimetableEntry.period_no == ctx.period.period_no,
            )
        ).all()
    )


def absent_ids(db: Session, ctx: Context, now: datetime) -> set[int]:
    """지금 요일별 결근(teacher_absences)에 걸린 교사 id. 교시를 정했으면 그 교시가 시작한 뒤부터다."""
    rows = db.execute(
        select(TeacherAbsence.teacher_id, TeacherAbsence.from_period_no).where(
            TeacherAbsence.teacher_id.in_(_teachers(ctx.school_id)), TeacherAbsence.weekday == ctx.weekday)
    ).all()
    if not rows:
        return set()
    starts = {p.period_no: p.start_time for p in periods_of(db, ctx.school_id, ctx.weekday)}
    t = now.astimezone(clock.TZ).time()
    out: set[int] = set()
    for tid, from_no in rows:
        if from_no is None or (from_no in starts and t >= starts[from_no]):
            out.add(tid)
    return out


def class_places(db: Session, ctx: Context) -> dict[int, str]:
    """지금 수업 교시인 교사 id → 수업하는 곳(시간표에 적힌 경우만)."""
    if ctx.period is None or ctx.period.kind != "class":
        return {}
    rows = db.execute(
        select(TimetableEntry.teacher_id, TimetableEntry.place).where(
            TimetableEntry.teacher_id.in_(_teachers(ctx.school_id)), TimetableEntry.weekday == ctx.weekday, TimetableEntry.period_no == ctx.period.period_no,
            TimetableEntry.place.is_not(None),
        )
    ).all()
    return {tid: place for tid, place in rows if place}


def after_class_ids(db: Session, ctx: Context) -> set[int]:
    """쉬는 시간이고 바로 앞 교시가 수업이면, 그 수업에 들어갔던 교사 id(사용자 지시 2026-12-01).
    아직 교무실로 돌아오지 않았을 수 있어 복도 단말에서 호출 전에 한 번 더 안내한다."""
    if ctx.period is None or ctx.period.kind != "break":
        return set()
    before = [p for p in periods_of(db, ctx.school_id, ctx.weekday) if p.start_time < ctx.period.start_time]
    prev = before[-1] if before else None
    if prev is None or prev.kind != "class":
        return set()
    return set(
        db.scalars(
            select(TimetableEntry.teacher_id).where(
                TimetableEntry.teacher_id.in_(_teachers(ctx.school_id)),
                TimetableEntry.weekday == ctx.weekday, TimetableEntry.period_no == prev.period_no,
            )
        ).all()
    )


def next_boundary(db: Session, sid: int, now: datetime, work_start: str, work_end: str) -> datetime:
    """now 이후 가장 가까운 경계(UTC). 없으면 그날 23:59:59(서울)."""
    local = now.astimezone(clock.TZ)
    d = local.date()
    info = day_info(db, sid, d)
    times = {_hhmm(work_start), _hhmm(work_end)} if info.workday else set()
    if info.workday:
        for p in periods_of(db, sid, info.weekday):
            times.update((p.start_time, p.end_time))
    t = local.time()
    later = sorted(x for x in times if x > t)
    target = datetime.combine(d, later[0], tzinfo=clock.TZ) if later else (
        datetime.combine(d, time(0, 0), tzinfo=clock.TZ) + timedelta(days=1, seconds=-1)
    )
    out = target.astimezone(UTC)
    return out if out > now else now + timedelta(seconds=1)
