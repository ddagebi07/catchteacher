"""기기 등록: 페어링 코드, 학생 기기. PLAN 4.2, 4.3."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import clock
from app.config import Settings
from app.errors import ApiError
from app.models import Classroom, Device, Office, PairingCode, School, Student, Teacher
from app.security import hash_secret, mask_student_id, new_pair_code, new_token, normalize_pair_code
from app.services import audit

log = logging.getLogger(__name__)

# 코드 종류별로 허용하는 client와 만들어지는 기기 종류.
# 기본안(질문 B4): 교사 코드 하나로 노트북·휴대폰 웹·앱 모두 등록할 수 있다.
PAIR_MATRIX: dict[str, dict[str, str]] = {
    "teacher": {"agent": "teacher_agent", "web": "teacher_web", "app": "teacher_app"},
    "teacher_phone": {"web": "teacher_web", "app": "teacher_app"},
    "office_monitor": {"device": "office_monitor"},
    "kiosk": {"web": "kiosk"},
    "board": {"web": "board"},
    "admin": {"web": "admin"},
    # 학급 전자칠판: Android 앱도 WebView 안의 웹 등록 화면을 쓴다(docs/EBOARD_PLAN.md 7.2)
    "classroom": {"web": "classroom"},
}


@dataclass
class Issued:
    device: Device
    token: str


def issue_pair_code(
    db: Session,
    kind: str,
    *,
    school_id: int,
    teacher_id: int | None = None,
    office_id: int | None = None,
    classroom_id: int | None = None,
    ttl: timedelta,
) -> tuple[str, PairingCode]:
    if kind not in PAIR_MATRIX:
        raise ValueError(f"알 수 없는 코드 종류: {kind}")
    if kind.startswith("teacher") and teacher_id is None:
        raise ValueError("교사 코드에는 teacher_id가 필요합니다")
    if kind in ("office_monitor", "kiosk", "board") and office_id is None:
        raise ValueError("장비 코드에는 office_id가 필요합니다")
    if kind == "classroom" and classroom_id is None:
        raise ValueError("전자칠판 코드에는 classroom_id가 필요합니다")
    _check_school(db, school_id, teacher_id, office_id, classroom_id)
    code = new_pair_code()
    row = PairingCode(
        school_id=school_id,
        code_hash=hash_secret(code),
        kind=kind,
        teacher_id=teacher_id,
        office_id=office_id,
        classroom_id=classroom_id,
        expires_at=clock.now() + ttl,
    )
    db.add(row)
    db.flush()
    return code, row


def _check_school(db: Session, school_id: int, teacher_id: int | None, office_id: int | None,
                  classroom_id: int | None) -> None:
    """코드의 대상(교사·교무실·학급)이 그 학교의 것인지(T1). 다른 학교 것을 가리키는 코드는 만들지 않는다."""
    for model, oid in ((Teacher, teacher_id), (Office, office_id), (Classroom, classroom_id)):
        if oid is not None:
            obj = db.get(model, oid)
            if obj is None or obj.school_id != school_id:
                raise ValueError("다른 학교의 대상입니다")


def redeem_pair_code(db: Session, raw_code: str, client: str, label: str) -> Issued | None:
    """성공하면 새 기기, 코드가 틀리거나 만료·사용됨이면 None."""
    now = clock.now()
    code = normalize_pair_code(raw_code)
    row = db.scalar(select(PairingCode).where(PairingCode.code_hash == hash_secret(code)))
    if row is None or row.used_at is not None or row.expires_at <= now:
        return None
    device_kind = PAIR_MATRIX[row.kind].get(client)
    if device_kind is None:
        raise ApiError(400, "wrong_client", "이 코드는 이 기기에서 쓸 수 없습니다.")
    # 먼저 도착한 요청만 코드를 쓴다.
    res = db.execute(
        update(PairingCode)
        .where(PairingCode.id == row.id, PairingCode.used_at.is_(None))
        .values(used_at=now)
    )
    if res.rowcount != 1:
        return None
    if row.teacher_id is not None:
        teacher = db.get(Teacher, row.teacher_id)
        if teacher is None or not teacher.active:
            return None
    if row.office_id is not None:
        office = db.get(Office, row.office_id)
        if office is None or not office.active:
            return None
    if row.classroom_id is not None:
        room = db.get(Classroom, row.classroom_id)
        if room is None or not room.active:
            return None
    return _create_device(db, row.school_id, device_kind, row.teacher_id, row.office_id, label, row.classroom_id)


def _create_device(
    db: Session, school_id: int, device_kind: str, teacher_id: int | None, office_id: int | None, label: str,
    classroom_id: int | None = None,
) -> Issued:
    now = clock.now()
    if device_kind == "teacher_agent":
        # 기본안(질문 B10): 교사당 노트북 1대. 새로 등록하면 이전 것을 폐기한다.
        old = db.scalars(
            select(Device).where(
                Device.teacher_id == teacher_id,
                Device.kind == "teacher_agent",
                Device.revoked_at.is_(None),
            )
        ).all()
        for d in old:
            # 폐기와 함께 열린 SSE도 끊는다(PLAN 13: 폐기 기기의 SSE 즉시 종료). 트레이 앱은 401을 받고 다시 등록을 안내한다.
            revoke_device(db, d, "replaced_agent")
    token = new_token()
    dev = Device(
        school_id=school_id,
        kind=device_kind,
        token_hash=hash_secret(token),
        teacher_id=teacher_id,
        office_id=office_id,
        classroom_id=classroom_id,
        label=label.strip()[:100],
        created_at=now,
        last_seen_at=now,
    )
    db.add(dev)
    db.flush()
    audit.record(db, "device.paired", f"device:{dev.id}", {"kind": device_kind}, actor_device_id=dev.id)
    log.info("기기 등록: kind=%s device=%s", device_kind, dev.id)
    return Issued(dev, token)


def _name_key(name: str) -> str:
    return "".join(name.split()).casefold()


NAME_PAIR_KINDS = {"agent": "teacher_agent", "web": "teacher_web", "app": "teacher_app"}


def pair_teacher_by_name(db: Session, name: str, label: str, teacher_id: int | None, client: str = "agent") -> Issued:
    """이름으로 교사 기기 등록(PC 앱·휴대폰 웹·교사 앱, 사용자 지시 2026-12-01). 명단에서 이름이 하나로 정해질 때만 등록한다.
    한 서버에 여러 학교가 있으면 다른 학교의 같은 이름도 고르기 목록에 학교 이름과 함께 나온다(T1)."""
    key = _name_key(name)
    teachers = [t for t in db.scalars(select(Teacher).where(Teacher.active.is_(True))).all() if _name_key(t.name) == key]
    if teacher_id is not None:
        teachers = [t for t in teachers if t.id == teacher_id]
    if not teachers:
        raise ApiError(404, "unknown_teacher", "명단에서 이 이름을 찾지 못했어요. 이름을 다시 확인해 주세요.")
    if len(teachers) > 1:
        offices = {o.id: o.name for o in db.scalars(select(Office)).all()}
        schools = {s.id: s.name for s in db.scalars(select(School)).all()}
        many = len({t.school_id for t in teachers}) > 1

        def where(t: Teacher) -> str:
            office = offices.get(t.office_id, "")
            return f"{schools.get(t.school_id) or '학교'} {office}".strip() if many else office

        choices = [{"teacher_id": t.id, "name": t.name, "office": where(t)} for t in teachers]
        raise ApiError(409, "ambiguous_name", "같은 이름의 선생님이 여러 분 계세요. 본인을 골라 주세요.", extra={"choices": choices})
    teacher = teachers[0]
    if client != "agent" and teacher.is_admin:
        # 웹·앱 기기는 관리 화면을 열 수 있다. 이름만으로는 관리자 권한을 받은 선생님으로 들어오지 못하게 한다.
        raise ApiError(403, "code_required", "관리자 권한이 있는 선생님은 등록 코드로 연결해 주세요.")
    return _create_device(db, teacher.school_id, NAME_PAIR_KINDS[client], teacher.id, teacher.office_id, label)


def validate_student_id(settings: Settings, student_id: str) -> str:
    sid = student_id.strip()
    if not re.fullmatch(settings.STUDENT_ID_REGEX, sid):
        raise ApiError(400, "invalid_student_id", "학번을 다시 확인해 주세요.")
    return sid


def ensure_student(db: Session, student_id: str) -> Student:
    st = db.get(Student, student_id)
    if st is None:
        st = Student(student_id=student_id, blocked=False, created_at=clock.now())
        db.add(st)
        db.flush()
    return st


def register_student_device(
    db: Session,
    settings: Settings,
    student_id: str,
    shared: bool,
    replace_device: Device | None,
    school_id: int,
) -> Issued:
    """학생 기기 등록. 기기당 학번 1개, 학번당 개인 기기 N대(초과 시 가장 오래된 것 폐기). 학번은 그 학교 안에서 센다(T1)."""
    now = clock.now()
    sid = validate_student_id(settings, student_id)
    ensure_student(db, sid)
    if replace_device is not None and replace_device.revoked_at is None:
        # 같은 브라우저에서 다시 등록하면 이전 등록을 폐기한다(기기당 학번 1개).
        replace_device.revoked_at = now
    if not shared:
        active = db.scalars(
            select(Device)
            .where(
                Device.school_id == school_id,
                Device.kind == "student_web",
                Device.student_id == sid,
                Device.shared.is_(False),
                Device.revoked_at.is_(None),
            )
            .order_by(Device.created_at, Device.id)
        ).all()
        excess = len(active) - (settings.STUDENT_PERSONAL_DEVICE_MAX - 1)
        for d in active[: max(excess, 0)]:
            d.revoked_at = now
            audit.record(
                db, "student.device_evicted", f"device:{d.id}", {"student_id": sid, "reason": "limit"}
            )
            log.info("학생 기기 한도 초과로 폐기: student=%s device=%s", mask_student_id(sid), d.id)
    token = new_token()
    dev = Device(
        school_id=school_id,
        kind="student_web",
        token_hash=hash_secret(token),
        student_id=sid,
        label="공용 컴퓨터" if shared else "",
        shared=shared,
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(seconds=settings.SHARED_SESSION_S) if shared else None,
    )
    db.add(dev)
    db.flush()
    audit.record(db, "student.registered", f"device:{dev.id}", {"student_id": sid, "shared": shared})
    return Issued(dev, token)


def revoke_device(db: Session, dev: Device, reason: str, actor_device_id: int | None = None) -> None:
    if dev.revoked_at is None:
        dev.revoked_at = clock.now()
        audit.record(db, "device.revoked", f"device:{dev.id}", {"reason": reason}, actor_device_id)
        from app.services.events import broker

        broker.close_device(dev.id)
