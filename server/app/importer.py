"""CSV 가져오기. PLAN 10장.

- UTF-8(BOM 허용). 머리글은 정확히 맞아야 한다.
- 파일 전체가 유효할 때만 한 트랜잭션으로 반영한다. 오류가 하나라도 있으면 아무것도 바꾸지 않는다.
- CSV는 "원하는 전체 상태"다. 파일에 없는 행은 삭제(교무실·교사는 비활성화)로 보여 준다.
- `dry_run`이면 추가·변경·삭제 목록만 돌려준다.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, time
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import csvforms
from app.csvforms import day_name
from app.models import PERIOD_KINDS, CalendarDay, CallRule, Office, Period, Teacher, TimetableEntry

HEADERS = {
    "offices": ["name"],
    "teachers": ["name", "office"],
    "periods": ["weekday", "period", "kind", "label", "start", "end"],
    "timetable": ["teacher", "weekday", "period"],
    "calendar": ["date", "type", "use_weekday"],
}


EXAMPLE_HEADER = {
    "offices": "교무실",
    "teachers": "선생님,교무실",
    "periods": "요일,교시,시작,끝",
    "timetable": "선생님,월,화,수,목,금",
    "calendar": "날짜,운영",
}


class ImportError_(Exception):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("\n".join(errors))
        self.errors = errors


@dataclass
class Plan:
    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = [f"+ {x}" for x in self.added] + [f"~ {x}" for x in self.changed] + [f"- {x}" for x in self.removed]
        out += [f"! {x}" for x in self.notes]
        if not (self.added or self.changed or self.removed):
            out.insert(0, "(변경 없음)")
        return out


def read_csv(path: Path | str, kind: str) -> list[tuple[int, dict[str, str]]]:
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise ImportError_([f"UTF-8 파일이 아닙니다: {e}"]) from e
    return parse_csv(text, kind)


def parse_csv(text: str, kind: str) -> list[tuple[int, dict[str, str]]]:
    """CSV 글자열을 행 목록으로. 관리자 웹 올리기도 이 함수를 쓴다."""
    text = text.removeprefix("\ufeff")
    try:
        converted = csvforms.convert(text, kind, HEADERS[kind])
    except csvforms.FormError as e:
        raise ImportError_(e.errors) from e
    if converted is not None:
        return converted
    reader = csv.reader(io.StringIO(text))
    try:
        header = [h.strip() for h in next(reader)]
    except StopIteration as e:
        raise ImportError_(["빈 파일입니다"]) from e
    if header != HEADERS[kind]:
        raise ImportError_([f"첫 줄(머리글)이 양식과 다릅니다. 이렇게 시작해야 합니다: {EXAMPLE_HEADER[kind]} / 지금: {','.join(header)}"])
    rows = []
    for lineno, rec in enumerate(reader, start=2):
        if not any(c.strip() for c in rec):
            continue
        if len(rec) != len(header):
            raise ImportError_([f"{lineno}행: 칸 수가 {len(header)}개가 아닙니다"])
        rows.append((lineno, {h: c.strip() for h, c in zip(header, rec, strict=True)}))
    return rows


def _int(v: str, lo: int, hi: int) -> int | None:
    if not re.fullmatch(r"\d+", v):
        return None
    n = int(v)
    return n if lo <= n <= hi else None


def _time(v: str) -> time | None:
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", v)
    return time(int(m.group(1)), int(m.group(2))) if m else None


# ── 교무실 ─────────────────────────────────────────
def import_offices(db: Session, rows: list[tuple[int, dict[str, str]]], dry_run: bool, sid: int) -> Plan:
    errors: list[str] = []
    names: dict[str, int] = {}
    for ln, r in rows:
        n = r["name"]
        if not n:
            errors.append(f"{ln}행: 이름이 비었습니다")
        elif n in names:
            errors.append(f"{ln}행: '{n}'이(가) {names[n]}행과 중복입니다")
        else:
            names[n] = ln
    if errors:
        raise ImportError_(errors)
    plan = Plan()
    existing = {o.name: o for o in db.scalars(select(Office).where(Office.school_id == sid)).all()}
    for n in names:
        o = existing.get(n)
        if o is None:
            plan.added.append(f"교무실 {n}")
        elif not o.active:
            plan.changed.append(f"교무실 {n}: 다시 활성화")
    for n, o in existing.items():
        if n not in names and o.active:
            plan.removed.append(f"교무실 {n} (비활성화)")
            if db.scalar(select(Teacher.id).where(Teacher.office_id == o.id, Teacher.active.is_(True))):
                errors.append(f"교무실 {n}에 활성 교사가 있어 비활성화할 수 없습니다. 교사를 먼저 옮기세요")
    if errors:
        raise ImportError_(errors)
    if not dry_run:
        for n in names:
            o = existing.get(n)
            if o is None:
                db.add(Office(school_id=sid, name=n, active=True))
            else:
                o.active = True
        for n, o in existing.items():
            if n not in names:
                o.active = False
    return plan


# ── 교사 ───────────────────────────────────────────
def import_teachers(db: Session, rows: list[tuple[int, dict[str, str]]], dry_run: bool, sid: int) -> Plan:
    errors: list[str] = []
    offices = {o.name: o for o in db.scalars(select(Office).where(Office.school_id == sid, Office.active.is_(True))).all()}
    seen: dict[str, int] = {}
    wanted: dict[str, Office] = {}
    for ln, r in rows:
        n, off = r["name"], r["office"]
        if not n:
            errors.append(f"{ln}행: 이름이 비었습니다")
            continue
        if n in seen:
            # PLAN 10: 동명이인은 가져오기를 중단하고 알린다.
            errors.append(f"{ln}행: 동명이인 또는 중복 '{n}' ({seen[n]}행). 구분할 방법을 정한 뒤 다시 가져오세요")
            continue
        seen[n] = ln
        if off not in offices:
            errors.append(f"{ln}행: 교무실 '{off}'이(가) 없습니다. offices를 먼저 가져오세요")
            continue
        wanted[n] = offices[off]
    existing_all = db.scalars(select(Teacher).where(Teacher.school_id == sid)).all()
    dup_db = {t.name for t in existing_all if sum(1 for x in existing_all if x.name == t.name) > 1}
    if dup_db:
        errors.append(f"DB에 같은 이름의 교사가 여러 명 있습니다: {', '.join(sorted(dup_db))}")
    if errors:
        raise ImportError_(errors)
    existing = {t.name: t for t in existing_all}
    office_name = {o.id: o.name for o in db.scalars(select(Office).where(Office.school_id == sid)).all()}
    plan = Plan()
    for n, off in wanted.items():
        t = existing.get(n)
        if t is None:
            plan.added.append(f"교사 {n} ({off.name})")
        else:
            diffs = []
            if t.office_id != off.id:
                diffs.append(f"교무실 {office_name.get(t.office_id)} → {off.name}")
            if not t.active:
                diffs.append("다시 활성화")
            if diffs:
                plan.changed.append(f"교사 {n}: {', '.join(diffs)}")
    for n, t in existing.items():
        if n not in wanted and t.active:
            plan.removed.append(f"교사 {n} (비활성화)")
    if not dry_run:
        for n, off in wanted.items():
            t = existing.get(n)
            if t is None:
                db.add(Teacher(school_id=sid, name=n, office_id=off.id, active=True, auto_approve=False,
                               unresponsive=False, missed_streak=0))
            else:
                t.office_id = off.id
                t.active = True
        for n, t in existing.items():
            if n not in wanted:
                t.active = False
    return plan


# ── 교시 ───────────────────────────────────────────
def import_periods(db: Session, rows: list[tuple[int, dict[str, str]]], dry_run: bool, sid: int) -> Plan:
    errors: list[str] = []
    wanted: dict[tuple[int, int], dict] = {}
    for ln, r in rows:
        wd = _int(r["weekday"], 1, 7)
        no = _int(r["period"], 1, 99)
        st, en = _time(r["start"]), _time(r["end"])
        kind = r["kind"]
        if wd is None:
            errors.append(f"{ln}행: weekday는 1~7이어야 합니다")
        if no is None:
            errors.append(f"{ln}행: period는 1 이상의 정수여야 합니다")
        if kind not in PERIOD_KINDS:
            errors.append(f"{ln}행: kind는 {', '.join(PERIOD_KINDS)} 중 하나여야 합니다")
        if st is None or en is None:
            errors.append(f"{ln}행: 시각은 HH:MM 형식이어야 합니다")
        elif st >= en:
            errors.append(f"{ln}행: 시작이 끝보다 빨라야 합니다")
        if not r["label"]:
            errors.append(f"{ln}행: label이 비었습니다")
        if wd is None or no is None or st is None or en is None or kind not in PERIOD_KINDS:
            continue
        if (wd, no) in wanted:
            errors.append(f"{ln}행: 요일 {wd}의 순번 {no}이(가) 중복입니다")
            continue
        wanted[(wd, no)] = {"kind": kind, "label": r["label"], "start_time": st, "end_time": en, "ln": ln}
    # 같은 요일 안에서 시간이 겹치면 안 된다.
    by_day: dict[int, list[tuple[time, time, int]]] = {}
    for (wd, _no), v in wanted.items():
        by_day.setdefault(wd, []).append((v["start_time"], v["end_time"], v["ln"]))
    for wd, spans in by_day.items():
        spans.sort()
        for (s1, e1, l1), (s2, _e2, l2) in zip(spans, spans[1:], strict=False):
            if s2 < e1:
                errors.append(f"{day_name(wd)}요일: {l1}행과 {l2}행의 시간이 겹칩니다")
    if errors:
        raise ImportError_(errors)

    existing = {(p.weekday, p.period_no): p for p in db.scalars(select(Period).where(Period.school_id == sid)).all()}
    school_teachers = select(Teacher.id).where(Teacher.school_id == sid)
    rules_by_period: dict[int, int] = {}
    for pid, in db.execute(select(CallRule.period_id).where(CallRule.teacher_id.in_(school_teachers))).all():
        rules_by_period[pid] = rules_by_period.get(pid, 0) + 1
    plan = Plan()
    affected_rules = 0
    for key, v in sorted(wanted.items()):
        p = existing.get(key)
        desc = f"{day_name(key[0])} {v['label']} {v['start_time']:%H:%M}~{v['end_time']:%H:%M}"
        if p is None:
            plan.added.append(desc)
        elif (p.kind, p.label, p.start_time, p.end_time) != (v["kind"], v["label"], v["start_time"], v["end_time"]):
            plan.changed.append(f"{desc} (이전: {p.label} {p.start_time:%H:%M}~{p.end_time:%H:%M})")
            affected_rules += rules_by_period.get(p.id, 0)
    removed_ids = []
    for key, p in sorted(existing.items()):
        if key not in wanted:
            plan.removed.append(f"{day_name(key[0])} {p.label} {p.start_time:%H:%M}~{p.end_time:%H:%M}")
            removed_ids.append(p.id)
            affected_rules += rules_by_period.get(p.id, 0)
    if affected_rules:
        plan.notes.append(
            f"교사 호출 설정(call_rules) {affected_rules}건이 바뀌거나 삭제되는 칸에 걸려 있습니다. "
            "삭제되는 칸의 설정은 함께 지워집니다"
        )
    # 시간표는 "N교시"를 가리킨다. 교시표가 바뀌어 칸 순번이 달라져도 같은 교시로 옮기고,
    # 그 교시가 없어지면 중단한다.
    new_class = {(wd, csvforms.class_number(v["label"])): no for (wd, no), v in wanted.items()
                 if v["kind"] == "class" and csvforms.class_number(v["label"]) is not None}
    remap: dict[int, int] = {}
    for te in db.scalars(select(TimetableEntry).where(TimetableEntry.teacher_id.in_(school_teachers))).all():
        old = existing.get((te.weekday, te.period_no))
        n = csvforms.class_number(old.label) if old is not None and old.kind == "class" else None
        target = new_class.get((te.weekday, n)) if n is not None else None
        if target is None:
            v = wanted.get((te.weekday, te.period_no))
            if v is not None and v["kind"] == "class":
                continue
            what = old.label if old is not None else f"순번 {te.period_no}"
            errors.append(f"시간표에 {day_name(te.weekday)} {what} 수업이 남아 있는데 새 교시표에 그 교시가 없습니다. 시간표를 먼저 고치세요")
        elif target != te.period_no:
            remap[te.id] = target
    if errors:
        raise ImportError_(errors)
    if not dry_run:
        for te in db.scalars(select(TimetableEntry).where(TimetableEntry.id.in_(list(remap)))).all():
            te.period_no = remap[te.id]
        if removed_ids:
            db.execute(delete(CallRule).where(CallRule.period_id.in_(removed_ids)))
            db.execute(delete(Period).where(Period.id.in_(removed_ids)))
        for key, v in wanted.items():
            p = existing.get(key)
            fields = {k: v[k] for k in ("kind", "label", "start_time", "end_time")}
            if p is None:
                db.add(Period(school_id=sid, weekday=key[0], period_no=key[1], **fields))
            else:
                for k, val in fields.items():
                    setattr(p, k, val)
    return plan


# ── 시간표 ─────────────────────────────────────────
def import_timetable(db: Session, rows: list[tuple[int, dict[str, str]]], dry_run: bool, sid: int) -> Plan:
    errors: list[str] = []
    active = db.scalars(select(Teacher).where(Teacher.school_id == sid, Teacher.active.is_(True))).all()
    # 시간표 파일의 이름: 명단 이름, 또는 '시간표 이름'(파일에 짧게 적힌 이름)으로 찾는다
    teachers = {t.timetable_name: t for t in active if t.timetable_name}
    teachers.update({t.name: t for t in active})
    periods = {(p.weekday, p.period_no): p for p in db.scalars(select(Period).where(Period.school_id == sid)).all()}
    by_class = {(p.weekday, csvforms.class_number(p.label)): p for p in periods.values()
                if p.kind == "class" and csvforms.class_number(p.label) is not None}
    wanted: dict[tuple[int, int, int], tuple[str, str | None]] = {}
    unknown: set[str] = set()
    for ln, r in rows:
        t = teachers.get(r["teacher"])
        if t is None:
            if r["teacher"] not in unknown:
                errors.append(f"{ln}행: '{r['teacher']}' 선생님이 명단에 없습니다")
            unknown.add(r["teacher"])
            continue
        if "class_no" in r:  # 새 양식: 선생님 × 요일 표
            if not r["class_no"]:
                continue  # 수업이 없는 선생님
            wd, n = int(r["weekday"]), int(r["class_no"])
            p = by_class.get((wd, n))
            if p is None:
                errors.append(f"{ln}행: {day_name(wd)}요일에 {n}교시가 교시표에 없습니다")
                continue
            no = p.period_no
        else:  # 예전 양식: weekday, period(순번)
            wd = _int(r["weekday"], 1, 7)
            no = _int(r["period"], 1, 99)
            if wd is None or no is None:
                errors.append(f"{ln}행: weekday(1~7)와 period(순번)를 확인하세요")
                continue
            p = periods.get((wd, no))
            if p is None:
                errors.append(f"{ln}행: {day_name(wd)}요일 순번 {no} 칸이 교시표에 없습니다")
                continue
            if p.kind != "class":
                errors.append(f"{ln}행: {day_name(wd)}요일 순번 {no}은(는) 수업 칸이 아닙니다({p.label})")
                continue
        key = (t.id, wd, no)
        if key in wanted:
            errors.append(f"{ln}행: {t.name} {day_name(wd)} {p.label}이(가) 두 번 있습니다")
            continue
        place = r.get("place") or None
        subject = r.get("subject") or None
        wanted[key] = (f"{t.name} {day_name(wd)} {p.label}", place, subject)
    if errors:
        raise ImportError_(errors)
    school_teachers = select(Teacher.id).where(Teacher.school_id == sid)
    existing = {(e.teacher_id, e.weekday, e.period_no): e
                for e in db.scalars(select(TimetableEntry).where(TimetableEntry.teacher_id.in_(school_teachers))).all()}
    names = {t.id: t.name for t in db.scalars(select(Teacher).where(Teacher.school_id == sid)).all()}
    plan = Plan()
    def at(pl: str | None, sj: str | None = None) -> str:
        inner = " ".join(x for x in (pl, sj) if x)
        return f" ({inner})" if inner else ""
    for key, (desc, place, subject) in sorted(wanted.items(), key=lambda kv: kv[1][0]):
        e = existing.get(key)
        if e is None:
            plan.added.append(desc + at(place, subject))
            continue
        if e.place != place:
            plan.changed.append(f"{desc}: 장소 {e.place or '없음'} → {place or '없음'}")
        if e.subject != subject:
            plan.changed.append(f"{desc}: 과목 {e.subject or '없음'} → {subject or '없음'}")
    for key in sorted(existing):
        if key not in wanted:
            p = periods.get((key[1], key[2]))
            plan.removed.append(f"{names.get(key[0], key[0])} {day_name(key[1])} {p.label if p else f'순번 {key[2]}'}"
                                + at(existing[key].place, existing[key].subject))
    if not dry_run:
        for key, e in existing.items():
            if key not in wanted:
                db.delete(e)
            else:
                e.place, e.subject = wanted[key][1], wanted[key][2]
        for key, (_desc, place, subject) in wanted.items():
            if key not in existing:
                db.add(TimetableEntry(teacher_id=key[0], weekday=key[1], period_no=key[2], place=place,
                                      subject=subject))
    return plan


# ── 달력 ───────────────────────────────────────────
def import_calendar(db: Session, rows: list[tuple[int, dict[str, str]]], dry_run: bool, sid: int) -> Plan:
    errors: list[str] = []
    wanted: dict[date, tuple[str, int | None]] = {}
    for ln, r in rows:
        try:
            d = date.fromisoformat(r["date"])
        except ValueError:
            errors.append(f"{ln}행: 날짜는 YYYY-MM-DD 형식이어야 합니다")
            continue
        typ = r["type"]
        uw: int | None = None
        if typ == "holiday":
            if r["use_weekday"]:
                errors.append(f"{ln}행: holiday에는 use_weekday를 적지 않습니다")
        elif typ == "use_weekday":
            uw = _int(r["use_weekday"], 1, 7)
            if uw is None:
                errors.append(f"{ln}행: use_weekday는 1~7이어야 합니다")
        else:
            errors.append(f"{ln}행: type은 holiday 또는 use_weekday여야 합니다")
        if d in wanted:
            errors.append(f"{ln}행: 날짜 {d}가 중복입니다")
        wanted[d] = (typ, uw)
    if errors:
        raise ImportError_(errors)
    existing = {c.date: c for c in db.scalars(select(CalendarDay).where(CalendarDay.school_id == sid)).all()}
    plan = Plan()
    for d, (typ, uw) in sorted(wanted.items()):
        c = existing.get(d)
        desc = f"{d} {typ}" + (f" (요일 {uw})" if uw else "")
        if c is None:
            plan.added.append(desc)
        elif (c.type, c.use_weekday) != (typ, uw):
            plan.changed.append(f"{desc} (이전: {c.type}{f' 요일 {c.use_weekday}' if c.use_weekday else ''})")
    for d in sorted(existing):
        if d not in wanted:
            plan.removed.append(f"{d} {existing[d].type}")
    if not dry_run:
        for d, c in existing.items():
            if d not in wanted:
                db.delete(c)
        for d, (typ, uw) in wanted.items():
            c = existing.get(d)
            if c is None:
                db.add(CalendarDay(school_id=sid, date=d, type=typ, use_weekday=uw))
            else:
                c.type, c.use_weekday = typ, uw
    return plan


IMPORTERS = {
    "offices": import_offices,
    "teachers": import_teachers,
    "periods": import_periods,
    "timetable": import_timetable,
    "calendar": import_calendar,
}


def run_import(db: Session, kind: str, path: Path | str, dry_run: bool, sid: int) -> Plan:
    """오류가 있으면 ImportError_. dry_run이 아니면 호출자가 커밋한다. sid: 가져올 학교(T1)."""
    return run_import_text(db, kind, read_csv(path, kind), dry_run, sid)


def run_import_text(db: Session, kind: str, rows: list[tuple[int, dict[str, str]]], dry_run: bool, sid: int) -> Plan:
    plan = IMPORTERS[kind](db, rows, dry_run, sid)
    db.flush()
    return plan


# ── 내보내기(관리자 웹 내려받기). 가져오기와 같은 머리글이라 고쳐서 다시 올릴 수 있다. ──
def export_csv(db: Session, kind: str, sid: int) -> str:
    """알아보기 쉬운 새 양식(app/csvforms.py)으로 내보낸다. 그대로 고쳐서 다시 올릴 수 있다."""
    rows: list[list[object]] = []
    if kind == "offices":
        rows.append(csvforms.NEW_HEADERS["offices"])
        rows += [[o.name] for o in db.scalars(select(Office).where(Office.school_id == sid, Office.active.is_(True))
                                                  .order_by(Office.name))]
    elif kind == "teachers":
        offices = {o.id: o.name for o in db.scalars(select(Office).where(Office.school_id == sid))}
        rows.append(csvforms.NEW_HEADERS["teachers"])
        rows += [[t.name, offices.get(t.office_id, "")]
                 for t in db.scalars(select(Teacher).where(Teacher.school_id == sid, Teacher.active.is_(True))
                                     .order_by(Teacher.name))]
    elif kind == "periods":
        rows.append(csvforms.NEW_HEADERS["periods"])
        rows += _export_periods(db, sid)
    elif kind == "timetable":
        rows += _export_timetable(db, sid)
    elif kind == "calendar":
        rows.append(csvforms.NEW_HEADERS["calendar"])
        for c in db.scalars(select(CalendarDay).where(CalendarDay.school_id == sid).order_by(CalendarDay.date)):
            op = "휴일" if c.type == "holiday" else f"{day_name(c.use_weekday or 1)}요일 시간표"
            rows.append([c.date.isoformat(), op])
    else:
        raise KeyError(kind)
    return csvforms.write(rows)


def _period_cells(db: Session, sid: int) -> dict[int, list[tuple[str, str, str]]]:
    """요일별 (교시 칸, 시작, 끝). 수업은 교시 번호, 나머지는 이름."""
    out: dict[int, list[tuple[str, str, str]]] = {}
    for wd in range(1, 8):
        ps = db.scalars(select(Period).where(Period.school_id == sid, Period.weekday == wd).order_by(Period.start_time)).all()
        n = 0
        cells = []
        for p in ps:
            if p.kind == "class":
                n += 1
                cell = str(csvforms.class_number(p.label) or n)
            else:
                cell = p.label
            cells.append((cell, p.start_time.strftime("%H:%M"), p.end_time.strftime("%H:%M")))
        if cells:
            out[wd] = cells
    return out


def _export_periods(db: Session, sid: int) -> list[list[object]]:
    """같은 시간표를 쓰는 요일은 묶는다(예: 월~금)."""
    groups: dict[tuple, list[int]] = {}
    cells = _period_cells(db, sid)
    for wd, c in cells.items():
        groups.setdefault(tuple(c), []).append(wd)
    rows: list[list[object]] = []
    for c, days in sorted(groups.items(), key=lambda kv: kv[1][0]):
        spec = csvforms.days_spec(days)
        rows += [[spec, cell, st, en] for cell, st, en in c]
    return rows


def _export_timetable(db: Session, sid: int) -> list[list[object]]:
    """선생님 한 줄, 요일 칸에 수업 교시 번호. 수업이 없는 선생님도 넣어 양식으로 쓸 수 있게 한다."""
    periods = {(p.weekday, p.period_no): p for p in db.scalars(select(Period).where(Period.school_id == sid))}
    days = sorted({wd for wd, _ in periods} | {1, 2, 3, 4, 5})
    ordinal: dict[tuple[int, int], int] = {}
    for wd in days:
        n = 0
        for p in sorted((p for (w, _), p in periods.items() if w == wd), key=lambda p: p.start_time):
            if p.kind == "class":
                n += 1
                ordinal[(wd, p.period_no)] = csvforms.class_number(p.label) or n
    teachers = db.scalars(select(Teacher).where(Teacher.school_id == sid, Teacher.active.is_(True))
                          .order_by(Teacher.name)).all()
    grid: dict[int, dict[int, list[tuple[int, str | None, str | None]]]] = {t.id: {} for t in teachers}
    for e in db.scalars(select(TimetableEntry).where(TimetableEntry.teacher_id.in_([t.id for t in teachers]))):
        if e.teacher_id in grid and (e.weekday, e.period_no) in ordinal:
            grid[e.teacher_id].setdefault(e.weekday, []).append((ordinal[(e.weekday, e.period_no)], e.place, e.subject))
    rows: list[list[object]] = [["선생님", *(day_name(d) for d in days)]]
    for t in teachers:
        rows.append([t.name, *(" ".join(csvforms.slot_text(n, pl, sj) for n, pl, sj in sorted(grid[t.id].get(d, []),
                                                                                       key=lambda x: x[0]))
                               for d in days)])
    return rows
