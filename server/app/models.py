"""데이터 모델. PLAN 2장.

PLAN과 다른 점(승인 대기, 질문 B1): devices에 shared, expires_at을 추가했다.
공용 컴퓨터의 서버 1시간 만료(PLAN 4.2)를 저장할 곳이 필요하다.
"""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, UTCDateTime

DEVICE_KINDS = (
    "teacher_agent",
    "teacher_web",
    "teacher_app",
    "student_web",
    "office_monitor",
    "kiosk",
    "board",
)
PAIRING_KINDS = ("teacher", "teacher_phone", "office_monitor", "kiosk", "board")
PERIOD_KINDS = ("class", "break", "lunch", "after")
CALL_CATEGORIES = ("question", "consult", "submit", "etc")
CALL_STATUSES = (
    "PENDING",
    "ACCEPTED_NOW",
    "ACCEPTED_LATER",
    "DECLINED",
    "CANCELLED",
    "EXPIRED",
    "UNAVAILABLE",
)
APPOINTMENT_STATUSES = ("REQUESTED", "APPROVED", "REJECTED", "CANCELLED")


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


class Office(Base):
    __tablename__ = "offices"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Teacher(Base):
    __tablename__ = "teachers"
    id: Mapped[int] = mapped_column(primary_key=True)
    office_id: Mapped[int] = mapped_column(ForeignKey("offices.id"))
    name: Mapped[str] = mapped_column(String(50))
    auto_approve: Mapped[bool] = mapped_column(Boolean, default=False)
    unresponsive: Mapped[bool] = mapped_column(Boolean, default=False)
    missed_streak: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Student(Base):
    __tablename__ = "students"
    student_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (CheckConstraint(_in("kind", DEVICE_KINDS), name="ck_devices_kind"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    teacher_id: Mapped[int | None] = mapped_column(ForeignKey("teachers.id"))
    student_id: Mapped[str | None] = mapped_column(ForeignKey("students.student_id"))
    office_id: Mapped[int | None] = mapped_column(ForeignKey("offices.id"))
    label: Mapped[str] = mapped_column(String(100), default="")
    shared: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class PairingCode(Base):
    __tablename__ = "pairing_codes"
    __table_args__ = (CheckConstraint(_in("kind", PAIRING_KINDS), name="ck_pairing_kind"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(20))
    teacher_id: Mapped[int | None] = mapped_column(ForeignKey("teachers.id"))
    office_id: Mapped[int | None] = mapped_column(ForeignKey("offices.id"))
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class AgentSignal(Base):
    __tablename__ = "agent_signals"
    teacher_id: Mapped[int] = mapped_column(ForeignKey("teachers.id"), primary_key=True)
    locked: Mapped[bool] = mapped_column(Boolean)
    suspended: Mapped[bool] = mapped_column(Boolean)
    idle_seconds: Mapped[int] = mapped_column(Integer)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime)


class PresenceOverride(Base):
    __tablename__ = "presence_overrides"
    __table_args__ = (CheckConstraint("status IN ('PRESENT', 'AWAY')", name="ck_po_status"),)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("teachers.id"), primary_key=True)
    status: Mapped[str] = mapped_column(String(10))
    set_at: Mapped[datetime] = mapped_column(UTCDateTime)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    set_by_device_id: Mapped[int | None] = mapped_column(ForeignKey("devices.id"))


class CallOverride(Base):
    __tablename__ = "call_overrides"
    __table_args__ = (CheckConstraint("mode IN ('FREE', 'DND')", name="ck_co_mode"),)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("teachers.id"), primary_key=True)
    mode: Mapped[str] = mapped_column(String(10))
    set_at: Mapped[datetime] = mapped_column(UTCDateTime)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    set_by_device_id: Mapped[int | None] = mapped_column(ForeignKey("devices.id"))


class Period(Base):
    __tablename__ = "periods"
    __table_args__ = (
        UniqueConstraint("weekday", "period_no"),
        CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_periods_weekday"),
        CheckConstraint(_in("kind", PERIOD_KINDS), name="ck_periods_kind"),
        CheckConstraint("start_time < end_time", name="ck_periods_order"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    weekday: Mapped[int] = mapped_column(Integer)
    period_no: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(10))
    label: Mapped[str] = mapped_column(String(30))
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)


