"""학급 전자칠판: 칠판이 볼 내용(snapshot), 상태 보고, 교직원용 목록, 교시 경계 알림. docs/EBOARD_PLAN.md 7~9장."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.db import queue_event
from app.models import Classroom, ClassroomState, Device
from app.services import announcements, classday, events, neis, site
from app.services import student_calls as sc_service


def ref(room: Classroom) -> dict:
    return {"id": room.id, "grade": room.grade, "class_no": room.class_no, "label": room.label}


def board_view(db: Session, room: Classroom, now: datetime | None = None) -> dict:
    """칠판 snapshot(GET /classroom/today, SSE snapshot). 서버 시각을 함께 보내 칠판이 초를 보정한다."""
    now = now or clock.now()
    today = now.astimezone(clock.TZ).date()
    return {
        "server_time": now.isoformat(),
        "site": site.public(db, room.school_id),
        "classroom": ref(room),
        "day": classday.state_for(db, room, now).to_dict(),
        "announcements": announcements.active_for(db, room, now),
        "student_calls": sc_service.open_for_classroom(db, room.id),
        "meal": neis.cached(db, room.school_id, "meal", today.isoformat()) or [],
        "schedule": neis.upcoming_schedule(db, room.school_id, today),
    }


def online_ids() -> set[int]:
    return {s.device_id for s in events.broker.subscribers() if s.kind == "classroom" and not s.closed}


def state_dict(dev: Device, st: ClassroomState | None, online: bool) -> dict:
    return {
        "device_id": dev.id, "label": dev.label, "online": online,
        "last_seen_at": dev.last_seen_at.isoformat() if dev.last_seen_at else None,
        "mode": st.mode if st else None, "overlay_ok": st.overlay_ok if st else None,
        "app_version": st.app_version if st else None, "screen": st.screen if st else None,
        "reported_at": st.reported_at.isoformat() if st else None,
    }


def staff_list(db: Session, school_id: int) -> list[dict]:
    """학년별·학급별 칠판 목록과 상태(교직원 화면)."""
    online = online_ids()
    devs = db.scalars(select(Device).where(Device.school_id == school_id, Device.kind == "classroom",
                                           Device.revoked_at.is_(None))).all()
    by_room: dict[int, list[Device]] = {}
    for d in devs:
        if d.classroom_id is not None:
            by_room.setdefault(d.classroom_id, []).append(d)
    states = {s.device_id: s for s in db.scalars(select(ClassroomState)).all()}
    out = []
    for room in db.scalars(select(Classroom).where(Classroom.active.is_(True), Classroom.school_id == school_id)
                           .order_by(Classroom.grade, Classroom.class_no)).all():
        boards = [state_dict(d, states.get(d.id), d.id in online) for d in by_room.get(room.id, [])]
        out.append({**ref(room), "boards": boards, "online": any(b["online"] for b in boards)})
    return out


def report_status(db: Session, dev: Device, mode: str, overlay_ok: bool, app_version: str, screen: str) -> None:
    st = db.get(ClassroomState, dev.id)
    now = clock.now()
    changed = st is None or (st.mode, st.overlay_ok, st.app_version, st.screen) != (mode, overlay_ok, app_version, screen)
    if st is None:
        st = ClassroomState(device_id=dev.id, mode=mode, overlay_ok=overlay_ok, app_version=app_version,
                            screen=screen, reported_at=now)
        db.add(st)
    else:
        st.mode, st.overlay_ok, st.app_version, st.screen, st.reported_at = mode, overlay_ok, app_version, screen, now
    if changed:
        publish_status(db, dev, st, online=True)


def publish_status(db: Session, dev: Device, st: ClassroomState | None, online: bool) -> None:
    queue_event(db, "classroom.status", {"classroom_id": dev.classroom_id, **state_dict(dev, st, online)},
                events.staff(dev.school_id))


# 칠판마다 지난번 보낸 교시 상태. 바뀐 칠판에만 classroom.phase를 보낸다(메모리, 재시작하면 한 번 다시 보냄).
_last_phase: dict[int, tuple] = {}


def publish_phases(db: Session) -> int:
    """교시 경계를 지나면 그 학급 칠판에 새 하루 진행 상태를 보낸다. 스케줄러가 부른다."""
    rooms_online = {s.classroom_id for s in events.broker.subscribers() if s.kind == "classroom" and not s.closed}
    if not rooms_online:
        return 0
    now = clock.now()
    n = 0
    for room in db.scalars(select(Classroom).where(Classroom.id.in_(rooms_online))).all():
        st = classday.state_for(db, room, now)
        sig = (now.astimezone(clock.TZ).date(), st.phase, st.current.period_no if st.current else None,
               st.next_class.period_no if st.next_class else None)
        if _last_phase.get(room.id) == sig:
            continue
        _last_phase[room.id] = sig
        queue_event(db, "classroom.phase", {"server_time": now.isoformat(), "day": st.to_dict()},
                    events.classroom_boards(room.id))
        n += 1
    return n


def reset_cache() -> None:
    _last_phase.clear()
