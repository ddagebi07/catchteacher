"""학급의 하루 진행 판정(docs/EBOARD_PLAN.md 6.2). 순수 함수 day_state와, DB에서 그 입력을 만드는 함수.

- 교시 판정은 기존 규칙과 같다(시작 포함, 끝 제외, services/schedule.py).
- 교시표에 쉬는 시간을 따로 적지 않았어도 첫 수업 시작과 마지막 수업 끝 사이의 빈틈은 쉬는 시간으로 본다.
- 전자칠판은 잠그지 않는다(사용자 지시 2026-12-01). 여기서는 표시할 상태만 정한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.models import Classroom, LessonPlace, Teacher, TimetableEntry
from app.services import schedule

Phase = Literal["before", "class", "break", "lunch", "after", "off"]


@dataclass(frozen=True)
class Slot:
    period_no: int
    kind: str  # class, break, lunch, after
    label: str
    start: datetime  # UTC
    end: datetime
    subject: str | None = None
    teacher_name: str | None = None
    place: str | None = None

    def to_dict(self) -> dict:
        return {
            "period_no": self.period_no, "kind": self.kind, "label": self.label,
            "start": self.start.isoformat(), "end": self.end.isoformat(),
            "subject": self.subject, "teacher_name": self.teacher_name, "place": self.place,
        }


@dataclass(frozen=True)
class DayState:
    phase: Phase
    current: Slot | None = None  # 지금 칸(수업·쉬는 시간·점심). 빈틈 쉬는 시간이면 None
    next_class: Slot | None = None
    span_start: datetime | None = None  # 지금 칸(수업 또는 쉬는 시간)의 시작·끝 → 남은 시간·진행 막대
    span_end: datetime | None = None
    remaining_ratio: float | None = None  # 지금 칸의 남은 비율 1→0
    total_classes: int = 0
    last_end: datetime | None = None
    slots: list[Slot] = field(default_factory=list)

    def to_dict(self) -> dict:
        iso = lambda d: d.isoformat() if d else None  # noqa: E731
        return {
            "phase": self.phase,
            "current": self.current.to_dict() if self.current else None,
            "next_class": self.next_class.to_dict() if self.next_class else None,
            "span_start": iso(self.span_start), "span_end": iso(self.span_end),
            "remaining_ratio": self.remaining_ratio,
            "total_classes": self.total_classes, "last_end": iso(self.last_end),
            "slots": [s.to_dict() for s in self.slots],
        }


def _ratio(now: datetime, start: datetime, end: datetime) -> float:
    total = (end - start).total_seconds()
    if total <= 0:
        return 0.0
    return max(0.0, min(1.0, (end - now).total_seconds() / total))


def day_state(now: datetime, slots: list[Slot], workday: bool = True) -> DayState:
    """now(UTC)의 하루 진행. slots는 그날의 교시 칸(시작 순)."""
    slots = sorted(slots, key=lambda s: s.start)
    classes = [s for s in slots if s.kind == "class"]
    if not workday or not classes:
        return DayState(phase="off", slots=slots)
    first, last = classes[0], classes[-1]
    nxt = next((c for c in classes if c.start > now), None)
    base = dict(next_class=nxt, total_classes=len(classes), last_end=last.end, slots=slots)
    if now < first.start:
        prev_end = max((s.end for s in slots if s.end <= now), default=None)
        return DayState(phase="before", span_start=prev_end, span_end=first.start,
                        remaining_ratio=_ratio(now, prev_end, first.start) if prev_end else None, **base)
    if now >= last.end:
        return DayState(phase="after", **base)
    cur = next((s for s in slots if s.start <= now < s.end), None)
    if cur is not None and cur.kind == "class":
        return DayState(phase="class", current=cur, span_start=cur.start, span_end=cur.end,
                        remaining_ratio=_ratio(now, cur.start, cur.end), **base)
    # 수업 사이: 적힌 쉬는 시간·점심 칸이면 그 칸, 아니면 앞 수업 끝 ~ 다음 수업 시작
    prev_end = max(c.end for c in classes if c.end <= now)
    span_end = nxt.start if nxt else last.end
    phase: Phase = "lunch" if cur is not None and cur.kind == "lunch" else "break"
    return DayState(phase=phase, current=cur, span_start=prev_end, span_end=span_end,
                    remaining_ratio=_ratio(now, prev_end, span_end), **base)


def _at(d: date, t) -> datetime:  # noqa: ANN001
    return datetime.combine(d, t, tzinfo=clock.TZ).astimezone(UTC)


def class_slots(db: Session, classroom: Classroom, d: date) -> tuple[bool, list[Slot]]:
    """그 날짜의 학급 교시 칸. 과목·교사는 기존 시간표(place가 학급 label인 칸), 장소는 lesson_places(없으면 학급 교실)."""
    sid = classroom.school_id
    info = schedule.day_info(db, sid, d)
    if not info.workday:
        return False, []
    periods = schedule.periods_of(db, sid, info.weekday)
    rows = db.execute(
        select(TimetableEntry.period_no, TimetableEntry.subject, Teacher.name)
        .join(Teacher, Teacher.id == TimetableEntry.teacher_id)
        .where(Teacher.school_id == sid, TimetableEntry.weekday == info.weekday,
               TimetableEntry.place == classroom.label)
    ).all()
    lessons: dict[int, tuple[str | None, list[str]]] = {}
    for no, subject, name in rows:
        subj, names = lessons.get(no, (None, []))
        lessons[no] = (subj or subject, [*names, name])
    places = dict(db.execute(
        select(LessonPlace.period_no, LessonPlace.place).where(
            LessonPlace.classroom_id == classroom.id, LessonPlace.weekday == info.weekday)
    ).all())
    out = []
    for p in periods:
        subj, names = lessons.get(p.period_no, (None, []))
        is_class = p.kind == "class"
        out.append(Slot(
            period_no=p.period_no, kind=p.kind, label=p.label, start=_at(d, p.start_time), end=_at(d, p.end_time),
            subject=subj if is_class else None,
            teacher_name=", ".join(f"{n}T" for n in sorted(names)) if is_class and names else None,
            place=(places.get(p.period_no) or classroom.label) if is_class else None,
        ))
    return True, out


def state_for(db: Session, classroom: Classroom, now: datetime | None = None) -> DayState:
    now = now or clock.now()
    workday, slots = class_slots(db, classroom, now.astimezone(clock.TZ).date())
    return day_state(now, slots, workday)
