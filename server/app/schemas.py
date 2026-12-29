"""API 요청·응답 형식. PLAN 5장."""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

PresenceStatus = Literal["PRESENT", "IN_CLASS", "AWAY"]
CallMode = Literal["FREE", "DND"]
CallCategory = Literal["question", "consult", "submit", "etc"]
CallStatus = Literal[
    "PENDING", "ACCEPTED_NOW", "ACCEPTED_LATER", "DECLINED", "CANCELLED", "EXPIRED", "UNAVAILABLE"
]
AppointmentStatus = Literal["REQUESTED", "APPROVED", "REJECTED", "CANCELLED"]
DeviceKind = Literal[
    "teacher_agent", "teacher_web", "teacher_app", "student_web", "office_monitor", "kiosk", "board", "admin", "classroom"
]
PairClient = Literal["web", "agent", "app", "device"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ── 공통 ────────────────────────────────────────────
class Ok(BaseModel):
    ok: bool = True


class Health(BaseModel):
    ok: bool
    db: bool
    scheduler: bool = True  # 1초 스케줄러(호출 만료·단계 알림)가 돌고 있는지


# ── 기기·학생 등록 ─────────────────────────────────
class StudentRegisterIn(Strict):
    student_id: str = Field(max_length=20)
    shared: bool = False
    school_id: int | None = Field(default=None, description="한 서버에 학교가 여럿일 때만 필요(GET /schools)")


class PairIn(Strict):
    code: str = Field(min_length=1, max_length=20)
    label: str = Field(default="", max_length=100)
    client: PairClient


class PairByNameIn(Strict):
    name: str = Field(min_length=1, max_length=50)
    # 관리자가 연 학교 등록 코드. 없으면 거절한다(옛 PC 앱도 한국어 안내를 받도록 형식 오류로 만들지 않는다)
    school_code: str = Field(default="", max_length=20)
    label: str = Field(default="", max_length=100)
    teacher_id: int | None = None  # 같은 이름이 여럿일 때 고른 선생님
    client: Literal["agent", "web", "app"] = "agent"  # PC 앱, 휴대폰 웹, 교사 앱


class PairOut(BaseModel):
    device_kind: DeviceKind
    token: str | None = None  # 웹(client=web)은 쿠키로 받고 token은 없다


class OfficeRef(BaseModel):
    id: int
    name: str


class ClassroomRef(BaseModel):
    id: int
    grade: int
    class_no: int
    label: str


class TeacherRef(BaseModel):
    id: int
    name: str
    office_id: int


class SchoolRef(BaseModel):
    id: int
    name: str


class MeOut(BaseModel):
    device_kind: DeviceKind
    label: str
    shared: bool = False
    expires_at: datetime | None = None
    student_id: str | None = None
    teacher: TeacherRef | None = None
    office: OfficeRef | None = None
    can_admin: bool = False  # 관리 화면을 쓸 수 있는지(관리자 기기 또는 관리자 권한을 받은 선생님)
    classroom: ClassroomRef | None = None  # 학급 전자칠판
    school: SchoolRef | None = None  # 이 기기의 학교(T1)
    operator: bool = False  # 서버 운영자 기기(학교 추가 화면)


# ── 현황 ───────────────────────────────────────────
class OfficeOut(BaseModel):
    id: int
    name: str


class TeacherStatusOut(BaseModel):
    id: int
    name: str
    status: PresenceStatus
    call_mode: CallMode
    callable: bool
    note: str = ""
    note_until: datetime | None = None
    class_place: str | None = None
    # 쉬는 시간이고 바로 앞 교시에 수업이 있었던 선생님(재실이지만 아직 안 돌아오셨을 수 있음)
    after_class: bool = False


# ── 호출 ───────────────────────────────────────────
class QrAuth(Strict):
    method: Literal["qr"]
    payload: str = Field(min_length=1, max_length=2000)  # 원문. 저장·로그 금지(PLAN 4.2)


class ManualAuth(Strict):
    method: Literal["manual"]
    student_id: str = Field(max_length=20)


class CallCreateIn(Strict):
    teacher_id: int
    category: CallCategory
    auth: QrAuth | ManualAuth | None = Field(default=None, discriminator="method")


class CallOut(BaseModel):
    id: str
    teacher_id: int
    category: CallCategory
    category_label: str = ""  # 학교가 정한 용건 이름
    status: CallStatus
    auth_method: Literal["qr", "manual", "device"]
    created_at: datetime
    expires_at: datetime
    level: int
    responded_at: datetime | None = None
    later_minutes: int | None = None  # ACCEPTED_LATER일 때 '몇 분 뒤 나감'
    reachable: bool = True  # 세 단계가 모두 불가능하면 false("선생님 기기에 연결되지 않았습니다")
    student_id: str | None = None  # 교사·생성 기기에만


class CallCancelIn(Strict):
    """복도 단말기에서 호출을 취소할 때 학번을 다시 받는다(호출한 학생 본인 확인, 사용자 지시 2026-12-01)."""

    student_id: str = Field(min_length=5, max_length=5)


class CallRespondIn(Strict):
    action: Literal["now", "later", "decline"]
    # 'N분 뒤 나가기'(사용자 지정, 1~60). action이 later일 때만. 빼면 5분(옛 클라이언트와 호환).
    minutes: int | None = Field(default=None, ge=1, le=60)

    @model_validator(mode="after")
    def _minutes_only_for_later(self) -> "CallRespondIn":
        if self.minutes is not None and self.action != "later":
            raise ValueError("minutes는 action이 later일 때만 쓸 수 있습니다.")
        return self


# ── 교사 설정 ───────────────────────────────────────
class SignalIn(Strict):
    locked: bool
    suspended: bool
    idle_seconds: int = Field(ge=0, le=10_000_000)


class PresenceIn(Strict):
    status: Literal["AUTO", "PRESENT", "AWAY"]


class CallModeIn(Strict):
    mode: Literal["SCHEDULE", "FREE", "DND"]
    until: Literal["next_boundary", "end_of_day"] = "next_boundary"


class PresenceOut(BaseModel):
    status: PresenceStatus
    source: Literal["manual", "schedule", "agent", "hours", "lunch", "absence"]
    call_mode: CallMode
    call_mode_source: Literal["instant", "rule", "default"]
    call_mode_expires_at: datetime | None = None
    presence_expires_at: datetime | None = None
    callable: bool
    note: str = ""
    note_until: datetime | None = None


class NoteIn(Strict):
    """교사 상태 메시지. 빈 문자열이면 지운다. until이 있으면 그 시각에 자동으로 지운다."""

    text: str = Field(default="", max_length=30)
    until: datetime | None = None


class CallRuleItem(Strict):
    period_id: int
    mode: CallMode


class CallRuleCell(BaseModel):
    period_id: int
    weekday: int
    period_no: int
    kind: Literal["class", "break", "lunch", "after"]
    label: str
    start_time: time
    end_time: time
    mode: CallMode
    locked: bool  # 본인 수업 칸은 "수업"으로 잠긴다


class PhoneCodeOut(BaseModel):
    code: str
    expires_at: datetime


class TeacherSettingsIn(Strict):
    auto_approve: bool


# ── 푸시 ───────────────────────────────────────────
class WebPushKeys(Strict):
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)


