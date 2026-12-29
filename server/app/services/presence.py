"""교사 상태(PLAN 3.1).

재실(status)은 evaluate()가 정한다: 수동 전환(override) > 근무 시간 밖·휴일(AWAY) > 요일별 결근(AWAY, source absence) > 수업 교시(IN_CLASS) > 점심 > 노트북 신호.
점심(교시표의 kind=lunch)은 기본이 부재다(사용자 지시 2026-12-01). 식사 뒤 돌아오면 교사가 직접 '재실'을 누른다(수동 전환은 점심이
끝날 때까지). 노트북 프로그램이 PC 사용을 5분 보면 허용 여부를 묻는다(services/lunch_ask). 자동으로 재실이 되지는 않는다.
노트북 프로그램을 쓰지 않는 선생님(신호가 한 번도 없음)은 근무 시간의 수업 아닌 칸에서 재실로 본다
(사용자 지시 2026-12-01: 시간표에 맞춰 자동 전환). 수동 전환은 다음 교시 경계에서 끝나고 자동으로 돌아간다.
스케줄러가 10초마다 refresh_all()로 다시 계산하고, 바뀐 교사만 알린다.

호출 가능(call_mode)은 아직 즉시 전환 값만 쓴다(주간 설정은 이후 단계).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import clock
from app.db import queue_event
from app.config import Settings, get_settings
from app.models import AgentSignal, Call, Presence, PresenceOverride, Teacher
from app.services import events, policy
from app.services import schedule


@dataclass
class State:
    status: str
    source: str
    call_mode: str
    call_mode_source: str
    note: str = ""
    note_until: datetime | None = None

    def callable_for(self, teacher: Teacher) -> bool:
        # PLAN 3.1: status == PRESENT and call_mode == FREE
        return self.status == "PRESENT" and self.call_mode == "FREE"


DEFAULT = State(status="AWAY", source="hours", call_mode="FREE", call_mode_source="default")


def evaluate(
    now: datetime,
    override: PresenceOverride | None,
    ctx: schedule.Context,
    teaching: bool,
    signal: AgentSignal | None,
    settings: Settings,
    absent: bool = False,
) -> tuple[str, str]:
    """재실 판정(PLAN 3.1 표). 위에서부터 처음 맞는 규칙. (status, source)"""
    if override is not None and override.expires_at > now:
        return override.status, "manual"
    if not ctx.in_hours:
        return "AWAY", "hours"
    if absent:
        return "AWAY", "absence"  # 요일별 결근(사용자 지시 2026-12-01)
    if teaching:
        return "IN_CLASS", "schedule"
    if ctx.period is not None and ctx.period.kind == "lunch":
        return "AWAY", "lunch"  # 돌아왔는지는 PC 앱이 "호출을 허용하시겠어요?"로 묻는다(services/lunch_ask)
    if signal is None:
        # 노트북 프로그램을 쓰지 않는 선생님: 시간표대로(사용자 지시 2026-12-01)
        return "PRESENT", "schedule"
    age = (now - signal.received_at).total_seconds()
    if age > settings.HEARTBEAT_TIMEOUT_S or signal.suspended or signal.locked:
        return "AWAY", "agent"
    if signal.idle_seconds >= settings.IDLE_AWAY_S:
        return "AWAY", "agent"
    return "PRESENT", "agent"


def recompute(db: Session, teacher: Teacher, settings: Settings) -> State:
    """한 교사의 재실을 지금 다시 계산해 저장하고 알린다(관리자가 결근 설정을 바꾼 직후 등)."""
    cur = get(db, teacher.id)
    status, source = _evaluate_one(db, teacher, settings)
    st = State(status, source, cur.call_mode, cur.call_mode_source, cur.note, cur.note_until)
    _save(db, teacher, st, manual=False)
    return st


def get(db: Session, teacher_id: int) -> State:
    p = db.get(Presence, teacher_id)
    if p is None:
        return DEFAULT
    return State(p.status, p.source, p.call_mode, p.call_mode_source, p.note or "", p.note_until)


def shows_after_class(status: str, source: str, after_class: bool) -> bool:
    """쉬는 시간 '직전 교시 수업' 안내를 붙일지(사용자 지시 2026-12-01).
    재실 표기는 그대로 두고, 재실이 시간표로만 정해진 경우(노트북 신호·직접 전환이 없음)에만 붙인다.
    노트북 프로그램이 사용 중이라고 알리거나 선생님이 직접 재실을 눌렀으면 돌아오신 것이다."""
    return after_class and status == "PRESENT" and source == "schedule"


def public(teacher: Teacher, st: State, place: str | None = None, after_class: bool = False) -> dict:
    """학생·복도에 보여 주는 형태. 호출불가 이유는 공개하지 않는다(PLAN 3.1.1).
    place: 지금 수업하는 곳(시간표). 수업 중일 때만 내보낸다('1-1 수업 중', 사용자 지시 2026-12-01).
    after_class: 지금이 쉬는 시간이고 바로 앞 교시에 수업이 있었는지(schedule.after_class_ids)."""
    return {
        "id": teacher.id,
        "name": teacher.name,
        "office_id": teacher.office_id,
        "status": st.status,
        "call_mode": st.call_mode,
        "callable": st.callable_for(teacher),
        "note": st.note,
        "note_until": st.note_until.isoformat() if st.note_until else None,
        "class_place": place if st.status == "IN_CLASS" and place else None,
        "after_class": shows_after_class(st.status, st.source, after_class),
    }


@dataclass(frozen=True)
class Live:
    """지금 시각의 시간표 정보 중 화면에 함께 내보내는 것: 수업 장소, 직전 교시 수업 교사."""

    places: dict[int, str]
    after_class: set[int]

    def public(self, teacher: Teacher, st: State) -> dict:
        return public(teacher, st, self.places.get(teacher.id), teacher.id in self.after_class)


def live(db: Session, sid: int, settings: Settings | None = None) -> Live:
    """그 학교의 지금 시간표 정보(T1)."""
    s = policy.for_school(db, settings or get_settings(), sid)
    ctx = schedule.context(db, sid, clock.now(), s.WORK_START, s.WORK_END)
    return Live(schedule.class_places(db, ctx), schedule.after_class_ids(db, ctx))


# 마지막으로 알린 (수업 장소, 직전 교시 수업)(워커 1개라 메모리에 둔다). 재실 값이 그대로여도
# 연속 수업에서 학급이 바뀌거나 쉬는 시간이 끝나 안내가 사라지면 화면이 따라가게 한다.
_last_sent: dict[int, tuple[str | None, bool]] = {}


def _remember(teacher_id: int, shown: dict) -> tuple[str | None, bool]:
    key = (shown["class_place"], shown["after_class"])
    if key == (None, False):
        _last_sent.pop(teacher_id, None)
    else:
        _last_sent[teacher_id] = key
    return key


def _save(db: Session, teacher: Teacher, st: State, *, manual: bool = True, lv: Live | None = None) -> None:
    now = clock.now()
    p = db.get(Presence, teacher.id)
    if p is None:
        p = Presence(teacher_id=teacher.id, changed_at=now, **st.__dict__)
        db.add(p)
        changed = True
    else:
        changed = (p.status, p.source, p.call_mode) != (st.status, st.source, st.call_mode)
        note_changed = (p.note, p.note_until) != (st.note, st.note_until)
        p.status, p.source, p.call_mode, p.call_mode_source = st.status, st.source, st.call_mode, st.call_mode_source
        p.note, p.note_until = st.note, st.note_until
        if changed:
            p.changed_at = now
        changed = changed or note_changed
    db.flush()
    if changed:
        shown = (lv or live(db, teacher.school_id)).public(teacher, st)
        _remember(teacher.id, shown)
        queue_event(db, "presence.changed", shown, events.school(teacher.school_id))


def _evaluate_one(db: Session, teacher: Teacher, settings: Settings) -> tuple[str, str]:
    now = clock.now()
    settings = policy.for_school(db, settings, teacher.school_id)
    ctx = schedule.context(db, teacher.school_id, now, settings.WORK_START, settings.WORK_END)
    return evaluate(
        now,
        db.get(PresenceOverride, teacher.id),
        ctx,
        teacher.id in schedule.teaching_ids(db, ctx),
        db.get(AgentSignal, teacher.id),
        settings,
        teacher.id in schedule.absent_ids(db, ctx, now),
    )


def set_status(db: Session, teacher: Teacher, status: str, settings: Settings, device_id: int | None = None) -> State:
    """재실 수동 전환. PRESENT/AWAY는 다음 교시 경계까지, AUTO는 수동 전환을 지우고 시간표대로."""
    now = clock.now()
    ov = db.get(PresenceOverride, teacher.id)
    if status == "AUTO":
        if ov is not None:
            db.delete(ov)
    else:
        rules = policy.for_school(db, settings, teacher.school_id)
        exp = schedule.next_boundary(db, teacher.school_id, now, rules.WORK_START, rules.WORK_END)
        if ov is None:
            db.add(PresenceOverride(teacher_id=teacher.id, status=status, set_at=now, expires_at=exp,
                                    set_by_device_id=device_id))
        else:
            ov.status, ov.set_at, ov.expires_at, ov.set_by_device_id = status, now, exp, device_id
    db.flush()
    cur = get(db, teacher.id)
    new_status, source = _evaluate_one(db, teacher, settings)
    st = State(new_status, source, cur.call_mode, cur.call_mode_source, cur.note, cur.note_until)
    _save(db, teacher, st)
    return st


def override_until(db: Session, teacher_id: int) -> datetime | None:
    ov = db.get(PresenceOverride, teacher_id)
    return ov.expires_at if ov is not None and ov.expires_at > clock.now() else None


def refresh_all(db: Session, settings: Settings) -> int:
    """모든 활성 교사의 재실을 다시 계산한다. 값이 바뀐 교사만 저장하고 알린다. 바뀐 수를 돌려준다."""
    now = clock.now()
    for ov in db.scalars(select(PresenceOverride).where(PresenceOverride.expires_at <= now)).all():
        db.delete(ov)
    db.flush()
    overrides = {o.teacher_id: o for o in db.scalars(select(PresenceOverride)).all()}
    signals = {s.teacher_id: s for s in db.scalars(select(AgentSignal)).all()}
    n = 0
    for sid in db.scalars(select(Teacher.school_id).where(Teacher.active.is_(True)).distinct()).all():
        n += _refresh_school(db, settings, sid, now, overrides, signals)
    return n


def _refresh_school(db: Session, settings: Settings, sid: int, now: datetime, overrides: dict, signals: dict) -> int:
    """한 학교의 교사들(교시표·학사일정이 학교마다 다르다, T1)."""
    settings = policy.for_school(db, settings, sid)
    ctx = schedule.context(db, sid, now, settings.WORK_START, settings.WORK_END)
    teaching = schedule.teaching_ids(db, ctx)
    lv = Live(schedule.class_places(db, ctx), schedule.after_class_ids(db, ctx))
    absent = schedule.absent_ids(db, ctx, now)
    n = 0
    for t in db.scalars(select(Teacher).where(Teacher.school_id == sid, Teacher.active.is_(True))).all():
        status, source = evaluate(now, overrides.get(t.id), ctx, t.id in teaching, signals.get(t.id), settings, t.id in absent)
        cur = get(db, t.id)
        if db.get(Presence, t.id) is not None and (cur.status, cur.source) == (status, source):
            shown = lv.public(t, cur)
            before = _last_sent.get(t.id, (None, False))
            if _remember(t.id, shown) != before:
                queue_event(db, "presence.changed", shown, events.school(sid))
            continue
        _save(db, t, State(status, source, cur.call_mode, cur.call_mode_source, cur.note, cur.note_until),
              manual=False, lv=lv)
        n += 1
    return n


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
    lvs: dict[int, Live] = {}
    for p in rows:
        p.note, p.note_until = "", None
        teacher = db.get(Teacher, p.teacher_id)
        sid = teacher.school_id
        if sid not in lvs:
            lvs[sid] = live(db, sid)
        queue_event(db, "presence.changed", lvs[sid].public(teacher, get(db, teacher.id)), events.school(sid))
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
