"""학교 목록과 학교 추가(한 서버에 여러 학교, docs/EBOARD_PLAN.md 10장 T1).

- GET /schools: 운영 중인 학교 이름(로그인 없이). 학교가 둘 이상일 때 학생 등록 화면이 학교를 고르게 한다.
- /admin/schools: 서버 운영자 기기만(관리자 기기 중 서버에서 `teachercall operator grant`로 정한 것).
  학교를 추가하면 그 학교의 관리자 기기 등록 코드를 한 번 보여 준다. 새 학교의 명단·시간표·설정은
  그 코드로 등록한 관리자 기기에서 한다(운영자는 다른 학교의 자료를 보지 않는다).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.auth import Auth, require_operator
from app.config import Settings, get_settings
from app.db import get_session
from app.errors import ApiError
from app.models import Device, School, Teacher
from app.schemas import Strict
from app.security import format_pair_code
from app.services import audit
from app.services.devices import issue_pair_code

router = APIRouter(tags=["학교"])
OPERATOR = require_operator()


class SchoolPublic(BaseModel):
    id: int
    name: str


class SchoolRow(BaseModel):
    id: int
    name: str
    active: bool
    teachers: int
    devices: int
    is_mine: bool


class SchoolCreate(Strict):
    name: str = Field(min_length=1, max_length=50)


class SchoolPatch(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=50)
    active: bool | None = None


class SchoolCreated(BaseModel):
    school: SchoolRow
    admin_code: str
    expires_at: datetime


def _clean(name: str) -> str:
    n = " ".join(name.split())
    if not n:
        raise ApiError(400, "invalid_request", "학교 이름을 입력하세요.")
    return n


def _unique(db: Session, name: str, except_id: int | None = None) -> None:
    q = select(School.id).where(School.name == name)
    if except_id is not None:
        q = q.where(School.id != except_id)
    if db.scalar(q) is not None:
        raise ApiError(409, "duplicate_name", f"'{name}' 학교가 이미 있습니다.")


def _rows(db: Session, auth: Auth) -> list[SchoolRow]:
    teachers = dict(db.execute(select(Teacher.school_id, func.count()).where(Teacher.active.is_(True))
                               .group_by(Teacher.school_id)).all())
    devices = dict(db.execute(select(Device.school_id, func.count()).where(Device.revoked_at.is_(None))
                              .group_by(Device.school_id)).all())
    return [SchoolRow(id=s.id, name=s.name, active=s.active, teachers=teachers.get(s.id, 0),
                      devices=devices.get(s.id, 0), is_mine=s.id == auth.school_id)
            for s in db.scalars(select(School).order_by(School.id)).all()]


@router.get("/schools", response_model=list[SchoolPublic], summary="운영 중인 학교(학생 등록에서 학교 고르기)")
def public_schools(db: Session = Depends(get_session)) -> list[SchoolPublic]:
    return [SchoolPublic(id=s.id, name=s.name)
            for s in db.scalars(select(School).where(School.active.is_(True)).order_by(School.name, School.id)).all()]


@router.get("/admin/schools", response_model=list[SchoolRow], summary="학교 목록(서버 운영자)")
def list_schools(auth: Auth = Depends(OPERATOR), db: Session = Depends(get_session)) -> list[SchoolRow]:
    return _rows(db, auth)


@router.post("/admin/schools", response_model=SchoolCreated, status_code=201, summary="학교 추가와 첫 관리자 기기 코드")
def add_school(
    body: SchoolCreate,
    response: Response,
    auth: Auth = Depends(OPERATOR),
    db: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> SchoolCreated:
    name = _clean(body.name)
    _unique(db, name)
    school = School(name=name, active=True)
    db.add(school)
    db.flush()
    code, row = issue_pair_code(db, "admin", school_id=school.id, ttl=timedelta(hours=settings.PAIR_CODE_TTL_H))
    audit.record(db, "school.added", f"school:{school.id}", None, auth.device.id)
    response.headers["Cache-Control"] = "no-store"
    mine = next(r for r in _rows(db, auth) if r.id == school.id)
    return SchoolCreated(school=mine, admin_code=format_pair_code(code), expires_at=row.expires_at)


@router.post("/admin/schools/{school_id}/admin-code", response_model=SchoolCreated, status_code=201,
             summary="그 학교의 관리자 기기 코드 다시 받기(서버 운영자)")
def admin_code(
    school_id: int,
    response: Response,
    auth: Auth = Depends(OPERATOR),
    db: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> SchoolCreated:
    school = db.get(School, school_id)
    if school is None or not school.active:
        raise ApiError(404, "not_found", "학교를 찾을 수 없습니다.")
    code, row = issue_pair_code(db, "admin", school_id=school.id, ttl=timedelta(hours=settings.PAIR_CODE_TTL_H))
    audit.record(db, "pair_code.issued", "admin", {"kind": "admin", "via": "operator", "school_id": school.id},
                 auth.device.id)
    response.headers["Cache-Control"] = "no-store"
    mine = next(r for r in _rows(db, auth) if r.id == school.id)
    return SchoolCreated(school=mine, admin_code=format_pair_code(code), expires_at=row.expires_at)


@router.patch("/admin/schools/{school_id}", response_model=list[SchoolRow], summary="학교 이름 바꾸기·끄기·켜기(서버 운영자)")
def patch_school(
    school_id: int, body: SchoolPatch, auth: Auth = Depends(OPERATOR), db: Session = Depends(get_session)
) -> list[SchoolRow]:
    school = db.get(School, school_id)
    if school is None:
        raise ApiError(404, "not_found", "학교를 찾을 수 없습니다.")
    if body.name is not None:
        name = _clean(body.name)
        _unique(db, name, school.id)
        school.name = name
    if body.active is False and school.id == auth.school_id:
        raise ApiError(409, "cannot_disable_own", "지금 쓰는 기기의 학교는 끌 수 없습니다.")
    if body.active is not None:
        school.active = body.active
    db.flush()
    audit.record(db, "school.changed", f"school:{school.id}", body.model_dump(exclude_none=True, exclude={"name"}),
                 auth.device.id)
    return _rows(db, auth)
