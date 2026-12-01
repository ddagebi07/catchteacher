"""NEIS 교육정보 개방 포털 연동(docs/EBOARD_PLAN.md 6.1): 급식, 학사일정, 학교 찾기.

- 서버만 부르고 결과는 neis_cache에 필요한 칸만 저장한다. 칠판은 서버에서만 받는다.
- 키(NEIS_API_KEY)는 env의 비밀값이다. NEIS는 키를 URL 쿼리로 받으므로 요청 주소를 로그에 남기지 않는다.
- 교육청·학교 코드는 관리 화면(site_settings)에서 정한다. 하드코딩하지 않는다.
- 응답 형식: {"<서비스>": [{"head": [{"list_total_count": n}, {"RESULT": {"CODE": "INFO-000", …}}]}, {"row": [...]}]}
  자료가 없으면 {"RESULT": {"CODE": "INFO-200", …}}. 실제 키로 확인하기 전까지 이 형식은 미확인이다.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app import clock
from app.config import Settings
from app.models import NeisCache
from app.services import site

log = logging.getLogger(__name__)

Fetch = Callable[[str], bytes]


class NeisError(Exception):
    pass


def _default_fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=10) as r:  # noqa: S310 - 고정된 https 주소
        return r.read()


def call(settings: Settings, service: str, params: dict[str, str], fetch: Fetch | None = None) -> list[dict]:
    if not settings.NEIS_API_KEY:
        raise NeisError("NEIS 키가 설정되지 않았습니다")
    q = {"KEY": settings.NEIS_API_KEY, "Type": "json", "pIndex": "1", "pSize": "1000", **params}
    url = f"{settings.NEIS_BASE_URL}/{service}?{urllib.parse.urlencode(q)}"
    try:
        raw = (fetch or _default_fetch)(url)
        data = json.loads(raw)
    except Exception as e:  # noqa: BLE001 - 주소(키 포함)는 남기지 않는다
        raise NeisError(f"{service} 요청 실패: {type(e).__name__}") from None
    if "RESULT" in data:  # 자료 없음 또는 오류
        code = data["RESULT"].get("CODE", "")
        if code == "INFO-200":
            return []
        raise NeisError(f"{service}: {code} {data['RESULT'].get('MESSAGE', '')}")
    rows: list[dict] = []
    for part in data.get(service, []):
        rows.extend(part.get("row", []))
    return rows


def _codes(db: Session, school_id: int) -> dict[str, str]:
    s = site.get_all(db, school_id)
    if not s["neis_office_code"] or not s["neis_school_code"]:
        raise NeisError("NEIS 교육청·학교 코드가 설정되지 않았습니다")
    return {"ATPT_OFCDC_SC_CODE": s["neis_office_code"], "SD_SCHUL_CODE": s["neis_school_code"]}


def enabled(db: Session, settings: Settings, school_id: int) -> bool:
    s = site.get_all(db, school_id)
    return bool(settings.NEIS_API_KEY and s["neis_office_code"] and s["neis_school_code"])


def find_school(settings: Settings, name: str, fetch: Fetch | None = None) -> list[dict]:
    rows = call(settings, "schoolInfo", {"SCHUL_NM": name}, fetch)
    return [{"name": r.get("SCHUL_NM"), "office_code": r.get("ATPT_OFCDC_SC_CODE"),
             "office_name": r.get("ATPT_OFCDC_SC_NM"), "school_code": r.get("SD_SCHUL_CODE"),
             "address": r.get("ORG_RDNMA")} for r in rows]


def _ymd(d: date) -> str:
    return d.strftime("%Y%m%d")


def parse_meals(rows: list[dict]) -> dict[str, list[dict]]:
    """날짜(YYYY-MM-DD) → [{meal: '중식', dishes: [...], kcal}]. 요리 뒤 알레르기 번호 '(1.2.5)'는 뺀다."""
    out: dict[str, list[dict]] = {}
    for r in rows:
        ymd = str(r.get("MLSV_YMD", ""))
        if len(ymd) != 8:
            continue
        key = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:]}"
        dishes = [re.sub(r"\s*\([\d.\s]+\)\s*$", "", x).strip()
                  for x in re.split(r"<br\s*/?>", str(r.get("DDISH_NM", ""))) if x.strip()]
        out.setdefault(key, []).append({"meal": r.get("MMEAL_SC_NM", ""), "dishes": dishes, "kcal": r.get("CAL_INFO", "")})
    return out


def parse_schedule(rows: list[dict]) -> dict[str, list[dict]]:
    """날짜 → [{name, kind}]. kind는 NEIS의 수업공제일 구분(예: 휴업일)."""
    out: dict[str, list[dict]] = {}
    for r in rows:
        ymd = str(r.get("AA_YMD", ""))
        name = str(r.get("EVENT_NM", "")).strip()
        if len(ymd) != 8 or not name or name == "토요휴업일":
            continue
        key = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:]}"
        out.setdefault(key, []).append({"name": name, "kind": r.get("SBTR_DD_SC_NM", "")})
    return out


def _store(db: Session, school_id: int, kind: str, key: str, payload: object) -> None:
    row = db.get(NeisCache, (school_id, kind, key))
    now = clock.now()
    if row is None:
        db.add(NeisCache(school_id=school_id, kind=kind, key=key, payload=payload, fetched_at=now))
    else:
        row.payload, row.fetched_at = payload, now


def refresh(
    db: Session, settings: Settings, school_id: int, start: date, days: int = 7, fetch: Fetch | None = None
) -> dict[str, int]:
    """start부터 days일의 급식과 그 달·다음 달 학사일정을 가져와 캐시에 둔다. 실패하면 NeisError(캐시는 그대로)."""
    codes = _codes(db, school_id)
    end = start + timedelta(days=days - 1)
    meals = parse_meals(call(settings, "mealServiceDietInfo",
                             {**codes, "MLSV_FROM_YMD": _ymd(start), "MLSV_TO_YMD": _ymd(end)}, fetch))
    for i in range(days):
        k = (start + timedelta(days=i)).isoformat()
        _store(db, school_id, "meal", k, meals.get(k, []))
    sched_end = (start.replace(day=1) + timedelta(days=62)).replace(day=1) - timedelta(days=1)
    sched = parse_schedule(call(settings, "SchoolSchedule",
                                {**codes, "AA_FROM_YMD": _ymd(start.replace(day=1)), "AA_TO_YMD": _ymd(sched_end)}, fetch))
    d = start.replace(day=1)
    while d <= sched_end:
        _store(db, school_id, "schedule", d.isoformat(), sched.get(d.isoformat(), []))
        d += timedelta(days=1)
    db.flush()
    return {"meal_days": days, "schedule_days": len(sched)}


def cached(db: Session, school_id: int, kind: str, key: str) -> object | None:
    row = db.get(NeisCache, (school_id, kind, key))
    return row.payload if row is not None else None


def upcoming_schedule(db: Session, school_id: int, start: date, days: int = 14) -> list[dict]:
    out = []
    for i in range(days):
        d = start + timedelta(days=i)
        for ev in cached(db, school_id, "schedule", d.isoformat()) or []:
            out.append({"date": d.isoformat(), **ev})
    return out
