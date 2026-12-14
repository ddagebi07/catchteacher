"""관리 화면: 학급, 호출 장소, 학교 정보(site_settings), 학급 수업 장소, NEIS(docs/EBOARD_PLAN.md 8장).

학교마다 다른 값은 모두 여기서 정한다(사용자 지시 2026-12-01: 어떤 정보도 하드코딩하지 않는다).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.auth import Auth, require_admin
from app.config import Settings, get_settings
from app.db import get_session
from app.errors import ApiError
from app import clock
from app.models import CallPlace, Classroom, LessonPlace
from app.schemas import Strict
from app.services import audit, neis, site, tenancy

router = APIRouter(prefix="/admin", tags=["전자칠판(관리자)"])
ADMIN = require_admin()


# ── 학급 ───────────────────────────────────────────
class ClassroomIn(Strict):
    grade: int = Field(ge=1, le=9)
    class_no: int = Field(ge=1, le=99)
    active: bool = True
    homeroom_teacher_id: int | None = None


class ClassroomsIn(Strict):
    classrooms: list[ClassroomIn] = Field(max_length=300)


def _rooms(db: Session, sid: int) -> list[dict]:
    return [{"id": r.id, "grade": r.grade, "class_no": r.class_no, "label": r.label, "active": r.active,
             "homeroom_teacher_id": r.homeroom_teacher_id}
            for r in db.scalars(select(Classroom).where(Classroom.school_id == sid)
                                .order_by(Classroom.grade, Classroom.class_no)).all()]


def _sid(db: Session, auth: Auth) -> int:
    return tenancy.school_of(db, auth.device)


def _my_room(db: Session, auth: Auth, classroom_id: int) -> Classroom:
    room = db.get(Classroom, classroom_id)
    if room is None or room.school_id != _sid(db, auth):
        raise ApiError(404, "not_found", "학급을 찾을 수 없습니다.")
    return room


@router.get("/classrooms", summary="학급 목록")
def get_classrooms(auth: Auth = Depends(ADMIN), db: Session = Depends(get_session)) -> list[dict]:
    return _rooms(db, _sid(db, auth))


@router.put("/classrooms", summary="학급 저장(목록에 없는 학급은 끔, 지우지 않음)")
def put_classrooms(body: ClassroomsIn, auth: Auth = Depends(ADMIN), db: Session = Depends(get_session)) -> list[dict]:
    sid = _sid(db, auth)
    seen: set[tuple[int, int]] = set()
    for c in body.classrooms:
        if (c.grade, c.class_no) in seen:
            raise ApiError(400, "duplicate_classroom", f"{c.grade}학년 {c.class_no}반이 두 번 있습니다.")
        seen.add((c.grade, c.class_no))
        if c.homeroom_teacher_id is not None and tenancy.teacher_in(db, sid, c.homeroom_teacher_id) is None:
            raise ApiError(400, "wrong_teacher", "담임 선생님을 다시 고르세요.")
    existing = {(r.grade, r.class_no): r for r in db.scalars(select(Classroom).where(Classroom.school_id == sid)).all()}
    for c in body.classrooms:
        r = existing.get((c.grade, c.class_no))
        if r is None:
            db.add(Classroom(school_id=sid, grade=c.grade, class_no=c.class_no, label=f"{c.grade}-{c.class_no}", active=c.active,
                             homeroom_teacher_id=c.homeroom_teacher_id))
        else:
            r.active, r.homeroom_teacher_id = c.active, c.homeroom_teacher_id
    for key, r in existing.items():
        if key not in seen:
            r.active = False
    db.flush()
    audit.record(db, "classrooms.saved", "classrooms", {"count": len(body.classrooms)}, auth.device.id)
    return _rooms(db, sid)


# ── 학급 수업 장소(특별실 등) ───────────────────────
class LessonPlaceIn(Strict):
    weekday: int = Field(ge=1, le=7)
    period_no: int = Field(ge=1, le=30)
    place: str = Field(min_length=1, max_length=50)


class LessonPlacesIn(Strict):
    places: list[LessonPlaceIn] = Field(max_length=100)


@router.get("/classrooms/{classroom_id}/places", summary="학급의 요일·교시별 수업 장소")
def get_places(classroom_id: int, auth: Auth = Depends(ADMIN), db: Session = Depends(get_session)) -> list[dict]:
    _my_room(db, auth, classroom_id)
    return [{"weekday": p.weekday, "period_no": p.period_no, "place": p.place}
            for p in db.scalars(select(LessonPlace).where(LessonPlace.classroom_id == classroom_id)
                                .order_by(LessonPlace.weekday, LessonPlace.period_no)).all()]


@router.put("/classrooms/{classroom_id}/places", summary="학급의 수업 장소 저장(전체 바꾸기). 없는 칸은 그 학급 교실")
def put_places(classroom_id: int, body: LessonPlacesIn, auth: Auth = Depends(ADMIN),
               db: Session = Depends(get_session)) -> list[dict]:
    _my_room(db, auth, classroom_id)
    slots = {(p.weekday, p.period_no) for p in body.places}
    if len(slots) != len(body.places):
        raise ApiError(400, "duplicate_slot", "같은 요일·교시가 두 번 있습니다.")
    db.execute(delete(LessonPlace).where(LessonPlace.classroom_id == classroom_id))
    for p in body.places:
        db.add(LessonPlace(classroom_id=classroom_id, weekday=p.weekday, period_no=p.period_no, place=p.place.strip()))
    db.flush()
    return get_places(classroom_id, auth, db)


# ── 호출 장소 ──────────────────────────────────────
class CallPlaceIn(Strict):
    id: int | None = None
    name: str = Field(min_length=1, max_length=50)
    active: bool = True


class CallPlacesIn(Strict):
    places: list[CallPlaceIn] = Field(max_length=50)


def _call_places(db: Session, sid: int) -> list[dict]:
    return [{"id": p.id, "name": p.name, "active": p.active}
            for p in db.scalars(select(CallPlace).where(CallPlace.school_id == sid)
                                .order_by(CallPlace.sort, CallPlace.id)).all()]


@router.get("/call-places", summary="학생 호출 장소(교무실 말고)")
def get_call_places(auth: Auth = Depends(ADMIN), db: Session = Depends(get_session)) -> list[dict]:
    return _call_places(db, _sid(db, auth))


@router.put("/call-places", summary="학생 호출 장소 저장. 목록에서 빠진 장소는 끔(지난 호출 기록 보존)")
def put_call_places(body: CallPlacesIn, auth: Auth = Depends(ADMIN), db: Session = Depends(get_session)) -> list[dict]:
    sid = _sid(db, auth)
    existing = {p.id: p for p in db.scalars(select(CallPlace).where(CallPlace.school_id == sid)).all()}
    kept: set[int] = set()
    for i, p in enumerate(body.places):
        row = existing.get(p.id) if p.id is not None else None
        if row is None:
            db.add(CallPlace(school_id=sid, name=p.name.strip(), sort=i, active=p.active))
        else:
            row.name, row.sort, row.active = p.name.strip(), i, p.active
            kept.add(row.id)
    for pid, row in existing.items():
        if pid not in kept:
            row.active = False
    db.flush()
    return _call_places(db, sid)


# ── 학교 정보 ──────────────────────────────────────
class SiteIn(Strict):
    service_name: str | None = Field(default=None, max_length=50)
    school_name: str | None = Field(default=None, max_length=50)
    neis_office_code: str | None = Field(default=None, max_length=10)
    neis_school_code: str | None = Field(default=None, max_length=20)
    board_display: dict[str, Any] | None = None


@router.get("/site", summary="학교 정보와 NEIS 상태")
def get_site(auth: Auth = Depends(ADMIN), db: Session = Depends(get_session),
             settings: Settings = Depends(get_settings)) -> dict:
    sid = _sid(db, auth)
    return {**site.get_all(db, sid), "neis_key_set": bool(settings.NEIS_API_KEY),
            "neis_enabled": neis.enabled(db, settings, sid)}


@router.put("/site", summary="학교 정보 저장")
def put_site(body: SiteIn, auth: Auth = Depends(ADMIN), db: Session = Depends(get_session),
             settings: Settings = Depends(get_settings)) -> dict:
    values = {k: (v.strip() if isinstance(v, str) else v) for k, v in body.model_dump(exclude_none=True).items()}
    site.update(db, _sid(db, auth), values)
    audit.record(db, "site.saved", "site", {"keys": sorted(values)}, auth.device.id)
    return get_site(auth, db, settings)


@router.get("/neis/schools", summary="NEIS에서 학교 찾기(교육청·학교 코드)")
def neis_schools(name: str = Query(min_length=2, max_length=50), _: Auth = Depends(ADMIN),
                 settings: Settings = Depends(get_settings)) -> list[dict]:
    try:
        return neis.find_school(settings, name)
    except neis.NeisError as e:
        raise ApiError(502, "neis_failed", f"NEIS에서 찾지 못했습니다: {e}") from e


@router.post("/neis/refresh", summary="NEIS 급식·학사일정 지금 가져오기")
def neis_refresh(auth: Auth = Depends(ADMIN), db: Session = Depends(get_session),
                 settings: Settings = Depends(get_settings)) -> dict:
    try:
        return neis.refresh(db, settings, _sid(db, auth), clock.local_now().date())
    except neis.NeisError as e:
        raise ApiError(502, "neis_failed", f"NEIS에서 가져오지 못했습니다: {e}") from e
