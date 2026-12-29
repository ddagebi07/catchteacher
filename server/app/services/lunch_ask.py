"""점심시간 호출 허용 확인(사용자 지시 2026-12-01): 점심에 교사가 PC를 5분 이상 쓰면 PC 앱이 "학생 호출을 허용하시겠어요?"를 묻는다.

- 점심은 기본 부재(source lunch)다. 서버가 PC 사용 신호를 보고 연속 LUNCH_ASK_AFTER_MIN분 쓴 교사에게 `lunch.ask`를 점심마다 한 번 보낸다.
- "허용"은 PC 앱이 재실 전환(PUT /presence)을 보내는 것이다. 수동 전환은 점심이 끝날 때까지 유지된다. "아니요"는 아무것도 보내지 않고, 이번 점심에는 다시 묻지 않는다.
- 연속 사용 시간과 보낸 기록은 메모리(워커 1개)에 둔다. 서버를 다시 켜면 사용 시간은 처음부터 센다.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.config import Settings
from app.db import queue_event
from app.models import AgentSignal, Presence, Teacher
from app.services import events, policy, schedule, tenancy

ACTIVE_IDLE_S = 120  # 입력이 이 안에 있었으면 쓰는 중으로 본다
_active_since: dict[int, datetime] = {}
_asked: set[tuple[date, int]] = set()  # (날짜, 교사)


def _reset() -> None:
    _active_since.clear()
    _asked.clear()


def ask_due(db: Session, settings: Settings) -> int:
    """지금 물어야 할 교사에게 보낸다. 보낸 수를 돌려준다."""
    now = clock.now()
    today = now.astimezone(clock.TZ).date()
    for key in [k for k in _asked if k[0] != today]:
        _asked.discard(key)
    # 점심시간은 학교마다 다르다(T1). 지금 점심인 학교의 끝 시각.
    lunch_end, after = {}, {}  # 묻는 시간(분)도 학교마다 다르다. 0이면 그 학교는 묻지 않는다
    for sid in tenancy.active_school_ids(db):
        rules = policy.for_school(db, settings, sid)
        if rules.LUNCH_ASK_AFTER_MIN <= 0:
            continue
        ctx = schedule.context(db, sid, now, rules.WORK_START, rules.WORK_END)
        if ctx.in_hours and ctx.period is not None and ctx.period.kind == "lunch":
            lunch_end[sid], after[sid] = ctx.period.end_time, rules.LUNCH_ASK_AFTER_MIN
    if not lunch_end:
        _active_since.clear()
        return 0
    signals = {s.teacher_id: s for s in db.scalars(select(AgentSignal)).all()}
    school_of = dict(db.execute(
        select(Presence.teacher_id, Teacher.school_id).join(Teacher, Teacher.id == Presence.teacher_id)
        .where(Presence.status == "AWAY", Presence.source == "lunch")
    ).all())
    lunch_away = {tid for tid, sid in school_of.items() if sid in lunch_end}
    sent = 0
    for tid in list(_active_since):
        if tid not in lunch_away:  # 직접 재실로 바꿨거나 점심 판정이 풀렸다
            del _active_since[tid]
    for tid in lunch_away:
        sig = signals.get(tid)
        using = (
            sig is not None
            and not sig.locked
            and not sig.suspended
            and (now - sig.received_at).total_seconds() <= settings.HEARTBEAT_TIMEOUT_S
            and sig.idle_seconds < ACTIVE_IDLE_S
        )
        if not using:
            _active_since.pop(tid, None)
            continue
        since = _active_since.setdefault(tid, now)
        if (now - since).total_seconds() < after[school_of[tid]] * 60 or (today, tid) in _asked:
            continue
        _asked.add((today, tid))
        queue_event(
            db,
            "lunch.ask",
            {"teacher_id": tid, "until": lunch_end[school_of[tid]].strftime("%H:%M")},
            events.teacher_agents(tid),
        )
        sent += 1
    return sent