class CallRule(Base):
    __tablename__ = "call_rules"
    __table_args__ = (
        UniqueConstraint("teacher_id", "period_id"),
        CheckConstraint("mode IN ('FREE', 'DND')", name="ck_cr_mode"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("teachers.id"))
    period_id: Mapped[int] = mapped_column(ForeignKey("periods.id"))
    mode: Mapped[str] = mapped_column(String(10))


class Presence(Base):
    __tablename__ = "presence"
    teacher_id: Mapped[int] = mapped_column(ForeignKey("teachers.id"), primary_key=True)
    status: Mapped[str] = mapped_column(String(10))
    source: Mapped[str] = mapped_column(String(10))
    call_mode: Mapped[str] = mapped_column(String(10))
    call_mode_source: Mapped[str] = mapped_column(String(10))
    changed_at: Mapped[datetime] = mapped_column(UTCDateTime)


class TimetableEntry(Base):
    __tablename__ = "timetable"
    __table_args__ = (UniqueConstraint("teacher_id", "weekday", "period_no"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("teachers.id"))
    weekday: Mapped[int] = mapped_column(Integer)
    period_no: Mapped[int] = mapped_column(Integer)


class CalendarDay(Base):
    __tablename__ = "calendar_days"
    __table_args__ = (
        CheckConstraint("type IN ('holiday', 'use_weekday')", name="ck_cal_type"),
    )
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    type: Mapped[str] = mapped_column(String(15))
    use_weekday: Mapped[int | None] = mapped_column(Integer)


class Call(Base):
    __tablename__ = "calls"
    __table_args__ = (
        CheckConstraint(_in("category", CALL_CATEGORIES), name="ck_calls_category"),
        CheckConstraint(_in("status", CALL_STATUSES), name="ck_calls_status"),
        CheckConstraint("auth_method IN ('qr', 'manual', 'device')", name="ck_calls_auth"),
        CheckConstraint("level BETWEEN 0 AND 3", name="ck_calls_level"),
        Index(
            "uq_calls_pending_student",
            "student_id",
            unique=True,
            sqlite_where=text("status = 'PENDING'"),
        ),
        Index("ix_calls_teacher_status", "teacher_id", "status"),
        Index("ix_calls_next_escalation", "next_escalation_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("students.student_id"))
    teacher_id: Mapped[int] = mapped_column(ForeignKey("teachers.id"))
    category: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(15))
    auth_method: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    level: Mapped[int] = mapped_column(Integer, default=0)
    next_escalation_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    responded_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    responded_device_id: Mapped[int | None] = mapped_column(ForeignKey("devices.id"))
    origin_device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"))


class Delivery(Base):
    __tablename__ = "deliveries"
    __table_args__ = (
        CheckConstraint("channel IN ('monitor', 'laptop', 'phone')", name="ck_del_channel"),
        CheckConstraint("result IN ('sent', 'skipped', 'failed')", name="ck_del_result"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    call_id: Mapped[str] = mapped_column(ForeignKey("calls.id"))
    level: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(10))
    result: Mapped[str] = mapped_column(String(10))
    at: Mapped[datetime] = mapped_column(UTCDateTime)
    detail: Mapped[str] = mapped_column(String(200), default="")


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"
    __table_args__ = (CheckConstraint("type IN ('webpush', 'fcm')", name="ck_push_type"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"))
    type: Mapped[str] = mapped_column(String(10))
    endpoint_or_token: Mapped[str] = mapped_column(String(1000), unique=True)
    p256dh: Mapped[str | None] = mapped_column(String(200))
    auth: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)


class AvailabilityRule(Base):
    __tablename__ = "availability_rules"
    id: Mapped[int] = mapped_column(primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("teachers.id"))
    weekday: Mapped[int] = mapped_column(Integer)
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    valid_from: Mapped[date] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)


class Slot(Base):
    __tablename__ = "slots"
    __table_args__ = (UniqueConstraint("teacher_id", "start_at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("teachers.id"))
    start_at: Mapped[datetime] = mapped_column(UTCDateTime)
    end_at: Mapped[datetime] = mapped_column(UTCDateTime)
    source_rule_id: Mapped[int | None] = mapped_column(ForeignKey("availability_rules.id"))
    closed: Mapped[bool] = mapped_column(Boolean, default=False)


class Appointment(Base):
    __tablename__ = "appointments"
    __table_args__ = (
        CheckConstraint(_in("status", APPOINTMENT_STATUSES), name="ck_appt_status"),
        CheckConstraint("length(note) <= 100", name="ck_appt_note_len"),
        Index(
            "uq_appointments_active_slot",
            "slot_id",
            unique=True,
            sqlite_where=text("status IN ('REQUESTED', 'APPROVED')"),
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    slot_id: Mapped[int] = mapped_column(ForeignKey("slots.id"))
    student_id: Mapped[str] = mapped_column(ForeignKey("students.student_id"))
    note: Mapped[str] = mapped_column(String(100), default="")
    status: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    reminded_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime)
    actor_device_id: Mapped[int | None] = mapped_column(ForeignKey("devices.id"))
    action: Mapped[str] = mapped_column(String(50))
    target: Mapped[str] = mapped_column(String(100), default="")
    # 학번 외 개인정보 금지(PLAN 2)
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
