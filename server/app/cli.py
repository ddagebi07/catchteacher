"""관리 CLI. PLAN 10장. 웹 관리자 화면은 만들지 않는다.

    python -m app.cli init-db
    python -m app.cli import offices|teachers|periods|timetable|calendar FILE [--dry-run]
    python -m app.cli pair-code teacher "이름"
    python -m app.cli pair-code monitor|kiosk|board "교무실"
    python -m app.cli pair-code admin                    (자리 배치 편집용 관리자 기기)
    python -m app.cli pair-code school                   (선생님들이 이름과 함께 쓰는 학교 등록 코드)
    python -m app.cli devices list|revoke ID
    python -m app.cli student block|unblock 학번
    python -m app.cli purge --before 2027-02-28 [--dry-run]
    python -m app.cli schools list|add "학교 이름"       (한 서버에 여러 학교, T1)
    python -m app.cli operator grant|revoke 기기ID       (학교를 추가할 수 있는 관리자 기기)

학교가 둘 이상이면 import, pair-code, devices, student에 --school 학교ID를 붙인다(하나면 생략).
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import func, select

from app import clock
from app.config import get_settings
from app.db import session_scope
from app.importer import IMPORTERS, ImportError_, run_import
from app.errors import ApiError
from app.models import Device, Office, School, StudentBlock, Teacher
from app.security import format_pair_code, mask_student_id
from app.services import audit, joincode, policy, tenancy
from app.services.devices import ensure_student, issue_pair_code, revoke_device, validate_student_id

DEVICE_CODE_KINDS = {"monitor": "office_monitor", "kiosk": "kiosk", "board": "board"}


def cmd_init_db(_args: argparse.Namespace) -> int:
    from alembic import command
    from alembic.config import Config

    settings = get_settings()
    settings.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", settings.database_url)
    command.upgrade(cfg, "head")
    print(f"DB 준비 완료: {settings.DB_PATH}")
    return 0


def _school(db, args: argparse.Namespace) -> int | None:
    """--school이 없으면 운영 중인 학교가 하나일 때 그 학교."""
    try:
        return tenancy.pick_school(db, args.school)
    except ApiError:
        names = ", ".join(f"{s.id}={s.name or '(이름 없음)'}" for s in db.scalars(select(School).order_by(School.id)))
        print(f"--school 학교ID를 붙여 주세요. 학교: {names}", file=sys.stderr)
        return None


def cmd_import(args: argparse.Namespace) -> int:
    try:
        with session_scope() as db:
            sid = _school(db, args)
            if sid is None:
                return 1
            plan = run_import(db, args.kind, args.file, args.dry_run, sid)
            for line in plan.lines():
                print(line)
            if args.dry_run:
                db.rollback()
                print("(dry-run: 반영하지 않음)")
            else:
                audit.record(db, "import", args.kind, {
                    "added": len(plan.added), "changed": len(plan.changed), "removed": len(plan.removed),
                })
                print("반영 완료")
    except ImportError_ as e:
        print("가져오기 중단(아무것도 바꾸지 않음):", file=sys.stderr)
        for err in e.errors:
            print(f"  {err}", file=sys.stderr)
        return 1
    return 0


def cmd_pair_code(args: argparse.Namespace) -> int:
    settings = get_settings()
    with session_scope() as db:
        sid = _school(db, args)
        if sid is None:
            return 1
        if args.target == "school":
            code, expires_at = joincode.open_code(db, sid, settings.PAIR_CODE_TTL_H)
            audit.record(db, "join_code.opened", f"school:{sid}", {"hours": settings.PAIR_CODE_TTL_H})
            print(f"학교 등록 코드: {format_pair_code(code)}  (만료 {expires_at.astimezone(clock.TZ):%Y-%m-%d %H:%M},"
                  " 여러 선생님이 이름과 함께 사용. 이전 학교 코드는 끝남)")
            return 0
        if args.target == "admin":
            # 관리자(자리 배치 편집) 기기. 이름은 기기 이름표로만 쓴다.
            code, row = issue_pair_code(db, "admin", school_id=sid, ttl=timedelta(hours=settings.PAIR_CODE_TTL_H))
        elif args.target == "teacher":
            teachers = db.scalars(select(Teacher).where(Teacher.school_id == sid, Teacher.name == args.name,
                                                        Teacher.active.is_(True))).all()
            if len(teachers) != 1:
                print(f"활성 교사 '{args.name}'을(를) 하나로 찾지 못했습니다({len(teachers)}명).", file=sys.stderr)
                return 1
            code, row = issue_pair_code(
                db, "teacher", school_id=sid, teacher_id=teachers[0].id, ttl=timedelta(hours=settings.PAIR_CODE_TTL_H)
            )
        else:
            office = db.scalar(select(Office).where(Office.school_id == sid, Office.name == args.name,
                                                    Office.active.is_(True)))
            if office is None:
                print(f"활성 교무실 '{args.name}'이(가) 없습니다.", file=sys.stderr)
                return 1
            code, row = issue_pair_code(
                db, DEVICE_CODE_KINDS[args.target], school_id=sid, office_id=office.id,
                ttl=timedelta(hours=settings.PAIR_CODE_TTL_H),
            )
        audit.record(db, "pair_code.issued", args.target, {"kind": row.kind})
        expires = row.expires_at.astimezone(clock.TZ)
    # 코드는 화면에 한 번만 보여 주고 어디에도 남기지 않는다.
    print(f"등록 코드: {format_pair_code(code)}  (만료 {expires:%Y-%m-%d %H:%M}, 1회용)")
    return 0


def cmd_devices(args: argparse.Namespace) -> int:
    with session_scope() as db:
        if args.action == "list":
            sid = _school(db, args)
            if sid is None:
                return 1
            teachers = {t.id: t.name for t in db.scalars(select(Teacher)).all()}
            offices = {o.id: o.name for o in db.scalars(select(Office)).all()}
            rows = db.scalars(select(Device).where(Device.school_id == sid).order_by(Device.id)).all()
            print(f"{'ID':>4}  {'종류':<15} {'대상':<14} {'이름표':<14} {'마지막 접속':<17} 상태")
            for d in rows:
                owner = (teachers.get(d.teacher_id or -1) or offices.get(d.office_id or -1)
                         or mask_student_id(d.student_id))
                seen = d.last_seen_at.astimezone(clock.TZ).strftime("%Y-%m-%d %H:%M") if d.last_seen_at else "-"
                state = "폐기" if d.revoked_at else ("만료" if d.expires_at and d.expires_at <= clock.now() else "사용")
                if d.operator:
                    state += ", 서버 운영자"
                print(f"{d.id:>4}  {d.kind:<15} {owner:<14} {d.label[:14]:<14} {seen:<17} {state}")
            return 0
        if args.id is None:
            print("revoke에는 기기 ID가 필요합니다.", file=sys.stderr)
            return 1
        dev = db.get(Device, args.id)
        if dev is None:
            print(f"기기 {args.id}이(가) 없습니다.", file=sys.stderr)
            return 1
        revoke_device(db, dev, "admin_cli")
        print(f"기기 {dev.id}({dev.kind}) 폐기")
    return 0


def cmd_student(args: argparse.Namespace) -> int:
    with session_scope() as db:
        school = _school(db, args)
        if school is None:
            return 1
        try:
            sid = validate_student_id(policy.for_school(db, get_settings(), school), args.student_id)
        except ApiError as e:
            print(e.message, file=sys.stderr)
            return 1
        ensure_student(db, sid)
        block = db.get(StudentBlock, (school, sid))
        if args.action == "block" and block is None:
            db.add(StudentBlock(school_id=school, student_id=sid, created_at=clock.now()))
        elif args.action == "unblock" and block is not None:
            db.delete(block)
        audit.record(db, f"student.{args.action}", f"student:{sid}", {"student_id": sid, "school_id": school})
    print(f"학번 {mask_student_id(sid)}: {'차단' if args.action == 'block' else '차단 해제'}")
    return 0


def cmd_purge(args: argparse.Namespace) -> int:
    try:
        before_day = date.fromisoformat(args.before)
    except ValueError:
        print("--before는 YYYY-MM-DD 형식입니다.", file=sys.stderr)
        return 1
    from app.services import retention

    cutoff = clock.local_midnight_utc(before_day)
    names = {"calls": "호출", "deliveries": "전달", "student_calls": "학생 호출", "student_call_deliveries": "학생 호출 전달",
             "appointments": "예약"}
    with session_scope() as db:
        counts = retention.count_records(db, cutoff)
        for k, label in names.items():
            print(f"{label}: {counts[k]}건")
        if args.dry_run:
            print("(dry-run: 삭제하지 않음)")
            return 0
        retention.purge_records(db, cutoff)
        audit.record(db, "purge", args.before, counts)
    print(f"{before_day} 이전 기록 삭제 완료(감사 기록은 따로 보관)")
    return 0


def cmd_offsite(args: argparse.Namespace) -> int:
    from app import offsite

    region = get_settings().BACKUP_S3_REGION
    try:
        if args.action == "upload":
            print(f"서버 밖 백업: {offsite.upload(Path(args.source), args.dest, region)}")
        else:
            offsite.download(args.source, Path(args.dest), region)
    except offsite.OffsiteError as e:
        print(f"서버 밖 백업 실패: {e}", file=sys.stderr)
        return 1
    return 0


def cmd_schools(args: argparse.Namespace) -> int:
    with session_scope() as db:
        if args.action == "add":
            name = " ".join(args.name.split())
            if not name:
                print("학교 이름을 적어 주세요.", file=sys.stderr)
                return 1
            school = School(name=name, active=True)
            db.add(school)
            db.flush()
            audit.record(db, "school.added", f"school:{school.id}", None)
            print(f"학교 {school.id} '{name}' 추가. 관리자 기기 코드: teachercall pair-code admin --school {school.id}")
            return 0
        for s in db.scalars(select(School).order_by(School.id)):
            n = db.scalar(select(func.count()).select_from(Teacher).where(Teacher.school_id == s.id, Teacher.active.is_(True)))
            print(f"{s.id:>3}  {s.name or '(이름 없음)'}  선생님 {n}명{'' if s.active else '  (꺼짐)'}")
    return 0


def cmd_operator(args: argparse.Namespace) -> int:
    with session_scope() as db:
        dev = db.get(Device, args.id)
        if dev is None or dev.kind != "admin" or dev.revoked_at is not None:
            print("사용 중인 관리자 기기 ID를 적어 주세요(devices list).", file=sys.stderr)
            return 1
        dev.operator = args.action == "grant"
        audit.record(db, f"operator.{args.action}", f"device:{dev.id}", None)
        print(f"기기 {dev.id}: 서버 운영자 {'지정' if dev.operator else '해제'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m app.cli", description="교사 호출 관리 도구")
    sub = p.add_subparsers(dest="cmd", required=True)
    school_opt = argparse.ArgumentParser(add_help=False)
    school_opt.add_argument("--school", type=int, default=None, help="학교 ID(학교가 둘 이상일 때)")
    sub.add_parser("init-db", help="DB 만들기·마이그레이션").set_defaults(func=cmd_init_db)

    imp = sub.add_parser("import", help="CSV 가져오기", parents=[school_opt])
    imp.add_argument("kind", choices=list(IMPORTERS))
    imp.add_argument("file", type=Path)
    imp.add_argument("--dry-run", action="store_true")
    imp.set_defaults(func=cmd_import)

    pc = sub.add_parser("pair-code", help="1회용 기기 등록 코드(24시간)", parents=[school_opt])
    pc.add_argument("target", choices=["teacher", "admin", "school", *DEVICE_CODE_KINDS])
    pc.add_argument("name", nargs="?", default="", help="교사 이름 또는 교무실 이름(admin, school은 생략)")
    pc.set_defaults(func=cmd_pair_code)

    dv = sub.add_parser("devices", help="기기 목록·폐기", parents=[school_opt])
    dv.add_argument("action", choices=["list", "revoke"])
    dv.add_argument("id", nargs="?", type=int)
    dv.set_defaults(func=cmd_devices)

    stu = sub.add_parser("student", help="학번 차단·해제", parents=[school_opt])
    stu.add_argument("action", choices=["block", "unblock"])
    stu.add_argument("student_id")
    stu.set_defaults(func=cmd_student)

    sc = sub.add_parser("schools", help="학교 목록·추가(한 서버에 여러 학교)")
    sc.add_argument("action", choices=["list", "add"])
    sc.add_argument("name", nargs="?", default="")
    sc.set_defaults(func=cmd_schools)

    op_ = sub.add_parser("operator", help="서버 운영자 기기 지정·해제(학교 추가 화면)")
    op_.add_argument("action", choices=["grant", "revoke"])
    op_.add_argument("id", type=int)
    op_.set_defaults(func=cmd_operator)

    pg = sub.add_parser("purge", help="오래된 호출·전달·예약 기록을 지금 삭제(평소에는 매일 자동)")
    pg.add_argument("--before", required=True)
    pg.add_argument("--dry-run", action="store_true")
    pg.set_defaults(func=cmd_purge)

    off = sub.add_parser("offsite", help="백업 파일을 S3에 올리기·받기(backup.sh, restore.sh가 사용)")
    off.add_argument("action", choices=["upload", "download"])
    off.add_argument("source", help="upload: 파일, download: s3://버킷/경로/파일")
    off.add_argument("dest", help="upload: s3://버킷/경로, download: 파일")
    off.set_defaults(func=cmd_offsite)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
