"""예약. PLAN 3.4, 5장. 구현은 M8."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query

from app.api.auth import STUDENT_KINDS, TEACHER_KINDS, Auth, not_implemented, require
from app.schemas import AppointmentCreateIn, AppointmentDecideIn, AppointmentOut, SlotOut

router = APIRouter(tags=["예약"])


@router.get("/teachers/{teacher_id}/slots", response_model=list[SlotOut], summary="교사의 빈 slot")
def free_slots(
    teacher_id: int,
    from_: date = Query(alias="from"),
    to: date = Query(),
    _: Auth = Depends(require(*STUDENT_KINDS)),
) -> list[SlotOut]:
    raise not_implemented("M8")


@router.post("/appointments", response_model=AppointmentOut, status_code=201, summary="예약 신청")
def create_appointment(_body: AppointmentCreateIn, _: Auth = Depends(require(*STUDENT_KINDS))) -> AppointmentOut:
    raise not_implemented("M8")


@router.get("/appointments/mine", response_model=list[AppointmentOut], summary="내 예약(학생·교사)")
def my_appointments(_: Auth = Depends(require(*STUDENT_KINDS, *TEACHER_KINDS))) -> list[AppointmentOut]:
    raise not_implemented("M8")


@router.post("/appointments/{appointment_id}/cancel", response_model=AppointmentOut, summary="예약 취소(당사자)")
def cancel_appointment(
    appointment_id: str, _: Auth = Depends(require(*STUDENT_KINDS, *TEACHER_KINDS))
) -> AppointmentOut:
    raise not_implemented("M8")


@router.post("/appointments/{appointment_id}/decide", response_model=AppointmentOut, summary="승인·거절(교사)")
def decide_appointment(
    appointment_id: str, _body: AppointmentDecideIn, _: Auth = Depends(require(*TEACHER_KINDS))
) -> AppointmentOut:
    raise not_implemented("M8")