class WebPushSubscriptionIn(Strict):
    endpoint: str = Field(max_length=1000)
    keys: WebPushKeys


class WebPushUnsubscribeIn(Strict):
    endpoint: str = Field(max_length=1000)


class FcmTokenIn(Strict):
    token: str = Field(max_length=1000)


class PublicKeyOut(BaseModel):
    public_key: str


# ── 예약 ───────────────────────────────────────────
class SlotOut(BaseModel):
    id: int
    teacher_id: int
    start_at: datetime
    end_at: datetime


class AppointmentCreateIn(Strict):
    slot_id: int
    note: str = Field(default="", max_length=100)


class AppointmentOut(BaseModel):
    id: str
    slot: SlotOut
    status: AppointmentStatus
    note: str
    created_at: datetime
    decided_at: datetime | None = None
    student_id: str | None = None  # 교사에게만
    teacher_name: str | None = None  # 학생에게만


class AppointmentDecideIn(Strict):
    approve: bool


class AvailabilityRuleIn(Strict):
    weekday: int = Field(ge=1, le=7)
    start_time: time
    end_time: time
    valid_from: date
    valid_to: date | None = None


class AvailabilityRuleOut(AvailabilityRuleIn):
    model_config = ConfigDict(extra="ignore")
    id: int


class SlotCreateIn(Strict):
    start_at: datetime
    end_at: datetime


class SlotCloseIn(Strict):
    confirm: bool = False  # 예약이 있으면 true로 다시 보내야 닫힌다(PLAN 3.4)


# ── 자리 배치 ───────────────────────────────────────
class SeatIn(Strict):
    teacher_id: int | None = None
    label: str = Field(default="", max_length=30)
    x: int = Field(ge=0, le=999)
    y: int = Field(ge=0, le=999)
    # 교사 책상은 크기가 고정이라 w, h를 무시하고 rot로 정한다. 이름표 상자는 w, h가 필요하다.
    w: int | None = Field(default=None, ge=10, le=1000)
    h: int | None = Field(default=None, ge=10, le=1000)
    rot: Literal[0, 90, 180, 270] = 0


class SeatOut(BaseModel):
    id: int
    teacher_id: int | None
    label: str
    x: int
    y: int
    w: int
    h: int
    rot: int = 0


class DeskSize(BaseModel):
    """교사 책상 크기(0~1000 단위). rot가 90·270이면 w90, h90."""

    w0: int
    h0: int
    w90: int
    h90: int


class LayoutOut(BaseModel):
    office_id: int
    seats: list[SeatOut]
    desk: DeskSize


class LayoutIn(Strict):
    seats: list[SeatIn] = Field(max_length=100)


class AdminTeacherOut(BaseModel):
    id: int
    name: str
    office_id: int
