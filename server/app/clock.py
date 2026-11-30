"""현재 시각은 이 모듈의 now()로만 얻는다(CLAUDE.md). 테스트에서 set_now()로 바꾼다."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Seoul")

_fixed: datetime | None = None


def now() -> datetime:
    """UTC 기준 aware datetime."""
    if _fixed is not None:
        return _fixed
    return datetime.now(UTC)


def set_now(dt: datetime) -> None:
    global _fixed
    if dt.tzinfo is None:
        raise ValueError("aware datetime만 받습니다")
    _fixed = dt.astimezone(UTC)


def advance(**kwargs: float) -> datetime:
    """고정 시각을 앞으로 옮긴다(테스트용)."""
    set_now(now() + timedelta(**kwargs))
    return now()


def reset() -> None:
    global _fixed
    _fixed = None


def local_now() -> datetime:
    return now().astimezone(TZ)


def local_midnight_utc(d: date) -> datetime:
    """서울 날짜 d의 00:00을 UTC로."""
    return datetime.combine(d, time(0, 0), tzinfo=TZ).astimezone(UTC)
