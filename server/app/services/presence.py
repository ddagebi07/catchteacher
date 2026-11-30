"""교사 상태. 최소 구성(2026-11-30 사용자 지시): 교사가 손으로 바꾼 값만 쓴다.

PLAN 3.1의 자동 판정(노트북 신호, 시간표, 근무 시간)과 수동 전환 만료는 아직 없다.
그래서 status는 PRESENT/AWAY 중 교사가 고른 값, call_mode는 FREE/DND 중 고른 값이다.
나중에 evaluate()를 붙이면 이 모듈의 set_*가 override를 쓰도록 바뀐다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import clock
from app.db import queue_event
from app.models import Call, Presence, Teacher
from app.services import events


@dataclass
class State:
    status: str
    source: str
    call_mode: str
    call_mode_source: str
    note: str = ""
    note_until: datetime | None = None

    def callable_for(self, teacher: Teacher) -> bool:
        # PLAN 3.1: status == PRESENT and call_mode == FREE and not unresponsive
        return self.status == "PRESENT" and self.call_mode == "FREE" and not teacher.unresponsive


DEFAULT = State(status="AWAY", source="manual", call_mode="FREE", call_mode_source="default")


def get(db: Session, teacher_id: int) -> State:
    p = db.get(Presence, teacher_id)
    if p is None:
        return DEFAULT
    return State(p.status, p.source, p.call_mode, p.call_mode_source, p.note or "", p.note_until)


def public(teacher: Teacher, st: State) -> dict:
    """학생·복도에 보여 주는 형태. 호출불가 이유는 공개하지 않는다(PLAN 3.1.1)."""
    return {
        "id": teacher.id,
        "name": teacher.name,
        "office_id": teacher.office_id,
        "status": st.status,
        "call_mode": st.call_mode,
        "callable": st.callable_for(teacher),
        "unresponsive": teacher.unresponsive,
        "note": st.note,
        "note_until": st.note_until.isoformat() if st.note_until else None,
    }


def _save(db: Session, teacher: Teacher, st: State) -> None:
    now = clock.now()
    p = db.get(Presence, teacher.id)
    if p is None:
        p = Presence(teacher_id=teacher.id, changed_at=now, **st.__dict__)
        db.add(p)
        changed = True
    else:
        changed = (p.status, p.call_mode) != (st.status, st.call_mode)
        note_changed = (p.note, p.note_until) != (st.note, st.note_until)
        p.status, p.source, p.call_mode, p.call_mode_source = st.status, st.source, st.call_mode, st.call_mode_source
        p.note, p.note_until = st.note, st.note_until
        if changed:
            p.changed_at = now
        changed = changed or note_changed
    # 교사가 직접 바꾸면 "응답 어려움"을 푼다(PLAN 3.1, 기본안 B6).
    teacher.unresponsive = False
    teacher.missed_streak = 0
    db.flush()
    if changed:
        queue_event(db, "presence.changed", public(teacher, st), events.everyone)


def set_status(db: Session, teacher: Teacher, status: str) -> State:
    cur = get(db, teacher.id)
    st = State(status, "manual", cur.call_mode, cur.call_mode_source, cur.note, cur.note_until)
    _save(db, teacher, st)
    return st


def set_call_mode(db: Session, teacher: Teacher, mode: str) -> State:
    """mode: FREE | DND | SCHEDULE(주간 설정이 아직 없으므로 FREE와 같다)."""
    cur = get(db, teacher.id)
    if mode == "SCHEDULE":
        st = State(cur.status, cur.source, "FREE", "default", cur.note, cur.note_until)
    else:
        st = State(cur.status, cur.source, mode, "instant", cur.note, cur.note_until)
    _save(db, teacher, st)
    if st.call_mode == "DND" and cur.call_mode != "DND":
        _close_pending_as_unavailable(db, teacher)
    return st


def set_note(db: Session, teacher: Teacher, text: str, until: datetime | None) -> State:
    """상태 메시지. 빈 문자열이면 지운다. until이 지나면 스케줄러가 지운다(expire_notes)."""
    cur = get(db, teacher.id)
    text = " ".join(text.split())
    st = State(cur.status, cur.source, cur.call_mode, cur.call_mode_source, text, until if text else None)
    _save(db, teacher, st)
    return st


def expire_notes(db: Session) -> int:
    """기한이 지난 상태 메시지를 지우고 알린다. 스케줄러가 1초마다 부른다."""
    now = clock.now()
    rows = db.scalars(select(Presence).where(Presence.note_until.is_not(None), Presence.note_until <= now)).all()
    for p in rows:
        p.note, p.note_until = "", None
        teacher = db.get(Teacher, p.teacher_id)
        queue_event(db, "presence.changed", public(teacher, get(db, teacher.id)), events.everyone)
    if rows:
        db.flush()
    return len(rows)


def _close_pending_as_unavailable(db: Session, teacher: Teacher) -> None:
    """방해 금지가 되는 순간 대기 호출은 UNAVAILABLE(무응답 횟수에 넣지 않음, PLAN 3.1.1)."""
    from app.services.calls import notify_closed

    now = clock.now()
    ids = db.scalars(select(Call.id).where(Call.teacher_id == teacher.id, Call.status == "PENDING")).all()
    for cid in ids:
        res = db.execute(
            update(Call)
            .where(Call.id == cid, Call.status == "PENDING")
            .values(status="UNAVAILABLE", responded_at=now, next_escalation_at=None, next_announce_at=None)
        )
        if res.rowcount == 1:
            notify_closed(db, db.get(Call, cid))
