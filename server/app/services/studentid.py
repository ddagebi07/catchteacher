"""학번 해석(docs/EBOARD_PLAN.md 4.1).

학번의 자릿수와 뜻은 학교마다 다르므로 코드에 적지 않는다. 설정 STUDENT_ID_REGEX의 이름 그룹
grade(학년), class(반), number(번호)로 읽는다(사용자 지시 2026-12-01: 어떤 정보도 하드코딩하지 않는다).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.config import Settings
from app.errors import ApiError

GROUPS = ("grade", "class", "number")


@dataclass(frozen=True)
class StudentNo:
    student_id: str
    grade: int
    class_no: int
    number: int


def can_parse(settings: Settings) -> bool:
    return all(g in re.compile(settings.STUDENT_ID_REGEX).groupindex for g in GROUPS)


def parse(settings: Settings, raw: str) -> StudentNo:
    s = (raw or "").strip()
    m = re.fullmatch(settings.STUDENT_ID_REGEX, s)
    if m is None:
        raise ApiError(400, "bad_student_id", "학번을 다시 확인해 주세요.")
    if not can_parse(settings):
        raise ApiError(500, "student_id_format", "학번 형식 설정에 학년·반·번호(grade, class, number) 구분이 없습니다. 관리자에게 알려 주세요.")
    return StudentNo(student_id=s, grade=int(m["grade"]), class_no=int(m["class"]), number=int(m["number"]))
