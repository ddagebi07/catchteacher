"""데이터 모델. PLAN 2장.

PLAN과 다른 점:
- (승인 대기, 질문 B1) devices에 shared, expires_at 추가. 공용 컴퓨터 1시간 만료(PLAN 4.2)를 저장한다.
- (사용자 지시 2026-11-30) 교무실 자리 배치 seats 테이블과 관리자 기기(admin). 관리자는 웹에서
  교무실별로 네모 상자를 자유롭게 배치한다. 비밀번호 없이 CLI가 발급한 1회용 코드로 등록한다.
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
    "admin",
    "classroom",
)
PAIRING_KINDS = ("teacher", "teacher_phone", "office_monitor", "kiosk", "board", "admin", "classroom")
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
    __table_args__ = (UniqueConstraint("school_id", "name", name="uq_offices_school_name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    # 학교(한 서버에 여러 학교, docs/EBOARD_PLAN.md 10장 T1)
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"))
    name: Mapped[str] = mapped_column(String(50))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # 위치 안내(예: "2층"). 키오스크 '업무로 찾기'에서 'O교무실(2층)의 OOOT께 방문하세요'에 쓴다(2026-12-01).
    location: Mapped[str | None] = mapped_column(String(50), default=None)


class Teacher(Base):
    __tablename__ = "teachers"
    __table_args__ = (Index("uq_teachers_timetable_name", "school_id", "timetable_name", unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    # 학교(한 서버에 여러 학교, docs/EBOARD_PLAN.md 10장 T1)
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"))
    office_id: Mapped[int] = mapped_column(ForeignKey("offices.id"))
    name: Mapped[str] = mapped_column(String(50))
    auto_approve: Mapped[bool] = mapped_column(Boolean, default=False)
    # unresponsive, missed_streak 열은 쓰지 않는다(응답 어려움 상태 폐지 2026-12-01). 테이블 재작성을 피하려고 열은 남긴다.
    unresponsive: Mapped[bool] = mapped_column(Boolean, default=False)
    missed_streak: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # 관리자 권한(사용자 지시 2026-12-01): 이 선생님의 웹·앱 기기로 /admin 화면을 쓸 수 있다.
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    # 시간표 파일에 적힌 이름이 명단 이름과 다를 때(예: 파일 '티파니', 명단 '티파니 존스'). 사용자 지시 2026-12-01.
    timetable_name: Mapped[str | None] = mapped_column(String(50), default=None)


class Student(Base):
    """학번 목록. 학번은 학교마다 겹칠 수 있으므로 여기에는 학교가 없고, 학교별 차단은 student_blocks에 둔다(T1).
    blocked 열은 T1 전의 차단 표시로, 더 쓰지 않는다(표를 다시 만들지 않으려고 남김)."""

    __tablename__ = "students"
    student_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (CheckConstraint(_in("kind", DEVICE_KINDS), name="ck_devices_kind"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    # 학교(한 서버에 여러 학교, docs/EBOARD_PLAN.md 10장 T1)
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"))
    kind: Mapped[str] = mapped_column(String(20))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    teacher_id: Mapped[int | None] = mapped_column(ForeignKey("teachers.id"))
    student_id: Mapped[str | None] = mapped_column(ForeignKey("students.student_id"))
    office_id: Mapped[int | None] = mapped_column(ForeignKey("offices.id"))
    # 학급 전자칠판(kind='classroom')의 학급. docs/EBOARD_PLAN.md 3장.
    classroom_id: Mapped[int | None] = mapped_column(ForeignKey("classrooms.id"), default=None)
    label: Mapped[str] = mapped_column(String(100), default="")
    shared: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # 서버 운영자(T1): 관리자 기기 중 학교를 추가할 수 있는 기기. 서버에서 `teachercall operator`로만 정한다.
    operator: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")


class PairingCode(Base):
    __tablename__ = "pairing_codes"
    __table_args__ = (CheckConstraint(_in("kind", PAIRING_KINDS), name="ck_pairing_kind"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    # 학교(한 서버에 여러 학교, docs/EBOARD_PLAN.md 10장 T1)
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"))
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(20))
    teacher_id: Mapped[int | None] = mapped_column(ForeignKey("teachers.id"))
    office_id: Mapped[int | None] = mapped_column(ForeignKey("offices.id"))
    classroom_id: Mapped[int | None] = mapped_column(ForeignKey("classrooms.id"), default=None)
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
        UniqueConstraint("school_id", "weekday", "period_no", name="uq_periods_school_weekday_no"),
        CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_periods_weekday"),
        CheckConstraint(_in("kind", PERIOD_KINDS), name="ck_periods_kind"),
        CheckConstraint("start_time < end_time", name="ck_periods_order"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    # 학교(한 서버에 여러 학교, docs/EBOARD_PLAN.md 10장 T1)
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"))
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
    # 교사가 직접 쓰는 상태 메시지(예: "회의 중", "13시 복귀"). 학생·복도 화면에 보인다. 사용자 지시 2026-11-30.
    note: Mapped[str] = mapped_column(String(30), default="", server_default="")
    note_until: Mapped[datetime | None] = mapped_column(UTCDateTime)


class TimetableEntry(Base):
    __tablename__ = "timetable"
    __table_args__ = (UniqueConstraint("teacher_id", "weekday", "period_no"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("teachers.id"))
    weekday: Mapped[int] = mapped_column(Integer)
    period_no: Mapped[int] = mapped_column(Integer)
    # 수업하는 곳(학급 '1-1' 등). 수업 중일 때 화면에 '1-1 수업 중'으로 보인다(사용자 지시 2026-12-01).
    place: Mapped[str | None] = mapped_column(String(50), default=None)
    # 과목명(학급 전자칠판 시간표, 사용자 답 2026-12-01 "과목: 기존 DB"). 한글 시간표 파일에서 읽는다(docs/EBOARD_PLAN.md 6.1).
    subject: Mapped[str | None] = mapped_column(String(30), default=None)


class CalendarDay(Base):
    __tablename__ = "calendar_days"
    __table_args__ = (
        CheckConstraint("type IN ('holiday', 'use_weekday')", name="ck_cal_type"),
    )
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"), primary_key=True)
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
            "school_id",
            "student_id",
            unique=True,
            sqlite_where=text("status = 'PENDING'"),
        ),
        Index("ix_calls_teacher_status", "teacher_id", "status"),
        Index("ix_calls_next_escalation", "next_escalation_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    # 교사의 학교(T1). 학번은 학교마다 겹치므로 학생별 제한(대기 호출, 하루 한도)은 학교 안에서 센다.
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"))
    student_id: Mapped[str] = mapped_column(ForeignKey("students.student_id"))
    teacher_id: Mapped[int] = mapped_column(ForeignKey("teachers.id"))
    category: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(15))
    auth_method: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    level: Mapped[int] = mapped_column(Integer, default=0)
    next_escalation_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # 교무실 공용 화면 음성 안내(TTS). 시점은 서버가 정한다(BOARD_TTS_*).
    next_announce_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    announce_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    responded_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    later_minutes: Mapped[int | None] = mapped_column(Integer)  # '몇 분 뒤 나감'(ACCEPTED_LATER일 때, 사용자 지시 2026-12-01)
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


class Seat(Base):
    """교무실 자리 배치의 네모 상자. 좌표는 배치도 캔버스 기준 0~1000 단위(화면 크기에 비례해 그린다)."""

    __tablename__ = "seats"
    __table_args__ = (
        CheckConstraint("x >= 0 AND y >= 0 AND w > 0 AND h > 0", name="ck_seats_geom"),
        CheckConstraint("x + w <= 1000 AND y + h <= 1000", name="ck_seats_bounds"),
        CheckConstraint("rot IN (0, 90, 180, 270)", name="ck_seats_rot"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    office_id: Mapped[int] = mapped_column(ForeignKey("offices.id"))
    teacher_id: Mapped[int | None] = mapped_column(ForeignKey("teachers.id"))  # 비면 출입문·창문 같은 표시용 상자
    label: Mapped[str] = mapped_column(String(30), default="")
    x: Mapped[int] = mapped_column(Integer)
    y: Mapped[int] = mapped_column(Integer)
    w: Mapped[int] = mapped_column(Integer)
    h: Mapped[int] = mapped_column(Integer)
    # 교사 책상 방향(시계 방향 각도). 의자 쪽: 0=아래, 90=왼쪽, 180=위, 270=오른쪽. 책상 크기는 고정(layout.desk_size).
    rot: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime)
    actor_device_id: Mapped[int | None] = mapped_column(ForeignKey("devices.id"))
    action: Mapped[str] = mapped_column(String(50))
    target: Mapped[str] = mapped_column(String(100), default="")
    # 학번 외 개인정보 금지(PLAN 2)
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class WaitlistEntry(Base):
    """미리 줄서기(사용자 지시 2026-12-01). 선생님이 호출을 받을 수 없을 때 학생이 학번만 남긴다
    (전화번호는 받지 않는다, 사용자 승인 2026-12-29). 그 선생님의 기기에만 보인다.
    선생님이 '확인'을 누르면 행을 지우고, 누르지 않아도 그날 자정이 지나면 지운다.
    """

    __tablename__ = "waitlist"
    __table_args__ = (UniqueConstraint("teacher_id", "student_id", name="uq_waitlist_teacher_student"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("teachers.id"))
    student_id: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    origin_device_id: Mapped[int | None] = mapped_column(ForeignKey("devices.id"), default=None)


class Duty(Base):
    """주요 업무(사용자 지시 2026-12-01). 관리자가 분류·업무·담당 선생님을 정하고, 키오스크 '업무로 찾기'에 보인다."""

    __tablename__ = "duties"
    id: Mapped[int] = mapped_column(primary_key=True)
    # 학교(한 서버에 여러 학교, docs/EBOARD_PLAN.md 10장 T1)
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"))
    category: Mapped[str] = mapped_column(String(50))
    name: Mapped[str] = mapped_column(String(100))
    sort: Mapped[int] = mapped_column(Integer, default=0)


class DutyTeacher(Base):
    __tablename__ = "duty_teachers"
    duty_id: Mapped[int] = mapped_column(ForeignKey("duties.id", ondelete="CASCADE"), primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("teachers.id"), primary_key=True)
    sort: Mapped[int] = mapped_column(Integer, default=0)


class TeacherAbsence(Base):
    """요일별 결근(사용자 지시 2026-12-01). 어떤 선생님은 특정 요일 하루 종일, 또는 특정 교시부터 출근하지 않는다.
    그 시간에는 재실 판정을 '부재중'으로 한다(교사가 직접 재실을 누르면 그 전환이 우선).
    from_period_no가 비어 있으면 그 요일 하루 종일, 있으면 그 교시가 시작한 때부터 끝까지. 요일마다 한 줄."""

    __tablename__ = "teacher_absences"
    __table_args__ = (
        UniqueConstraint("teacher_id", "weekday", name="uq_absence_teacher_weekday"),
        CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_absence_weekday"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("teachers.id"))
    weekday: Mapped[int] = mapped_column(Integer)
    from_period_no: Mapped[int | None] = mapped_column(Integer, default=None)


# ── 학급 전자칠판(docs/EBOARD_PLAN.md) ─────────────────────
STUDENT_CALL_STATUSES = ("PENDING", "COMING", "DONE", "CANCELLED", "EXPIRED")
STUDENT_CALL_PLACE_KINDS = ("office", "place")  # office: 부르는 교사의 교무실 자리, place: call_places의 장소
ANNOUNCEMENT_SCOPES = ("school", "grade", "class")
CLASSROOM_MODES = ("ticker", "full", "off")


class StudentBlock(Base):
    """학교별 학번 차단(T1). 같은 학번이라도 다른 학교에서는 막히지 않는다."""

    __tablename__ = "student_blocks"
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"), primary_key=True)
    student_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)


class School(Base):
    """학교. 한 서버에 여러 학교를 둔다(사용자 결정 2026-12-01).
    교무실·교사·기기·교시표·학사일정·업무와 전자칠판 표는 school_id로 나뉜다(T1). 교사에 딸린 표(시간표, 호출,
    상담 시간 등)는 교사의 학교를 따른다. 기기는 자기 학교의 자료만 보고 바꾼다."""

    __tablename__ = "schools"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class SchoolJoinCode(Base):
    """학교 등록 코드(services/joincode.py). 관리자가 여는 동안만 있는, 여러 선생님이 함께 쓰는 코드. 해시만 저장한다."""

    __tablename__ = "school_join_codes"
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"), primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)


class Classroom(Base):
    """학급. label('1-1')은 기존 timetable.place와 같은 꼴이라 학급 시간표를 교사 시간표에서 뒤집어 읽는다."""

    __tablename__ = "classrooms"
    __table_args__ = (
        UniqueConstraint("school_id", "grade", "class_no", name="uq_classrooms_school_grade_class"),
        CheckConstraint("grade BETWEEN 1 AND 9 AND class_no BETWEEN 1 AND 99", name="ck_classrooms_range"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"))
    grade: Mapped[int] = mapped_column(Integer)
    class_no: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(String(10))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    homeroom_teacher_id: Mapped[int | None] = mapped_column(ForeignKey("teachers.id"), default=None)


class ClassroomState(Base):
    """칠판 앱이 주기적으로 보고하는 상태. 접속 여부는 SSE 구독으로 따로 안다."""

    __tablename__ = "classroom_states"
    __table_args__ = (CheckConstraint(_in("mode", CLASSROOM_MODES), name="ck_classroom_states_mode"),)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"), primary_key=True)
    mode: Mapped[str] = mapped_column(String(10))
    overlay_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    app_version: Mapped[str] = mapped_column(String(30), default="")
    screen: Mapped[str] = mapped_column(String(30), default="")
    reported_at: Mapped[datetime] = mapped_column(UTCDateTime)


class SiteSetting(Base):
    """학교마다 다른 정보(학교 이름, 서비스 이름, NEIS 교육청·학교 코드 등). 코드에 적지 않고 관리 화면에서 정한다
    (사용자 지시 2026-12-01: 다른 학교로 넓힐 수 있게 어떤 정보도 하드코딩하지 않는다). 키 목록은 services/site.py."""

    __tablename__ = "site_settings"
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)


class CallPlace(Base):
    """학생 호출 장소(상담실, 보건실 등). 관리자가 정한다. '교무실(교사별)'은 표가 아니라 부르는 교사의 교무실이다."""

    __tablename__ = "call_places"
    id: Mapped[int] = mapped_column(primary_key=True)
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"))
    name: Mapped[str] = mapped_column(String(50))
    sort: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class LessonPlace(Base):
    """학급의 요일·교시별 수업 장소(특별실 등). 사용자 답 2026-12-01 "장소: 추가 DB". 없으면 그 학급 교실."""

    __tablename__ = "lesson_places"
    __table_args__ = (UniqueConstraint("classroom_id", "weekday", "period_no", name="uq_lesson_places_slot"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    classroom_id: Mapped[int] = mapped_column(ForeignKey("classrooms.id"))
    weekday: Mapped[int] = mapped_column(Integer)
    period_no: Mapped[int] = mapped_column(Integer)
    place: Mapped[str] = mapped_column(String(50))


class StudentCall(Base):
    """교직원 → 학생 호출. 학생 개인 기기 → 학급 칠판 순서로 알린다. 학번 외 개인정보는 없다."""

    __tablename__ = "student_calls"
    __table_args__ = (
        CheckConstraint(_in("status", STUDENT_CALL_STATUSES), name="ck_student_calls_status"),
        CheckConstraint(_in("place_kind", STUDENT_CALL_PLACE_KINDS), name="ck_student_calls_place"),
        CheckConstraint("level BETWEEN 0 AND 2", name="ck_student_calls_level"),
        Index(
            "uq_student_calls_open_student",
            "student_id",
            unique=True,
            sqlite_where=text("status IN ('PENDING', 'COMING')"),
        ),
        Index("ix_student_calls_classroom_status", "classroom_id", "status"),
        Index("ix_student_calls_next_escalation", "next_escalation_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    student_id: Mapped[str] = mapped_column(String(20))
    classroom_id: Mapped[int] = mapped_column(ForeignKey("classrooms.id"))
    number: Mapped[int] = mapped_column(Integer)
    place_kind: Mapped[str] = mapped_column(String(10))
    office_id: Mapped[int | None] = mapped_column(ForeignKey("offices.id"), default=None)
    place_id: Mapped[int | None] = mapped_column(ForeignKey("call_places.id"), default=None)
    place_label: Mapped[str] = mapped_column(String(60))  # 보낼 때의 표시 이름(장소 이름이 바뀌어도 그대로)
    teacher_id: Mapped[int | None] = mapped_column(ForeignKey("teachers.id"), default=None)
    caller_name: Mapped[str] = mapped_column(String(50))
    origin_device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"))
    status: Mapped[str] = mapped_column(String(10))
    level: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    next_escalation_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    responded_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    responded_via: Mapped[str | None] = mapped_column(String(10), default=None)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)


class StudentCallDelivery(Base):
    __tablename__ = "student_call_deliveries"
    __table_args__ = (
        CheckConstraint("channel IN ('student', 'board')", name="ck_scd_channel"),
        CheckConstraint("result IN ('sent', 'skipped')", name="ck_scd_result"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    call_id: Mapped[str] = mapped_column(ForeignKey("student_calls.id"))
    level: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(10))
    result: Mapped[str] = mapped_column(String(10))
    at: Mapped[datetime] = mapped_column(UTCDateTime)
    detail: Mapped[str] = mapped_column(String(200), default="")


class Announcement(Base):
    __tablename__ = "announcements"
    __table_args__ = (
        CheckConstraint(_in("scope", ANNOUNCEMENT_SCOPES), name="ck_announcements_scope"),
        CheckConstraint("starts_at < ends_at", name="ck_announcements_period"),
        Index("ix_announcements_ends_at", "ends_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"))
    title: Mapped[str] = mapped_column(String(60))
    body: Mapped[str] = mapped_column(String(1000), default="")
    author_teacher_id: Mapped[int | None] = mapped_column(ForeignKey("teachers.id"), default=None)
    author_device_id: Mapped[int | None] = mapped_column(ForeignKey("devices.id"), default=None)
    author_name: Mapped[str] = mapped_column(String(50))  # 작성 당시 이름(이름이 바뀌어도 그대로)
    scope: Mapped[str] = mapped_column(String(10))
    grade: Mapped[int | None] = mapped_column(Integer, default=None)
    class_no: Mapped[int | None] = mapped_column(Integer, default=None)
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime)
    ends_at: Mapped[datetime] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)


class NeisCache(Base):
    """NEIS에서 가져온 값(필요한 칸만). kind: timetable(key='YYYY-MM-DD:학년-반'), meal(key=날짜), schedule(key='YYYY-MM')."""

    __tablename__ = "neis_cache"
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), primary_key=True)
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    payload: Mapped[Any] = mapped_column(JSON)
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime)
