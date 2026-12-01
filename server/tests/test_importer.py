from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.services.tenancy import first_school_id
from app.importer import ImportError_, run_import
from app.models import CalendarDay, CallRule, Office, Period, Teacher, TimetableEntry

from .conftest import TEMPLATES

LEGACY = Path(__file__).parent / "legacy_csv"  # 예전 영어 머리글 양식(PLAN 10)도 계속 받는다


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
        plan = run_import(seeded, kind, TEMPLATES / f"{kind}.csv", dry_run=True, sid=first_school_id(seeded))
        assert not (plan.added or plan.changed or plan.removed), kind


def test_dry_run_changes_nothing(db):
    plan = run_import(db, "offices", TEMPLATES / "offices.csv", dry_run=True, sid=first_school_id(db))
    assert len(plan.added) == 4
    assert db.scalar(select(func.count()).select_from(Office)) == 0


def test_bom_accepted(db, tmp_path):
    run_import(db, "offices", write(tmp_path, "o.csv", "name\n교무실A\n", bom=True), dry_run=False, sid=first_school_id(db))
    assert db.scalar(select(Office.name)) == "교무실A"


def test_wrong_header_rejected(db, tmp_path):
    with pytest.raises(ImportError_) as e:
        run_import(db, "offices", write(tmp_path, "o.csv", "이름\n교무실A\n"), dry_run=False, sid=first_school_id(db))
    assert "교무실" in str(e.value)  # 어떤 머리글이어야 하는지 알려 준다


def test_homonym_teachers_abort(db, tmp_path):
    run_import(db, "offices", write(tmp_path, "o.csv", "name\nA\nB\n"), dry_run=False, sid=first_school_id(db))
    with pytest.raises(ImportError_) as e:
        run_import(db, "teachers", write(tmp_path, "t.csv", "name,office\n김교사,A\n김교사,B\n"), dry_run=False, sid=first_school_id(db))
    assert "동명이인" in str(e.value)
    assert db.scalar(select(func.count()).select_from(Teacher)) == 0


def test_unknown_office_aborts_whole_file(db, tmp_path):
    run_import(db, "offices", write(tmp_path, "o.csv", "name\nA\n"), dry_run=False, sid=first_school_id(db))
    with pytest.raises(ImportError_):
        run_import(db, "teachers", write(tmp_path, "t.csv", "name,office\n가,A\n나,없는곳\n"), dry_run=False, sid=first_school_id(db))
    assert db.scalar(select(func.count()).select_from(Teacher)) == 0


def test_timetable_must_point_to_class_slot(seeded, tmp_path):
    # 요일 1 순번 3은 쉬는 시간
    with pytest.raises(ImportError_) as e:
        run_import(seeded, "timetable", write(tmp_path, "tt.csv", "teacher,weekday,period\n예시교사1,1,3\n"), dry_run=True, sid=first_school_id(seeded))
    assert "수업 칸이 아닙니다" in str(e.value)


def test_overlapping_periods_rejected(db, tmp_path):
    csv = "weekday,period,kind,label,start,end\n1,1,class,1교시,09:00,09:50\n1,2,break,쉬는 시간,09:40,10:00\n"
    with pytest.raises(ImportError_) as e:
        run_import(db, "periods", write(tmp_path, "p.csv", csv), dry_run=True, sid=first_school_id(db))
    assert "겹칩니다" in str(e.value)


def test_period_reimport_reports_affected_call_rules(seeded, tmp_path):
    t = seeded.scalar(select(Teacher).where(Teacher.name == "예시교사3"))
    p = seeded.scalar(select(Period).where(Period.weekday == 5, Period.period_no == 15))
    seeded.add(CallRule(teacher_id=t.id, period_id=p.id, mode="DND"))
    seeded.commit()
    lines = (LEGACY / "periods.csv").read_text(encoding="utf-8").splitlines()
    kept = [ln for ln in lines if not ln.startswith("5,15,")]
    plan = run_import(seeded, "periods", write(tmp_path, "p.csv", "\n".join(kept) + "\n"), dry_run=True, sid=first_school_id(seeded))
    assert any(r.startswith("금 방과 후") for r in plan.removed)
    assert any("call_rules" in n for n in plan.notes)
    run_import(seeded, "periods", write(tmp_path, "p.csv", "\n".join(kept) + "\n"), dry_run=False, sid=first_school_id(seeded))
    assert seeded.scalar(select(func.count()).select_from(CallRule)) == 0


def test_period_removal_blocked_while_timetable_uses_it(seeded, tmp_path):
    lines = (LEGACY / "periods.csv").read_text(encoding="utf-8").splitlines()
    kept = [ln for ln in lines if not ln.startswith("1,2,")]  # 예시교사1의 월 1교시
    with pytest.raises(ImportError_):
        run_import(seeded, "periods", write(tmp_path, "p.csv", "\n".join(kept) + "\n"), dry_run=True, sid=first_school_id(seeded))


def test_teacher_removed_is_deactivated(seeded, tmp_path):
    run_import(seeded, "teachers", write(tmp_path, "t.csv", "name,office\n예시교사1,교무실A\n"), dry_run=False, sid=first_school_id(seeded))
    active = seeded.scalars(select(Teacher.name).where(Teacher.active.is_(True))).all()
    assert active == ["예시교사1"]


