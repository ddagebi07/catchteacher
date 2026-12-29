"""학교 등록 코드(사용자 승인 2026-12-29, 상용화 1단계).

이름만으로 선생님 기기를 등록하지 못하게, 관리자가 정한 시간 동안만 쓰는 학교 코드를 함께 받는다.
- 학교마다 하나. 새로 열면 이전 코드는 바로 못 쓴다. 관리자가 언제든 닫을 수 있다.
- 여러 선생님이 같은 코드를 쓴다(1회용이 아님). 그래서 관리자 권한이 있는 선생님의 웹·앱은 1회용 코드로만 등록한다.
- 코드는 해시로만 저장하고 로그·감사 기록·URL에 남기지 않는다.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import clock
from app.models import School, SchoolJoinCode
from app.security import hash_secret, new_pair_code, normalize_pair_code


def open_code(db: Session, school_id: int, hours: int) -> tuple[str, datetime]:
    now = clock.now()
    code = new_pair_code()
    row = db.get(SchoolJoinCode, school_id)
    if row is None:
        row = SchoolJoinCode(school_id=school_id)
        db.add(row)
    row.code_hash, row.created_at, row.expires_at = hash_secret(code), now, now + timedelta(hours=hours)
    db.flush()
    return code, row.expires_at


def expires_at(db: Session, school_id: int) -> datetime | None:
    """지금 열려 있으면 끝나는 시각."""
    row = db.get(SchoolJoinCode, school_id)
    return row.expires_at if row is not None and row.expires_at > clock.now() else None


def close(db: Session, school_id: int) -> None:
    db.execute(delete(SchoolJoinCode).where(SchoolJoinCode.school_id == school_id))


def school_for(db: Session, raw: str) -> int | None:
    """열려 있는 코드면 그 학교 ID."""
    return db.scalar(
        select(SchoolJoinCode.school_id)
        .join(School, School.id == SchoolJoinCode.school_id)
        .where(SchoolJoinCode.code_hash == hash_secret(normalize_pair_code(raw)),
               SchoolJoinCode.expires_at > clock.now(), School.active.is_(True))
    )
