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

from app.models import PERIOD_KINDS, CalendarDay, CallRule, Office, Period, Teacher, TimetableEntry

HEADERS = {
    "offices": ["name"],
    "teachers": ["name", "office"],
    "periods": ["weekday", "period", "kind", "label", "start", "end"],
    "timetable": ["teacher", "weekday", "period"],
    "calendar": ["date", "type", "use_weekday"],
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
    reader = csv.reader(io.StringIO(text))
    try:
        header = [h.strip() for h in next(reader)]
    except StopIteration as e:
        raise ImportError_(["빈 파일입니다"]) from e
    if header != HEADERS[kind]:
        raise ImportError_([f"머리글이 다릅니다. 기대: {','.join(HEADERS[kind])} / 실제: {','.join(header)}"])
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
def import_offices(db: Session, rows: list[tuple[int, dict[str, str]]], dry_run: bool) -> Plan:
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
    existing = {o.name: o for o in db.scalars(select(Office)).all()}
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
                db.add(Office(name=n, active=True))
            else:
                o.active = True
        for n, o in existing.items():
            if n not in names:
                o.active = False
    return plan


# ── 교사 ───────────────────────────────────────────
def import_teachers(db: Session, rows: list[tuple[int, dict[str, str]]], dry_run: bool) -> Plan:
    errors: list[str] = []
    offices = {o.name: o for o in db.scalars(select(Office).where(Office.active.is_(True))).all()}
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
    existing_all = db.scalars(select(Teacher)).all()
    dup_db = {t.name for t in existing_all if sum(1 for x in existing_all if x.name == t.name) > 1}
    if dup_db:
        errors.append(f"DB에 같은 이름의 교사가 여러 명 있습니다: {', '.join(sorted(dup_db))}")
    if errors:
        raise ImportError_(errors)
    existing = {t.name: t for t in existing_all}
    office_name = {o.id: o.name for o in db.scalars(select(Office)).all()}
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
                db.add(Teacher(name=n, office_id=off.id, active=True, auto_approve=False,
                               unresponsive=False, missed_streak=0))
            else:
                t.office_id = off.id
                t.active = True
        for n, t in existing.items():
            if n not in wanted:
                t.active = False
    return plan


# ── 교시 ───────────────────────────────────────────
def import_periods(db: Session, rows: list[tuple[int, dict[str, str]]], dry_run: bool) -> Plan:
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
                errors.append(f"요일 {wd}: {l1}행과 {l2}행의 시간이 겹칩니다")
    if errors:
        raise ImportError_(errors)

    existing = {(p.weekday, p.period_no): p for p in db.scalars(select(Period)).all()}
    rules_by_period: dict[int, int] = {}
    for pid, in db.execute(select(CallRule.period_id)).all():
        rules_by_period[pid] = rules_by_period.get(pid, 0) + 1
    plan = Plan()
    affected_rules = 0
    for key, v in sorted(wanted.items()):
        p = existing.get(key)
        desc = f"요일 {key[0]} 순번 {key[1]} {v['label']}({v['kind']}) {v['start_time']:%H:%M}-{v['end_time']:%H:%M}"
        if p is None:
            plan.added.append(desc)
        elif (p.kind, p.label, p.start_time, p.end_time) != (v["kind"], v["label"], v["start_time"], v["end_time"]):
            plan.changed.append(f"{desc} (이전: {p.label}({p.kind}) {p.start_time:%H:%M}-{p.end_time:%H:%M})")
            affected_rules += rules_by_period.get(p.id, 0)
    removed_ids = []
    for key, p in sorted(existing.items()):
        if key not in wanted:
            plan.removed.append(f"요일 {key[0]} 순번 {key[1]} {p.label}")
            removed_ids.append(p.id)
            affected_rules += rules_by_period.get(p.id, 0)
    if affected_rules:
        plan.notes.append(
            f"교사 호출 설정(call_rules) {affected_rules}건이 바뀌거나 삭제되는 칸에 걸려 있습니다. "
            "삭제되는 칸의 설정은 함께 지워집니다"
        )
    # 시간표가 class가 아닌 칸이나 사라지는 칸을 가리키게 되면 중단한다.
    for te in db.scalars(select(TimetableEntry)).all():
        v = wanted.get((te.weekday, te.period_no))
        if v is None or v["kind"] != "class":
            errors.append(
                f"시간표에 요일 {te.weekday} 순번 {te.period_no}이(가) 수업 칸으로 남아 있습니다. 시간표를 먼저 고치세요"
            )
    if errors:
        raise ImportError_(errors)
    if not dry_run:
        if removed_ids:
            db.execute(delete(CallRule).where(CallRule.period_id.in_(removed_ids)))
            db.execute(delete(Period).where(Period.id.in_(removed_ids)))
        for key, v in wanted.items():
            p = existing.get(key)
            fields = {k: v[k] for k in ("kind", "label", "start_time", "end_time")}
            if p is None:
                db.add(Period(weekday=key[0], period_no=key[1], **fields))
            else:
                for k, val in fields.items():
                    setattr(p, k, val)
    return plan


# ── 시간표 ─────────────────────────────────────────
def import_timetable(db: Session, rows: list[tuple[int, dict[str, str]]], dry_run: bool) -> Plan:
    errors: list[str] = []
    teachers = {t.name: t for t in db.scalars(select(Teacher).where(Teacher.active.is_(True))).all()}
    periods = {(p.weekday, p.period_no): p for p in db.scalars(select(Period)).all()}
    wanted: dict[tuple[int, int, int], str] = {}
    for ln, r in rows:
        t = teachers.get(r["teacher"])
        wd = _int(r["weekday"], 1, 7)
        no = _int(r["period"], 1, 99)
        if t is None:
            errors.append(f"{ln}행: 교사 '{r['teacher']}'이(가) 없습니다")
        if wd is None or no is None:
            errors.append(f"{ln}행: weekday(1~7)와 period(순번)를 확인하세요")
        if t is None or wd is None or no is None:
            continue
        p = periods.get((wd, no))
        if p is None:
            errors.append(f"{ln}행: 요일 {wd} 순번 {no} 칸이 periods에 없습니다")
            continue
        if p.kind != "class":
            errors.append(f"{ln}행: 요일 {wd} 순번 {no}은(는) 수업 칸이 아닙니다({p.label})")
            continue
        key = (t.id, wd, no)
        if key in wanted:
            errors.append(f"{ln}행: 중복입니다")
            continue
        wanted[key] = f"{t.name} 요일 {wd} {p.label}"
    if errors:
        raise ImportError_(errors)
    existing = {(e.teacher_id, e.weekday, e.period_no): e for e in db.scalars(select(TimetableEntry)).all()}
    names = {t.id: t.name for t in db.scalars(select(Teacher)).all()}
    plan = Plan()
    for key, desc in sorted(wanted.items(), key=lambda kv: kv[1]):
        if key not in existing:
            plan.added.append(desc)
    for key in sorted(existing):
        if key not in wanted:
            plan.removed.append(f"{names.get(key[0], key[0])} 요일 {key[1]} 순번 {key[2]}")
    if not dry_run:
        for key, e in existing.items():
            if key not in wanted:
                db.delete(e)
        for key in wanted:
            if key not in existing:
                db.add(TimetableEntry(teacher_id=key[0], weekday=key[1], period_no=key[2]))
    return plan


# ── 달력 ───────────────────────────────────────────
def import_calendar(db: Session, rows: list[tuple[int, dict[str, str]]], dry_run: bool) -> Plan:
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
    existing = {c.date: c for c in db.scalars(select(CalendarDay)).all()}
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
                db.add(CalendarDay(date=d, type=typ, use_weekday=uw))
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


def run_import(db: Session, kind: str, path: Path | str, dry_run: bool) -> Plan:
    """오류가 있으면 ImportError_. dry_run이 아니면 호출자가 커밋한다."""
    return run_import_text(db, kind, read_csv(path, kind), dry_run)


def run_import_text(db: Session, kind: str, rows: list[tuple[int, dict[str, str]]], dry_run: bool) -> Plan:
    plan = IMPORTERS[kind](db, rows, dry_run)
    db.flush()
    return plan


# ── 내보내기(관리자 웹 내려받기). 가져오기와 같은 머리글이라 고쳐서 다시 올릴 수 있다. ──
def export_csv(db: Session, kind: str) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(HEADERS[kind])
    if kind == "offices":
        for o in db.scalars(select(Office).where(Office.active.is_(True)).order_by(Office.name)):
            w.writerow([o.name])
    elif kind == "teachers":
        offices = {o.id: o.name for o in db.scalars(select(Office))}
        for t in db.scalars(select(Teacher).where(Teacher.active.is_(True)).order_by(Teacher.name)):
            w.writerow([t.name, offices.get(t.office_id, "")])
    elif kind == "periods":
        for p in db.scalars(select(Period).order_by(Period.weekday, Period.period_no)):
            w.writerow([p.weekday, p.period_no, p.kind, p.label, p.start_time.strftime("%H:%M"),
                        p.end_time.strftime("%H:%M")])
    elif kind == "timetable":
        names = {t.id: t.name for t in db.scalars(select(Teacher).where(Teacher.active.is_(True)))}
        rows = [(names[e.teacher_id], e.weekday, e.period_no)
                for e in db.scalars(select(TimetableEntry)) if e.teacher_id in names]
        for r in sorted(rows):
            w.writerow(r)
    elif kind == "calendar":
        for c in db.scalars(select(CalendarDay).order_by(CalendarDay.date)):
            w.writerow([c.date.isoformat(), c.type, c.use_weekday or ""])
    else:
        raise KeyError(kind)
    return out.getvalue()
