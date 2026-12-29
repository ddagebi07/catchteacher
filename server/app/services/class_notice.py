"""다음 교시 수업 알림(사용자 지시 2026-12-01): 수업 시작 몇 분 전에 교사 PC 앱 팝업으로 "곧 수업"과 장소를 알린다.

- 교시 시작 CLASS_NOTICE_LEAD_MIN분 전부터(0이면 끔) 그 교시에 시간표가 있는 교사에게 `class.upcoming`을 한 번 보낸다.
- 시간표 판정은 서버가 하고 PC 앱은 보여 주기만 한다. 이미 그 수업이 시작됐으면 보내지 않는다.
- 중복 방지는 메모리(워커 1개). 서버가 다시 켜지면 같은 알림이 한 번 더 갈 수 있고 PC 앱이 같은 교시는 한 번만 보인다.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.config import Settings
from app.db import queue_event
from app.models import Teacher, TimetableEntry
from app.services import events, policy, schedule, tenancy

_sent: set[tuple[date, int, int]] = set()  # (날짜, 교사, 교시)


def _minutes_until(a: time, b: time) -> int:
    """a에서 b까지 남은 분(올림, 최소 1)."""
    secs = (datetime.combine(date.min, b) - datetime.combine(date.min, a)).total_seconds()
    return max(1, int(-(-secs // 60)))


def notify_due(db: Session, settings: Settings) -> int:
    """지금 알려야 할 교사에게 보낸다. 보낸 수를 돌려준다."""
    now = clock.now().astimezone(clock.TZ)
    today = now.date()
    for key in [k for k in _sent if k[0] != today]:
        _sent.discard(key)
    t = now.time().replace(microsecond=0)
    sent = 0
    for sid in tenancy.active_school_ids(db):  # 교시표는 학교마다 다르다(T1)
        lead = policy.for_school(db, settings, sid).CLASS_NOTICE_LEAD_MIN
        if lead > 0:
            sent += _notify_school(db, sid, today, now, t, lead)
    return sent


def _notify_school(db: Session, sid: int, today: date, now: datetime, t, lead: int) -> int:  # noqa: ANN001
    info = schedule.day_info(db, sid, today)
    if not info.workday:
        return 0
    sent = 0
    for p in schedule.periods_of(db, sid, info.weekday):
        if p.kind != "class" or not (t < p.start_time <= (now + timedelta(minutes=lead)).time()):
            continue
        entries = db.execute(
            select(TimetableEntry.teacher_id, TimetableEntry.place)
            .join(Teacher, Teacher.id == TimetableEntry.teacher_id)
            .where(Teacher.school_id == sid, TimetableEntry.weekday == info.weekday,
                   TimetableEntry.period_no == p.period_no)
        ).all()
        for teacher_id, place in entries:
            key = (today, teacher_id, p.period_no)
            if key in _sent:
                continue
            _sent.add(key)
            queue_event(
                db,
                "class.upcoming",
                {
                    "teacher_id": teacher_id,
                    "period_no": p.period_no,
                    "label": p.label,
                    "start": p.start_time.strftime("%H:%M"),
                    "minutes": _minutes_until(t, p.start_time),
                    "place": place or None,
                },
                events.teacher_agents(teacher_id),
            )
            sent += 1
    return sent
