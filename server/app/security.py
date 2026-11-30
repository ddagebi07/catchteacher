"""토큰·코드 생성과 해시, 로그용 마스킹. PLAN 4.1, 4.3, 4.5."""

from __future__ import annotations

import hashlib
import re
import secrets

# 혼동 문자(0, O, 1, I) 제외. PLAN 4.3
PAIR_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
PAIR_CODE_LEN = 8


def new_token() -> str:
    """32바이트 난수 토큰(URL-safe)."""
    return secrets.token_urlsafe(32)


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def new_pair_code() -> str:
    return "".join(secrets.choice(PAIR_ALPHABET) for _ in range(PAIR_CODE_LEN))


def normalize_pair_code(raw: str) -> str:
    """사용자가 넣은 코드에서 공백·하이픈을 빼고 대문자로."""
    return re.sub(r"[\s-]", "", raw).upper()


def format_pair_code(code: str) -> str:
    """표시용: ABCD-EFGH."""
    return f"{code[:4]}-{code[4:]}"


def mask_student_id(student_id: str | None) -> str:
    """로그에는 12*** 처럼 가린다."""
    if not student_id:
        return "-"
    return student_id[:2] + "*" * max(len(student_id) - 2, 0)
