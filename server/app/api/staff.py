"""교직원 화면 API: 학생 호출, 공지, 칠판 목록(docs/EBOARD_PLAN.md 8~9장).

교사 기기(웹·앱·PC 앱)와 관리자 기기가 쓴다. 학생 호출·공지는 모든 선생님이 쓴다(사용자 답 2026-12-01).
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.api.auth import STAFF_KINDS, Auth, can_admin, require
from app.config import Settings, get_settings
from app.db import get_session
from app.errors import ApiError
from app.models import Announcement, CallPlace, Classroom, StudentCall, Teacher
from app.schemas import Strict
from app.services import announcements as ann_service
from app.services import audit, classrooms, events, policy, site, studentid, tenancy
from app.services import student_calls as sc_service

router = APIRouter(prefix="/staff", tags=["교직원"])
STAFF = require(*STAFF_KINDS)


def _caller(db: Session, auth: Auth) -> tuple[Teacher | None, str]:
    t = db.get(Teacher, auth.device.teacher_id) if auth.device.teacher_id else None
    return t, (t.name if t else "관리자")


# ── 기본 정보 ──────────────────────────────────────
@router.get("/meta", summary="교직원 화면에 필요한 목록(호출 장소, 학급, 학교 정보)")
def meta(auth: Auth = Depends(STAFF), db: Session = Depends(get_session)) -> dict:
    t, name = _caller(db, auth)
    sid = tenancy.school_of(db, auth.device)
    places = db.scalars(select(CallPlace).where(CallPlace.active.is_(True), CallPlace.school_id == sid)
                        .order_by(CallPlace.sort, CallPlace.id)).all()
    rooms = db.scalars(select(Classroom).where(Classroom.active.is_(True), Classroom.school_id == sid)
                       .order_by(Classroom.grade, Classroom.class_no)).all()
    return {
        "site": site.public(db, sid),
        "me": {"teacher_id": t.id if t else None, "name": name, "can_admin": can_admin(db, auth.device)},
        "places": [{"id": p.id, "name": p.name} for p in places],
        "office_place": sc_service.resolve_place(db, sid, None, t)[1] if t else None,
        "classrooms": [classrooms.ref(r) for r in rooms],
    }


# ── 학생 호출 ──────────────────────────────────────
@router.get("/students/{student_id}", summary="학번으로 학년·반·번호와 칠판 연결 확인")
def student(student_id: str, auth: Auth = Depends(STAFF), db: Session = Depends(get_session),
            settings: Settings = Depends(get_settings)) -> dict:
    no = studentid.parse(policy.for_school(db, settings, auth.school_id), student_id)
    room = sc_service.find_classroom(db, tenancy.school_of(db, auth.device), no)
    online = events.broker.connected(events.classroom_boards(room.id))
    return {"student_id": no.student_id, "grade": no.grade, "class_no": no.class_no, "number": no.number,
            "classroom_id": room.id, "board_online": online}


class StudentCallIn(Strict):
    student_id: str = Field(min_length=1, max_length=20)
    place_id: int | None = None  # 비우면 부르는 선생님의 교무실(교사별)


@router.post("/student-calls", status_code=201, summary="학생 호출 보내기")
def create_call(body: StudentCallIn, auth: Auth = Depends(STAFF), db: Session = Depends(get_session),
                settings: Settings = Depends(get_settings)) -> dict:
    no = studentid.parse(policy.for_school(db, settings, auth.school_id), body.student_id)
    t, name = _caller(db, auth)
    c = sc_service.create(db, settings, school_id=tenancy.school_of(db, auth.device), origin=auth.device, caller=t, caller_name=name, no=no, place_id=body.place_id)
    audit.record(db, "student_call.created", f"student_call:{c.id}", {"student_id": c.student_id}, auth.device.id)
    return sc_service.to_dict(c, db.get(Classroom, c.classroom_id))


@router.get("/student-calls", summary="오늘 내가 보낸 학생 호출")
def list_calls(auth: Auth = Depends(STAFF), db: Session = Depends(get_session)) -> list[dict]:
    return sc_service.today_for(db, auth.device.teacher_id, auth.device.id)


def _own_call(db: Session, auth: Auth, call_id: str) -> StudentCall:
    c = db.get(StudentCall, call_id)
    if c is None:
        raise ApiError(404, "not_found", "호출을 찾을 수 없습니다.")
    mine = (c.teacher_id is not None and c.teacher_id == auth.device.teacher_id) or c.origin_device_id == auth.device.id
    if not mine and not can_admin(db, auth.device):
        raise ApiError(403, "forbidden", "내가 보낸 호출만 바꿀 수 있습니다.")
    return c


@router.post("/student-calls/{call_id}/cancel", summary="학생 호출 취소")
def cancel_call(call_id: str, auth: Auth = Depends(STAFF), db: Session = Depends(get_session)) -> dict:
    _own_call(db, auth, call_id)
    return sc_service.to_dict(sc_service.finish(db, call_id, cancel=True))


@router.post("/student-calls/{call_id}/done", summary="학생이 왔어요(호출 끝)")
def done_call(call_id: str, auth: Auth = Depends(STAFF), db: Session = Depends(get_session)) -> dict:
    _own_call(db, auth, call_id)
    return sc_service.to_dict(sc_service.finish(db, call_id, cancel=False))


# ── 칠판 목록 ──────────────────────────────────────
@router.get("/classrooms", summary="학년별·학급별 전자칠판 목록과 상태")
def list_classrooms(auth: Auth = Depends(STAFF), db: Session = Depends(get_session)) -> list[dict]:
    return classrooms.staff_list(db, tenancy.school_of(db, auth.device))


# ── 공지 ───────────────────────────────────────────
class AnnouncementIn(Strict):
    title: str = Field(min_length=1, max_length=60)
    body: str = Field(default="", max_length=1000)
    scope: Literal["school", "grade", "class"]
    grade: int | None = None
    class_no: int | None = None
    starts_at: datetime | None = None  # 비우면 지금
    ends_at: datetime | None = None  # 비우면 그날 끝(서울)


def _period(body: AnnouncementIn) -> tuple[datetime, datetime]:
    now = clock.now()
    start = body.starts_at or now
    if body.ends_at is not None:
        end = body.ends_at
    else:
        day = start.astimezone(clock.TZ).date()
        end = datetime.combine(day, time(0), tzinfo=clock.TZ) + timedelta(days=1)
    if start.tzinfo is None or end.tzinfo is None:
        raise ApiError(400, "wrong_period", "게시 기간에 시간대가 필요합니다.")
    if end <= start:
        raise ApiError(400, "wrong_period", "게시 끝 시각이 시작보다 뒤여야 합니다.")
    if end <= now:
        raise ApiError(400, "wrong_period", "이미 지난 기간입니다.")
    return start, end


@router.get("/announcements", summary="공지 목록(게시 중·예약·최근 지난 것)")
def list_announcements(auth: Auth = Depends(STAFF), db: Session = Depends(get_session)) -> list[dict]:
    since = clock.now() - timedelta(days=14)
    sid = tenancy.school_of(db, auth.device)
    rows = db.scalars(select(Announcement).where(Announcement.deleted_at.is_(None), Announcement.ends_at > since,
                                                 Announcement.school_id == sid)
                      .order_by(Announcement.starts_at.desc())).all()
    return [ann_service.to_dict(a) for a in rows]


@router.post("/announcements", status_code=201, summary="공지 게시")
def create_announcement(body: AnnouncementIn, auth: Auth = Depends(STAFF), db: Session = Depends(get_session)) -> dict:
    sid = tenancy.school_of(db, auth.device)
    grade, class_no = ann_service.validate_target(db, sid, body.scope, body.grade, body.class_no)
    start, end = _period(body)
    t, name = _caller(db, auth)
    a = Announcement(school_id=sid, title=body.title.strip(), body=body.body.strip(), author_teacher_id=t.id if t else None,
                     author_device_id=auth.device.id, author_name=name, scope=body.scope, grade=grade,
                     class_no=class_no, starts_at=start, ends_at=end, created_at=clock.now())
    db.add(a)
    db.flush()
    ann_service.publish_for_targets(db, a.school_id, a.scope, a.grade, a.class_no)
    audit.record(db, "announcement.created", f"announcement:{a.id}", {"scope": a.scope}, auth.device.id)
    return ann_service.to_dict(a)


def _own_announcement(db: Session, auth: Auth, ann_id: int) -> Announcement:
    a = db.get(Announcement, ann_id)
    if a is None or a.deleted_at is not None or a.school_id != tenancy.school_of(db, auth.device):
        raise ApiError(404, "not_found", "공지를 찾을 수 없습니다.")
    mine = a.author_teacher_id is not None and a.author_teacher_id == auth.device.teacher_id
    if not mine and a.author_device_id != auth.device.id and not can_admin(db, auth.device):
        raise ApiError(403, "forbidden", "작성한 선생님과 관리자만 바꿀 수 있습니다.")
    return a


@router.put("/announcements/{ann_id}", summary="공지 수정")
def update_announcement(ann_id: int, body: AnnouncementIn, auth: Auth = Depends(STAFF),
                        db: Session = Depends(get_session)) -> dict:
    a = _own_announcement(db, auth, ann_id)
    old = (a.scope, a.grade, a.class_no)
    grade, class_no = ann_service.validate_target(db, a.school_id, body.scope, body.grade, body.class_no)
    start, end = _period(body)
    a.title, a.body, a.scope, a.grade, a.class_no = body.title.strip(), body.body.strip(), body.scope, grade, class_no
    a.starts_at, a.ends_at = start, end
    db.flush()
    ann_service.publish_for_targets(db, a.school_id, *old)
    ann_service.publish_for_targets(db, a.school_id, a.scope, a.grade, a.class_no)
    return ann_service.to_dict(a)


@router.delete("/announcements/{ann_id}", summary="공지 내리기")
def delete_announcement(ann_id: int, auth: Auth = Depends(STAFF), db: Session = Depends(get_session)) -> dict:
    a = _own_announcement(db, auth, ann_id)
    a.deleted_at = clock.now()
    db.flush()
    ann_service.publish_for_targets(db, a.school_id, a.scope, a.grade, a.class_no)
    audit.record(db, "announcement.deleted", f"announcement:{a.id}", {}, auth.device.id)
    return {"ok": True}
