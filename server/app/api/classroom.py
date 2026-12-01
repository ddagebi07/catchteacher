"""학급 전자칠판 기기의 API(docs/EBOARD_PLAN.md 9장). 칠판은 자기 학급 것만 보고 바꾼다."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy.orm import Session

from app.api.auth import Auth, require
from app.db import get_session
from app.errors import ApiError
from app.models import Classroom, StudentCall
from app.schemas import Strict
from app.services import classrooms
from app.services import student_calls as sc_service

router = APIRouter(prefix="/classroom", tags=["전자칠판"])
BOARD = require("classroom")


def _room(db: Session, auth: Auth) -> Classroom:
    room = db.get(Classroom, auth.device.classroom_id) if auth.device.classroom_id else None
    if room is None or not room.active:
        raise ApiError(403, "no_classroom", "이 칠판의 학급이 없거나 꺼져 있습니다. 관리자에게 알려 주세요.")
    return room


@router.get("/today", summary="칠판이 볼 내용(SSE snapshot과 같음)")
def today(auth: Auth = Depends(BOARD), db: Session = Depends(get_session)) -> dict:
    return classrooms.board_view(db, _room(db, auth))


class StatusIn(Strict):
    mode: Literal["ticker", "full", "off"]
    overlay_ok: bool = False
    app_version: str = Field(default="", max_length=30)
    screen: str = Field(default="", max_length=30)


@router.post("/status", summary="칠판 상태 보고(30초마다, 바뀌면 바로)")
def status(body: StatusIn, auth: Auth = Depends(BOARD), db: Session = Depends(get_session)) -> dict:
    _room(db, auth)
    classrooms.report_status(db, auth.device, body.mode, body.overlay_ok, body.app_version, body.screen)
    return {"ok": True}


@router.post("/student-calls/{call_id}/coming", summary="학생 응답 '곧 갈게요'")
def coming(call_id: str, auth: Auth = Depends(BOARD), db: Session = Depends(get_session)) -> dict:
    room = _room(db, auth)
    c = db.get(StudentCall, call_id)
    if c is None or c.classroom_id != room.id:
        raise ApiError(404, "not_found", "호출을 찾을 수 없습니다.")
    return sc_service.to_dict(sc_service.coming(db, call_id, via="board"), room)
