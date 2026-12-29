"""SSE와 polling 대체. PLAN 5.1.

연결 직후 snapshot 1건, 이후 변경 이벤트. 재연결하면 snapshot을 다시 받으므로 재전송은 없다.
20초마다 주석 줄 keepalive. 구독 범위:
  board/monitor: 자기 교무실의 교사 상태와 대기 호출
  teacher: 자기 상태와 오늘 호출
  kiosk/student/admin: 전체 현황, 자리 배치, 자기가 만든 대기 호출
"""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.api import duties as duty_api
from app.api.auth import Auth, require
from app.config import get_settings
from app.db import get_session, session_scope
from app.models import Call, Classroom, ClassroomState, Device, Office, Seat, Teacher
from app.services import calls as call_service
from app.services.escalation import LEVEL_MONITOR
from app.services import policy
from app.services import presence as presence_service
from app.services import waitlist as waitlist_service
from app.services import classrooms as classroom_service
from app.services import student_calls as student_call_service
from app.services.events import CLOSE, Subscriber, broker

router = APIRouter(tags=["실시간"])
KEEPALIVE_S = 20


def _layouts(db: Session, office_ids: list[int]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {str(i): [] for i in office_ids}
    for s in db.scalars(select(Seat).where(Seat.office_id.in_(office_ids)).order_by(Seat.id)).all():
        out[str(s.office_id)].append(
            {"id": s.id, "teacher_id": s.teacher_id, "label": s.label, "x": s.x, "y": s.y, "w": s.w, "h": s.h, "rot": s.rot}
        )
    return out


def build_snapshot(db: Session, dev: Device) -> dict:
    now = clock.now()
    sid = dev.school_id  # 자기 학교 자료만(T1)
    offices = db.scalars(select(Office).where(Office.school_id == sid, Office.active.is_(True)).order_by(Office.name)).all()
    teachers = db.scalars(select(Teacher).where(Teacher.school_id == sid, Teacher.active.is_(True))
                          .order_by(Teacher.name)).all()
    snap: dict = {"server_time": now.isoformat(), "device_kind": dev.kind,
                  "rules": policy.public(db, get_settings(), sid)}
    lv = presence_service.live(db, sid, get_settings())

    if dev.kind in ("office_monitor", "board"):
        office = db.get(Office, dev.office_id)
        mine = [t for t in teachers if t.office_id == dev.office_id]
        ids = {t.id for t in mine}
        pending = db.scalars(
            select(Call).where(Call.status == "PENDING").order_by(Call.created_at)
        ).all()
        by_id = {t.id: t for t in mine}
        snap["office"] = {"id": office.id, "name": office.name} if office else None
        snap["tts_engine"] = get_settings().TTS_ENGINE
        snap["teachers"] = [lv.public(t, presence_service.get(db, t.id)) for t in mine]
        # 교무실 화면은 화면 단계(PC·휴대폰에 응답이 없을 때)에 온 호출만 보인다(PLAN 3.3).
        snap["calls"] = [
            call_service.to_dict(c, by_id[c.teacher_id])
            for c in pending
            if c.teacher_id in ids and c.level >= LEVEL_MONITOR
        ]
        snap["layouts"] = _layouts(db, [dev.office_id]) if dev.office_id else {}
        return snap

    if dev.kind == "classroom":
        room = db.get(Classroom, dev.classroom_id) if dev.classroom_id else None
        if room is None:
            return {**snap, "classroom": None}
        return {**snap, **classroom_service.board_view(db, room, now), "device_kind": dev.kind}

    if dev.kind in ("teacher_agent", "teacher_web", "teacher_app"):
        t = db.get(Teacher, dev.teacher_id)
        day_start = clock.local_midnight_utc(clock.local_now().date())
        calls = db.scalars(
            select(Call).where(Call.teacher_id == dev.teacher_id, Call.created_at >= day_start)
            .order_by(Call.created_at.desc())
        ).all()
        snap["teacher"] = lv.public(t, presence_service.get(db, t.id)) if t else None
        snap["calls"] = [call_service.to_dict(c, t) for c in calls]
        snap["waitlist"] = waitlist_service.list_for(db, t.id) if t else []
        snap["student_calls"] = student_call_service.today_for(db, dev.teacher_id, dev.id)
        return snap

    # kiosk, student_web
    snap["home_office_id"] = dev.office_id
    snap["offices"] = [{"id": o.id, "name": o.name, "location": o.location} for o in offices]
    snap["duties"] = duty_api.list_duties(db, sid)
    snap["teachers"] = [lv.public(t, presence_service.get(db, t.id)) for t in teachers]
    snap["layouts"] = _layouts(db, [o.id for o in offices])
    mine_q = select(Call).where(Call.status == "PENDING", Call.origin_device_id == dev.id)
    snap["calls"] = [
        call_service.to_dict(c, db.get(Teacher, c.teacher_id), with_student=dev.kind != "kiosk")
        for c in db.scalars(mine_q).all()
    ]
    return snap


def _sse(event: str, data: dict) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


@router.get("/snapshot", summary="SSE snapshot과 같은 내용(polling 대체)")
def snapshot(auth: Auth = Depends(require()), db: Session = Depends(get_session)) -> dict:
    return build_snapshot(db, auth.device)


@router.get("/stream", summary="SSE 스트림(연결 직후 snapshot)")
async def stream(request: Request, auth: Auth = Depends(require())) -> StreamingResponse:
    dev = auth.device
    sub = Subscriber(
        device_id=dev.id, kind=dev.kind, teacher_id=dev.teacher_id, office_id=dev.office_id,
        loop=asyncio.get_running_loop(), classroom_id=dev.classroom_id, student_id=dev.student_id,
        school_id=dev.school_id,
    )
    broker.subscribe(sub)  # snapshot보다 먼저 구독해야 그 사이의 변경을 놓치지 않는다.

    def _snap() -> dict:
        with session_scope() as db:
            d = db.get(Device, dev.id)
            return build_snapshot(db, d)

    first = await asyncio.to_thread(_snap)

    def _board_online(online: bool) -> None:
        """전자칠판이 붙거나 끊기면 교직원 화면의 칠판 목록을 바로 갱신한다(명세 8: 상태 변경 → 관리 화면)."""
        with session_scope() as db:
            d = db.get(Device, dev.id)
            classroom_service.publish_status(db, d, db.get(ClassroomState, dev.id), online)

    if dev.kind == "classroom":
        await asyncio.to_thread(_board_online, True)

    async def gen():
        try:
            yield _sse("snapshot", first)
            while True:
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(sub.queue.get(), timeout=KEEPALIVE_S)
                except TimeoutError:
                    yield b": keepalive\n\n"
                    continue
                if item is CLOSE:
                    break
                event, data = item
                yield _sse(event, data)
        finally:
            sub.closed = True
            broker.unsubscribe(sub)
            if dev.kind == "classroom":
                await asyncio.to_thread(_board_online, broker.connected(lambda s: s.device_id == dev.id))

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
