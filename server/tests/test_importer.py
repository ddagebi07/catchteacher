import pytest
from sqlalchemy import func, select

from app.importer import ImportError_, run_import
from app.models import CalendarDay, CallRule, Office, Period, Teacher, TimetableEntry

from .conftest import TEMPLATES


def write(tmp_path, name, text, bom=False):
    p = tmp_path / name
    p.write_bytes(("﻿" if bom else "").encode() + text.encode())
    return p


def test_example_csvs_import(seeded):
    db = seeded
    assert db.scalar(select(func.count()).select_from(Office)) == 4
    assert db.scalar(select(func.count()).select_from(Teacher)) == 5
    assert db.scalar(select(func.count()).select_from(Period)) == 75
    assert db.scalar(select(func.count()).select_from(TimetableEntry)) == 6
    assert db.scalar(select(func.count()).select_from(CalendarDay)) == 3


def test_reimport_is_noop(seeded):
    for kind in ("offices", "teachers", "periods", "timetable", "calendar"):
        plan = run_import(seeded, kind, TEMPLATES / f"{kind}.csv", dry_run=True)
        assert not (plan.added or plan.changed or plan.removed), kind


def test_dry_run_changes_nothing(db):
    plan = run_import(db, "offices", TEMPLATES / "offices.csv", dry_run=True)
    assert len(plan.added) == 4
    assert db.scalar(select(func.count()).select_from(Office)) == 0


def test_bom_accepted(db, tmp_path):
    run_import(db, "offices", write(tmp_path, "o.csv", "name\n교무실A\n", bom=True), dry_run=False)
    assert db.scalar(select(Office.name)) == "교무실A"


def test_wrong_header_rejected(db, tmp_path):
    with pytest.raises(ImportError_):
        run_import(db, "offices", write(tmp_path, "o.csv", "이름\n교무실A\n"), dry_run=False)


def test_homonym_teachers_abort(db, tmp_path):
    run_import(db, "offices", write(tmp_path, "o.csv", "name\nA\nB\n"), dry_run=False)
    with pytest.raises(ImportError_) as e:
        run_import(db, "teachers", write(tmp_path, "t.csv", "name,office\n김교사,A\n김교사,B\n"), dry_run=False)
    assert "동명이인" in str(e.value)
    assert db.scalar(select(func.count()).select_from(Teacher)) == 0


def test_unknown_office_aborts_whole_file(db, tmp_path):
    run_import(db, "offices", write(tmp_path, "o.csv", "name\nA\n"), dry_run=False)
    with pytest.raises(ImportError_):
        run_import(db, "teachers", write(tmp_path, "t.csv", "name,office\n가,A\n나,없는곳\n"), dry_run=False)
    assert db.scalar(select(func.count()).select_from(Teacher)) == 0


def test_timetable_must_point_to_class_slot(seeded, tmp_path):
    # 요일 1 순번 3은 쉬는 시간
    with pytest.raises(ImportError_) as e:
        run_import(seeded, "timetable", write(tmp_path, "tt.csv", "teacher,weekday,period\n예시교사1,1,3\n"), dry_run=True)
    assert "수업 칸이 아닙니다" in str(e.value)


def test_overlapping_periods_rejected(db, tmp_path):
    csv = "weekday,period,kind,label,start,end\n1,1,class,1교시,09:00,09:50\n1,2,break,쉬는 시간,09:40,10:00\n"
    with pytest.raises(ImportError_) as e:
        run_import(db, "periods", write(tmp_path, "p.csv", csv), dry_run=True)
    assert "겹칩니다" in str(e.value)


def test_period_reimport_reports_affected_call_rules(seeded, tmp_path):
    t = seeded.scalar(select(Teacher).where(Teacher.name == "예시교사3"))
    p = seeded.scalar(select(Period).where(Period.weekday == 5, Period.period_no == 15))
    seeded.add(CallRule(teacher_id=t.id, period_id=p.id, mode="DND"))
    seeded.commit()
    lines = (TEMPLATES / "periods.csv").read_text(encoding="utf-8").splitlines()
    kept = [ln for ln in lines if not ln.startswith("5,15,")]
    plan = run_import(seeded, "periods", write(tmp_path, "p.csv", "\n".join(kept) + "\n"), dry_run=True)
    assert any("요일 5 순번 15" in r for r in plan.removed)
    assert any("call_rules" in n for n in plan.notes)
    run_import(seeded, "periods", write(tmp_path, "p.csv", "\n".join(kept) + "\n"), dry_run=False)
    assert seeded.scalar(select(func.count()).select_from(CallRule)) == 0


def test_period_removal_blocked_while_timetable_uses_it(seeded, tmp_path):
    lines = (TEMPLATES / "periods.csv").read_text(encoding="utf-8").splitlines()
    kept = [ln for ln in lines if not ln.startswith("1,2,")]  # 예시교사1의 월 1교시
    with pytest.raises(ImportError_):
        run_import(seeded, "periods", write(tmp_path, "p.csv", "\n".join(kept) + "\n"), dry_run=True)


def test_teacher_removed_is_deactivated(seeded, tmp_path):
    run_import(seeded, "teachers", write(tmp_path, "t.csv", "name,office\n예시교사1,교무실A\n"), dry_run=False)
    active = seeded.scalars(select(Teacher.name).where(Teacher.active.is_(True))).all()
    assert active == ["예시교사1"]


def test_calendar_validation(db, tmp_path):
    bad = "date,type,use_weekday\n2027-03-01,holiday,1\n2027-03-02,use_weekday,\n2027-13-01,holiday,\n"
    with pytest.raises(ImportError_) as e:
        run_import(db, "calendar", write(tmp_path, "c.csv", bad), dry_run=True)
    assert len(e.value.errors) == 3
