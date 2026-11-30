"""SSE와 polling 대체. PLAN 5.1. 구현은 M2.

이벤트: snapshot, presence.changed, call.created, call.alert, call.closed, appointment.changed
구독 범위: monitor/board는 자기 교무실, teacher는 자기 것, student는 현황과 자기 호출·예약,
kiosk는 현황과 자기가 만든 호출. 20초마다 keepalive. 구독자별 큐가 넘치면 끊는다.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.auth import Auth, not_implemented, require

router = APIRouter(tags=["실시간"])


@router.get("/stream", summary="SSE 스트림(연결 직후 snapshot)")
def stream(_: Auth = Depends(require())) -> None:
    raise not_implemented("M2")


@router.get("/snapshot", summary="SSE snapshot과 같은 내용(polling 대체)")
def snapshot(_: Auth = Depends(require())) -> dict:
    raise not_implemented("M2")
