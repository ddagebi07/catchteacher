"""호출. PLAN 3.2, 3.3, 5장. 구현은 M3."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.auth import KIOSK_KINDS, STUDENT_KINDS, TEACHER_KINDS, Auth, not_implemented, require
from app.schemas import CallCreateIn, CallOut, CallRespondIn

router = APIRouter(prefix="/calls", tags=["호출"])


@router.post("", response_model=CallOut, status_code=201, summary="호출 만들기(학생 기기, 복도 단말기)")
def create_call(_body: CallCreateIn, _: Auth = Depends(require(*STUDENT_KINDS, *KIOSK_KINDS))) -> CallOut:
    # 검사 순서(PLAN 3.2): student_blocked → teacher_unavailable → call_in_progress
    #                       → cooldown(retry_after) → daily_limit → teacher_busy
    # auth는 kiosk만 보낼 수 있다. QR 원문은 저장·로그 금지.
    raise not_implemented("M3")


@router.get("/{call_id}", response_model=CallOut, summary="호출 상태(만든 기기, 해당 교사)")
def get_call(call_id: str, _: Auth = Depends(require(*STUDENT_KINDS, *KIOSK_KINDS, *TEACHER_KINDS))) -> CallOut:
    raise not_implemented("M3")


@router.post("/{call_id}/cancel", response_model=CallOut, summary="호출 취소(만든 기기)")
def cancel_call(call_id: str, _: Auth = Depends(require(*STUDENT_KINDS, *KIOSK_KINDS))) -> CallOut:
    raise not_implemented("M3")


@router.post("/{call_id}/respond", response_model=CallOut, summary="교사 응답: now/later/decline")
def respond_call(call_id: str, _body: CallRespondIn, _: Auth = Depends(require(*TEACHER_KINDS))) -> CallOut:
    raise not_implemented("M3")
