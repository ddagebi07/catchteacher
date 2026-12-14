"""학교마다 다른 정보(site_settings 표, 학교별). 사용자 지시 2026-12-01: 다른 학교로 넓힐 수 있게 어떤 정보도 하드코딩하지 않는다.

값은 관리 화면(/admin/site)에서 정한다. 코드에는 키와 빈 기본값만 있다. 비밀값(NEIS 키 등)은 여기 두지 않고 env에 둔다.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import School, SiteSetting

# 학교 이름은 schools.name에 둔다(학교 추가 화면과 같은 값, T1). 화면에는 다른 설정과 함께 보인다.
SCHOOL_NAME = "school_name"

# 키 → (빈 기본값, 설명)
KEYS: dict[str, tuple[Any, str]] = {
    "service_name": ("", "칠판 머리글의 서비스 이름"),
    "school_name": ("", "학교 이름"),
    "neis_office_code": ("", "NEIS 시도교육청 코드(ATPT_OFCDC_SC_CODE)"),
    "neis_school_code": ("", "NEIS 학교 코드(SD_SCHUL_CODE)"),
    # 칠판 표시의 학교 공통 기본값(칠판 앱에서 칠판마다 덮어쓸 수 있다, 명세 5.0)
    "board_display": ({}, "칠판 표시 기본값(띠 위치·높이·글자 크기·흐름 속도·보일 항목)"),
}


def get_all(db: Session, school_id: int) -> dict[str, Any]:
    out = {k: default for k, (default, _desc) in KEYS.items()}
    for row in db.scalars(select(SiteSetting).where(SiteSetting.school_id == school_id)).all():
        if row.key in KEYS and row.key != SCHOOL_NAME:
            out[row.key] = row.value
    school = db.get(School, school_id)
    out[SCHOOL_NAME] = school.name if school is not None else ""
    return out


def get(db: Session, school_id: int, key: str) -> Any:
    if key == SCHOOL_NAME:
        school = db.get(School, school_id)
        return school.name if school is not None else ""
    row = db.get(SiteSetting, (school_id, key))
    return row.value if row is not None else KEYS[key][0]


def update(db: Session, school_id: int, values: dict[str, Any]) -> dict[str, Any]:
    for k, v in values.items():
        if k not in KEYS:
            continue
        if k == SCHOOL_NAME:
            school = db.get(School, school_id)
            if school is not None:
                school.name = " ".join(str(v or "").split())[:50]
            continue
        row = db.get(SiteSetting, (school_id, k))
        if row is None:
            db.add(SiteSetting(school_id=school_id, key=k, value=v))
        else:
            row.value = v
    db.flush()
    return get_all(db, school_id)


def public(db: Session, school_id: int) -> dict[str, Any]:
    """칠판 등 화면에 보낼 값(비밀값 없음)."""
    s = get_all(db, school_id)
    return {"service_name": s["service_name"], "school_name": s["school_name"], "board_display": s["board_display"]}
