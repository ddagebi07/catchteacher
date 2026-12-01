"""알아보기 쉬운 CSV 양식(사용자 지시 2026-12-01). 머리글이 한국어이고, 표 모양이 학교에서 쓰는 모양과 같다.

    교무실.csv     교무실
    선생님.csv     선생님,교무실
    교시표.csv     요일,교시,시작,끝          예) 월~금,1,09:00,09:50 / 월~금,점심,12:50,13:40
    시간표.csv     선생님,월,화,수,목,금      예) 홍길동,1 3,2,,5 6,   ← 칸에는 수업하는 교시 번호
                                             예) 홍길동,1(1-1) 3(2-5),…  ← 괄호 안은 수업하는 곳(선택)
    학사일정.csv   날짜,운영                 예) 2027-05-05,휴일 / 2027-05-08,월요일 시간표

- 교시 칸이 숫자면 수업, "점심"은 점심, "방과 후"는 방과 후, 그 밖의 글(조회, 쉬는 시간 등)은 쉬는 시간이다.
- 요일은 "월", "월~금", "월수금", "평일", "매일"처럼 쓴다. 시간표 칸의 교시 번호는 띄어쓰기나 쉼표로 나눈다.
- 예전 영어 머리글 양식(PLAN 10)도 그대로 받는다. 여기서는 새 양식을 예전 양식의 행으로 바꿔 importer에 넘긴다.
  시간표만은 교시 번호를 DB의 칸으로 바꿔야 해서 "class_no"를 넘기고 importer가 바꾼다.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import time

DAYS = "월화수목금토일"

NEW_HEADERS = {
    "offices": ["교무실"],
    "teachers": ["선생님", "교무실"],
    "periods": ["요일", "교시", "시작", "끝"],
    "calendar": ["날짜", "운영"],
}
# 시간표는 "선생님" 다음에 요일 칸들(월~일 중 일부, 순서 자유)


class FormError(Exception):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("\n".join(errors))
        self.errors = errors


def day_name(wd: int) -> str:
    return DAYS[wd - 1] if 1 <= wd <= 7 else str(wd)


def parse_days(spec: str) -> list[int] | None:
    """'월~금' → [1..5], '월수금' → [1,3,5], '평일', '매일', '월요일', '월, 수' 등."""
    s = spec.replace(" ", "").replace("요일", "")
    if s in ("평일", "주중"):
        return [1, 2, 3, 4, 5]
    if s in ("매일", "전체", "모든요일"):
        return list(range(1, 8))
    m = re.fullmatch(rf"([{DAYS}])[~\-–]([{DAYS}])", s)
    if m:
        a, b = DAYS.index(m.group(1)) + 1, DAYS.index(m.group(2)) + 1
        return list(range(a, b + 1)) if a <= b else None
    s = re.sub(r"[,·/]", "", s)
    if s and all(c in DAYS for c in s) and len(set(s)) == len(s):
        return sorted(DAYS.index(c) + 1 for c in s)
    return None


def days_spec(days: list[int]) -> str:
    """내보내기용: 이어지는 요일은 '월~금', 아니면 '월수금'."""
    days = sorted(days)
    if len(days) > 2 and days == list(range(days[0], days[-1] + 1)):
        return f"{day_name(days[0])}~{day_name(days[-1])}"
    return "".join(day_name(d) for d in days)


def _time(v: str) -> time | None:
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", v.strip())
    return time(int(m.group(1)), int(m.group(2))) if m else None


def period_cell(v: str) -> tuple[str, str, int | None]:
    """교시 칸 → (kind, label, 수업 번호). '1', '1교시' → class."""
    s = v.strip()
    m = re.fullmatch(r"(\d{1,2})\s*(교시)?", s)
    if m:
        n = int(m.group(1))
        return "class", f"{n}교시", n
    compact = s.replace(" ", "")
    if compact == "점심" or compact.startswith("점심"):
        return "lunch", s, None
    if compact in ("방과후", "방과후학교"):
        return "after", s, None
    return "break", s, None


def class_number(label: str) -> int | None:
    m = re.fullmatch(r"(\d{1,2})\s*교시", label.strip())
    return int(m.group(1)) if m else None


_SLOT = re.compile(r"\s*(\d{1,2})\s*(?:교시)?\s*(?:\(\s*([^()]*?)\s*\))?\s*[,·/]?")


def class_slots(cell: str) -> list[tuple[int, str, str]] | None:
    """시간표 칸: '1 3', '1,3', '1교시, 3교시', '1(1-1) 3(2-5)', '1(1-1:국어) 3(:수학)'
    → [(교시, 장소, 과목)]. 괄호 안 첫 ':' 뒤가 과목이다(사용자 승인 2026-12-01). 없으면 ''.
    빈 칸은 []. 형식에 맞지 않는 글이 있으면 None."""
    out: list[tuple[int, str, str]] = []
    pos = 0
    s = cell.strip()
    while pos < len(s):
        m = _SLOT.match(s, pos)
        if not m or m.end() == pos:
            return None
        inner = (m.group(2) or "").replace("：", ":")
        place, _, subject = inner.partition(":")
        out.append((int(m.group(1)), " ".join(place.split()), " ".join(subject.split())))
        pos = m.end()
    return out


def slot_text(n: int, place: str | None, subject: str | None = None) -> str:
    inner = (place or "") + (f":{subject}" if subject else "")
    return f"{n}({inner})" if inner else str(n)


def _reader(text: str) -> tuple[list[str], list[tuple[int, list[str]]]]:
    reader = csv.reader(io.StringIO(text.removeprefix("﻿")))
    try:
        header = [h.strip().removeprefix("﻿") for h in next(reader)]
    except StopIteration as e:
        raise FormError(["빈 파일입니다"]) from e
    rows = []
    for ln, rec in enumerate(reader, start=2):
        if not any(c.strip() for c in rec):
            continue
        rows.append((ln, rec))
    return header, rows


def is_timetable_grid(header: list[str]) -> bool:
    return len(header) >= 2 and header[0] == "선생님" and all(parse_days(h) and len(h.replace("요일", "")) == 1
                                                             for h in header[1:])


def convert(text: str, kind: str, legacy_header: list[str]) -> list[tuple[int, dict[str, str]]] | None:
    """새 양식이면 예전 양식의 행으로 바꿔 돌려준다. 새 양식이 아니면 None."""
    header, rows = _reader(text)
    if kind == "timetable" and is_timetable_grid(header):
        return _timetable(header, rows)
    if header != NEW_HEADERS.get(kind):
        return None
    errors: list[str] = []
    out: list[tuple[int, dict[str, str]]] = []
    for ln, rec in rows:
        if len(rec) != len(header):
            errors.append(f"{ln}행: 칸이 {len(header)}개여야 합니다({','.join(header)})")
            continue
        r = [c.strip() for c in rec]
        if kind == "offices":
            out.append((ln, {"name": r[0]}))
        elif kind == "teachers":
            out.append((ln, {"name": r[0], "office": r[1]}))
        elif kind == "calendar":
            conv = _calendar_row(ln, r, errors)
            if conv:
                out.append((ln, conv))
    if kind == "periods":
        return _periods(rows, header)
    if errors:
        raise FormError(errors)
    return out


def _calendar_row(ln: int, r: list[str], errors: list[str]) -> dict[str, str] | None:
    date_s, op = r[0], r[1].replace(" ", "")
    if op in ("휴일", "쉼", "쉬는날", "휴업", "방학"):
        return {"date": date_s, "type": "holiday", "use_weekday": ""}
    m = re.fullmatch(rf"([{DAYS}])(요일)?(시간표)?(로)?(운영)?", op)
    if m:
        return {"date": date_s, "type": "use_weekday", "use_weekday": str(DAYS.index(m.group(1)) + 1)}
    errors.append(f"{ln}행: 운영은 '휴일' 또는 '월요일 시간표'처럼 적습니다(지금: {r[1] or '빈 칸'})")
    return None


def _periods(rows: list[tuple[int, list[str]]], header: list[str]) -> list[tuple[int, dict[str, str]]]:
    errors: list[str] = []
    per_day: dict[int, list[tuple[time, int, dict[str, str]]]] = {}
    for ln, rec in rows:
        if len(rec) != len(header):
            errors.append(f"{ln}행: 칸이 {len(header)}개여야 합니다({','.join(header)})")
            continue
        days_s, cell, start_s, end_s = (c.strip() for c in rec)
        days = parse_days(days_s)
        st, en = _time(start_s), _time(end_s)
        if days is None:
            errors.append(f"{ln}행: 요일은 '월', '월~금', '월수금'처럼 적습니다(지금: {days_s or '빈 칸'})")
        if not cell:
            errors.append(f"{ln}행: 교시가 비었습니다(수업이면 숫자, 아니면 '점심'·'쉬는 시간' 등)")
        if st is None or en is None:
            errors.append(f"{ln}행: 시작·끝은 09:00처럼 24시간제로 적습니다")
        if days is None or not cell or st is None or en is None:
            continue
        kind, label, _n = period_cell(cell)
        for d in days:
            per_day.setdefault(d, []).append(
                (st, ln, {"weekday": str(d), "kind": kind, "label": label,
                          "start": start_s.strip(), "end": end_s.strip()})
            )
    if errors:
        raise FormError(errors)
    out: list[tuple[int, dict[str, str]]] = []
    for d, items in sorted(per_day.items()):
        seen: dict[str, int] = {}
        for i, (_st, ln, row) in enumerate(sorted(items, key=lambda x: (x[0], x[1])), start=1):
            if row["kind"] == "class":
                if row["label"] in seen:
                    errors.append(f"{ln}행: {day_name(d)}요일 {row['label']}이(가) {seen[row['label']]}행과 겹칩니다")
                seen[row["label"]] = ln
            out.append((ln, {**row, "period": str(i)}))
    if errors:
        raise FormError(errors)
    return out


def _timetable(header: list[str], rows: list[tuple[int, list[str]]]) -> list[tuple[int, dict[str, str]]]:
    errors: list[str] = []
    days = [DAYS.index(h.replace("요일", "")) + 1 for h in header[1:]]
    if len(set(days)) != len(days):
        raise FormError(["머리글에 같은 요일이 두 번 있습니다"])
    out: list[tuple[int, dict[str, str]]] = []
    for ln, rec in rows:
        rec = rec + [""] * (len(header) - len(rec))
        if len(rec) > len(header) and any(c.strip() for c in rec[len(header):]):
            errors.append(f"{ln}행: 칸이 머리글보다 많습니다")
            continue
        name = rec[0].strip()
        if not name:
            errors.append(f"{ln}행: 선생님 이름이 비었습니다")
            continue
        for d, cell in zip(days, rec[1:len(header)], strict=True):
            slots = class_slots(cell)
            if slots is None:
                errors.append(f"{ln}행 {day_name(d)}: 교시 번호를 적습니다(예: 1 3 5, 장소까지 1(1-1) 3(2-5), 과목까지 1(1-1:국어)). 지금: {cell.strip()}")
                continue
            nums = [n for n, _, _ in slots]
            if len(set(nums)) != len(nums):
                errors.append(f"{ln}행 {day_name(d)}: 같은 교시가 두 번 있습니다")
                continue
            for n, place, subject in slots:
                if len(place) > 50:
                    errors.append(f"{ln}행 {day_name(d)}: 장소는 50자까지입니다")
                    continue
                if len(subject) > 30:
                    errors.append(f"{ln}행 {day_name(d)}: 과목은 30자까지입니다")
                    continue
                out.append((ln, {"teacher": name, "weekday": str(d), "class_no": str(n), "place": place,
                                 "subject": subject}))
        if not any(r[1]["teacher"] == name for r in out):
            out.append((ln, {"teacher": name, "weekday": "", "class_no": "", "place": "", "subject": ""}))  # 수업 없는 선생님(이름만 확인)
    if errors:
        raise FormError(errors)
    return out


def write(rows: list[list[object]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerows(rows)
    return buf.getvalue()
