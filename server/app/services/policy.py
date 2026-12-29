"""학교마다 다른 운영 규칙(일과시간, 학번 형식, 호출·알림 시간, 용건 이름, 기록 보관 기간).

사용자 지시 2026-12-29: 많은 사항을 학교별로 바꿀 수 있게 한다. 관리 화면 /admin/site에서 정하고 site_settings의
키 `policy`에 바꾼 값만 저장한다. 정하지 않은 값은 서버 설정(env, TC_*)을 따른다.

for_school()은 서버 설정에 학교 값을 덮어쓴 Settings를 돌려준다. 판정·알림 코드는 이 값을 받아 그대로 쓴다.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import Field, model_validator
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import CALL_CATEGORIES, SiteSetting
from app.schemas import Strict

KEY = "policy"
HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"
DEFAULT_CATEGORY_LABELS = {"question": "질문", "consult": "상담", "submit": "제출", "etc": "기타"}


class StudentIdFormat(Strict):
    """학년·반·번호를 차례로 이어 쓴 숫자 학번. 자릿수와 가장 큰 값을 학교가 정한다."""

    grade_digits: int = Field(1, ge=1, le=2)
    class_digits: int = Field(2, ge=1, le=2)
    number_digits: int = Field(2, ge=1, le=2)
    grade_max: int = Field(3, ge=1, le=99)
    class_max: int = Field(10, ge=1, le=99)
    number_max: int = Field(30, ge=1, le=99)

    @model_validator(mode="after")
    def _fits(self) -> StudentIdFormat:
        for name in ("grade", "class", "number"):
            if getattr(self, f"{name}_max") >= 10 ** getattr(self, f"{name}_digits"):
                raise ValueError(f"{name}: 가장 큰 값이 자릿수보다 깁니다")
        return self

    @property
    def length(self) -> int:
        return self.grade_digits + self.class_digits + self.number_digits

    def regex(self) -> str:
        def part(name: str) -> str:
            digits, top = getattr(self, f"{name}_digits"), getattr(self, f"{name}_max")
            return f"(?P<{name}>{'|'.join(str(n).zfill(digits) for n in range(1, top + 1))})"

        return f"^{part('grade')}{part('class')}{part('number')}$"


class CallCategoryPolicy(Strict):
    """용건 버튼 하나. code는 고정(통계·DB), 이름과 사용 여부만 학교가 정한다."""

    code: Literal["question", "consult", "submit", "etc"]
    label: str = Field(min_length=1, max_length=10)
    enabled: bool = True


class Policy(Strict):
    """학교가 바꾼 값. None은 '서버 기본값을 따름'."""

    work_start: str | None = Field(default=None, pattern=HHMM)
    work_end: str | None = Field(default=None, pattern=HHMM)
    student_id: StudentIdFormat | None = None
    call_ttl_s: int | None = Field(default=None, ge=30, le=1800)
    escalation_step_s: int | None = Field(default=None, ge=5, le=600)
    call_cooldown_s: int | None = Field(default=None, ge=0, le=3600)
    call_daily_limit: int | None = Field(default=None, ge=1, le=100)
    teacher_pending_max: int | None = Field(default=None, ge=1, le=50)
    board_tts_mode: Literal["immediate", "unreachable", "off"] | None = None
    lunch_ask_after_min: int | None = Field(default=None, ge=0, le=60)
    class_notice_lead_min: int | None = Field(default=None, ge=0, le=30)
    student_call_fallback_s: int | None = Field(default=None, ge=5, le=600)
    student_call_ttl_s: int | None = Field(default=None, ge=60, le=3600)
    retention_days: int | None = Field(default=None, ge=30, le=1095)
    categories: list[CallCategoryPolicy] | None = None

    @model_validator(mode="after")
    def _check(self) -> Policy:
        if self.categories is not None:
            codes = [c.code for c in self.categories]
            if sorted(codes) != sorted(CALL_CATEGORIES):
                raise ValueError("용건은 네 가지를 한 번씩 보내야 합니다")
            if not any(c.enabled for c in self.categories):
                raise ValueError("용건을 하나 이상 켜 주세요")
        return self


# Policy 항목 → Settings 항목(이름이 같은 것은 대문자로 바꾼 것)
_FIELDS = ("work_start", "work_end", "call_ttl_s", "escalation_step_s", "call_cooldown_s", "call_daily_limit",
           "teacher_pending_max", "board_tts_mode", "lunch_ask_after_min", "class_notice_lead_min",
           "student_call_fallback_s", "student_call_ttl_s", "retention_days")


def load(db: Session, school_id: int) -> Policy:
    row = db.get(SiteSetting, (school_id, KEY))
    return Policy.model_validate(row.value) if row is not None else Policy()


def for_school(db: Session, settings: Settings, school_id: int) -> Settings:
    """서버 설정에 그 학교의 값을 덮어쓴 설정."""
    p = load(db, school_id)
    over: dict[str, Any] = {f.upper(): getattr(p, f) for f in _FIELDS if getattr(p, f) is not None}
    if p.student_id is not None:
        over["STUDENT_ID_REGEX"] = p.student_id.regex()
    return settings.model_copy(update=over) if over else settings


def save(db: Session, settings: Settings, school_id: int, policy: Policy) -> None:
    """바꾼 값만 저장한다. 일과 시작·끝은 서버 기본값과 섞여도 순서가 맞아야 한다."""
    if (policy.work_start or settings.WORK_START) >= (policy.work_end or settings.WORK_END):
        raise ValueError("일과 끝 시각은 시작 시각보다 늦어야 합니다.")
    value = policy.model_dump(exclude_none=True)
    row = db.get(SiteSetting, (school_id, KEY))
    if row is None:
        db.add(SiteSetting(school_id=school_id, key=KEY, value=value))
    else:
        row.value = value
    db.flush()


def _default_format(settings: Settings) -> StudentIdFormat | None:
    """서버 설정의 학번 규칙이 기본값이면 그 구조. 직접 적은 정규식이면 알 수 없으므로 None."""
    default = Settings.model_fields["STUDENT_ID_REGEX"].default
    return StudentIdFormat() if settings.STUDENT_ID_REGEX == default else None


def categories(p: Policy) -> list[dict]:
    if p.categories is not None:
        return [c.model_dump() for c in p.categories]
    return [{"code": c, "label": DEFAULT_CATEGORY_LABELS[c], "enabled": True} for c in CALL_CATEGORIES]


def category_enabled(db: Session, school_id: int, code: str) -> bool:
    return any(c["code"] == code and c["enabled"] for c in categories(load(db, school_id)))


def public(db: Session, settings: Settings, school_id: int) -> dict:
    """화면이 쓰는 학교 규칙(snapshot의 `rules`). 최종 검사는 언제나 서버가 한다."""
    p = load(db, school_id)
    fmt = p.student_id or _default_format(settings)
    regex = for_school(db, settings, school_id).STUDENT_ID_REGEX
    return {
        # JavaScript에서 쓰도록 이름 그룹을 보통 그룹으로 바꾼다
        "student_id_pattern": re.sub(r"\(\?P<\w+>", "(", regex),
        "student_id_length": fmt.length if fmt is not None else None,
        "categories": categories(p),
    }


def admin_view(db: Session, settings: Settings, school_id: int) -> dict:
    """관리 화면: 학교가 정한 값(values)과 정하지 않았을 때의 서버 기본값(defaults)."""
    p = load(db, school_id)
    fmt = _default_format(settings)
    defaults: dict[str, Any] = {f: getattr(settings, f.upper()) for f in _FIELDS}
    if defaults["board_tts_mode"] == "unanswered":  # 옛 이름, immediate와 같다
        defaults["board_tts_mode"] = "immediate"
    defaults["student_id"] = fmt.model_dump() if fmt is not None else None
    defaults["categories"] = categories(Policy())
    return {"values": p.model_dump(), "defaults": defaults}