def test_calendar_validation(db, tmp_path):
    bad = "date,type,use_weekday\n2027-03-01,holiday,1\n2027-03-02,use_weekday,\n2027-13-01,holiday,\n"
    with pytest.raises(ImportError_) as e:
        run_import(db, "calendar", write(tmp_path, "c.csv", bad), dry_run=True, sid=first_school_id(db))
    assert len(e.value.errors) == 3


def test_legacy_csvs_still_import(db):
    for kind in ("offices", "teachers", "periods", "timetable", "calendar"):
        run_import(db, kind, LEGACY / f"{kind}.csv", dry_run=False, sid=first_school_id(db))
    db.commit()
    assert db.scalar(select(func.count()).select_from(Period)) == 75
    assert db.scalar(select(func.count()).select_from(TimetableEntry)) == 6
    # 새 양식 예시와 같은 내용이다
    for kind in ("offices", "teachers", "periods", "timetable", "calendar"):
        plan = run_import(db, kind, TEMPLATES / f"{kind}.csv", dry_run=True, sid=first_school_id(db))
        assert not (plan.added or plan.changed or plan.removed), kind


# ── 새 양식(사용자 지시 2026-12-01) ──
def test_new_timetable_grid(seeded, tmp_path):
    grid = "선생님,월,화,수,목,금\n예시교사1,\"1, 2\",3교시,,,\n예시교사2,,,,,\n"
    plan = run_import(seeded, "timetable", write(tmp_path, "t.csv", grid), dry_run=False, sid=first_school_id(seeded))
    assert "예시교사1 화 3교시" in plan.added
    assert any(r.startswith("예시교사1 수 3교시") for r in plan.removed)
    rows = seeded.execute(select(TimetableEntry.weekday, TimetableEntry.period_no)).all()
    assert sorted(rows) == [(1, 2), (1, 4), (2, 6)]  # 순번: 1교시=2, 2교시=4, 3교시=6


def test_new_timetable_errors(seeded, tmp_path):
    bad = "선생님,월,화\n없는사람,1,\n예시교사1,9,\n예시교사2,점심,\n예시교사3,1 1,\n"
    with pytest.raises(ImportError_) as e:
        run_import(seeded, "timetable", write(tmp_path, "t.csv", bad), dry_run=True, sid=first_school_id(seeded))
    msg = "\n".join(e.value.errors)
    assert "교시 번호를 적습니다" in msg and "두 번" in msg
    with pytest.raises(ImportError_) as e:
        run_import(seeded, "timetable", write(tmp_path, "t.csv", "선생님,월\n없는사람,1\n예시교사1,9\n"), dry_run=True, sid=first_school_id(seeded))
    msg = "\n".join(e.value.errors)
    assert "명단에 없습니다" in msg and "9교시가 교시표에 없습니다" in msg


def test_new_periods_day_groups_and_kinds(db, tmp_path):
    csv = ("요일,교시,시작,끝\n월~금,조회,08:30,09:00\n평일,1,09:00,09:50\n월수금,점심,12:00,13:00\n"
           "토,1교시,09:00,10:00\n월~금,방과 후,16:00,17:00\n")
    run_import(db, "periods", write(tmp_path, "p.csv", csv), dry_run=False, sid=first_school_id(db))
    ps = db.execute(select(Period.weekday, Period.period_no, Period.kind, Period.label)
                    .order_by(Period.weekday, Period.period_no)).all()
    assert ps[:4] == [(1, 1, "break", "조회"), (1, 2, "class", "1교시"), (1, 3, "lunch", "점심"), (1, 4, "after", "방과 후")]
    assert [p for p in ps if p[0] == 2] == [(2, 1, "break", "조회"), (2, 2, "class", "1교시"), (2, 3, "after", "방과 후")]
    assert [p for p in ps if p[0] == 6] == [(6, 1, "class", "1교시")]
    with pytest.raises(ImportError_) as e:
        run_import(db, "periods", write(tmp_path, "p.csv", "요일,교시,시작,끝\n월~,1,9:00,09:50\n월,,25:00,10:00\n"), dry_run=True, sid=first_school_id(db))
    assert len(e.value.errors) >= 3


def test_new_periods_keep_timetable_by_class_number(seeded, tmp_path):
    """교시표에 칸을 더해 순번이 밀려도 시간표는 같은 교시를 가리킨다."""
    csv = (TEMPLATES / "periods.csv").read_text(encoding="utf-8") + "월~금,아침 자습,08:00,08:30\n"
    run_import(seeded, "periods", write(tmp_path, "p.csv", csv), dry_run=False, sid=first_school_id(seeded))
    seeded.commit()
    from app.importer import export_csv
    assert "예시교사1,1 2,,3,," in export_csv(seeded, "timetable", first_school_id(seeded))


def test_new_calendar(db, tmp_path):
    csv = "날짜,운영\n2027-05-05,휴일\n2027-05-08,월요일 시간표\n2027-05-15,수\n"
    run_import(db, "calendar", write(tmp_path, "c.csv", csv), dry_run=False, sid=first_school_id(db))
    rows = db.execute(select(CalendarDay.type, CalendarDay.use_weekday).order_by(CalendarDay.date)).all()
    assert rows == [("holiday", None), ("use_weekday", 1), ("use_weekday", 3)]
    with pytest.raises(ImportError_) as e:
        run_import(db, "calendar", write(tmp_path, "c.csv", "날짜,운영\n2027-05-05,놀아요\n"), dry_run=True, sid=first_school_id(db))
    assert "휴일" in e.value.errors[0]
