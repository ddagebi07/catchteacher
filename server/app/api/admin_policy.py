"""관리 화면: 학교별 운영 규칙(services/policy.py)과 학교 등록 코드(services/joincode.py). 사용자 지시 2026-12-29."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.auth import Auth, require_admin
from app.config import Settings, get_settings
from app.db import get_session, queue_event
from app.errors import ApiError
from app.schemas import Strict
from app.security import format_pair_code
from app.services import audit, events, joincode, policy
from app.services import presence as presence_service

router = APIRouter(prefix="/admin", tags=["학교별 규칙(관리자)"])
ADMIN = require_admin()


@router.get("/policy", summary="학교별 운영 규칙(values: 학교가 정한 값, defaults: 서버 기본값)")
def get_policy(auth: Auth = Depends(ADMIN), db: Session = Depends(get_session),
               settings: Settings = Depends(get_settings)) -> dict:
    return policy.admin_view(db, settings, auth.school_id)


@router.put("/policy", summary="학교별 운영 규칙 저장(전체 바꾸기, null은 서버 기본값)")
def put_policy(body: policy.Policy, auth: Auth = Depends(ADMIN), db: Session = Depends(get_session),
               settings: Settings = Depends(get_settings)) -> dict:
    try:
        policy.save(db, settings, auth.school_id, body)
    except ValueError as e:
        raise ApiError(400, "invalid_policy", str(e)) from e
    audit.record(db, "policy.saved", f"school:{auth.school_id}", body.model_dump(exclude_none=True), auth.device.id)
    presence_service.refresh_all(db, settings)  # 일과시간이 바뀌었을 수 있다
    queue_event(db, "roster.changed", {}, events.school(auth.school_id))  # 화면이 snapshot(rules)을 다시 읽는다
    return policy.admin_view(db, settings, auth.school_id)


class JoinCodeIn(Strict):
    hours: int = Field(default=24, ge=1, le=168)


class JoinCodeStatus(BaseModel):
    expires_at: datetime | None  # 닫혀 있으면 null


class JoinCodeOut(BaseModel):
    code: str
    expires_at: datetime


@router.get("/join-code", response_model=JoinCodeStatus, summary="학교 등록 코드가 열려 있는지(코드는 다시 보여 주지 않음)")
def join_code_status(auth: Auth = Depends(ADMIN), db: Session = Depends(get_session)) -> JoinCodeStatus:
    return JoinCodeStatus(expires_at=joincode.expires_at(db, auth.school_id))


@router.post("/join-code", response_model=JoinCodeOut, status_code=201, summary="학교 등록 코드 열기(이전 코드는 바로 끝남)")
def open_join_code(body: JoinCodeIn, response: Response, auth: Auth = Depends(ADMIN),
                   db: Session = Depends(get_session)) -> JoinCodeOut:
    code, expires = joincode.open_code(db, auth.school_id, body.hours)
    audit.record(db, "join_code.opened", f"school:{auth.school_id}", {"hours": body.hours}, auth.device.id)
    response.headers["Cache-Control"] = "no-store"
    return JoinCodeOut(code=format_pair_code(code), expires_at=expires)


@router.delete("/join-code", response_model=JoinCodeStatus, summary="학교 등록 코드 닫기")
def close_join_code(auth: Auth = Depends(ADMIN), db: Session = Depends(get_session)) -> JoinCodeStatus:
    joincode.close(db, auth.school_id)
    audit.record(db, "join_code.closed", f"school:{auth.school_id}", None, auth.device.id)
    return JoinCodeStatus(expires_at=None)
