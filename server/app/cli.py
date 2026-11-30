"""관리 CLI. PLAN 10장. 웹 관리자 화면은 만들지 않는다.

    python -m app.cli init-db
    python -m app.cli import offices|teachers|periods|timetable|calendar FILE [--dry-run]
    python -m app.cli pair-code teacher "이름"
    python -m app.cli pair-code monitor|kiosk|board "교무실"
    python -m app.cli pair-code admin                    (자리 배치 편집용 관리자 기기)
    python -m app.cli devices list|revoke ID
    python -m app.cli student block|unblock 학번
    python -m app.cli purge --before 2027-02-28 [--dry-run]
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import delete, func, select

from app import clock
from app.config import get_settings
from app.db import session_scope
from app.importer import IMPORTERS, ImportError_, run_import
from app.models import Appointment, AuditLog, Call, Delivery, Device, Office, Teacher
from app.security import format_pair_code, mask_student_id
from app.services import audit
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


def cmd_import(args: argparse.Namespace) -> int:
    try:
        with session_scope() as db:
            plan = run_import(db, args.kind, args.file, args.dry_run)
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
        if args.target == "admin":
            # 관리자(자리 배치 편집) 기기. 이름은 기기 이름표로만 쓴다.
            code, row = issue_pair_code(db, "admin", ttl=timedelta(hours=settings.PAIR_CODE_TTL_H))
        elif args.target == "teacher":
            teachers = db.scalars(select(Teacher).where(Teacher.name == args.name, Teacher.active.is_(True))).all()
            if len(teachers) != 1:
                print(f"활성 교사 '{args.name}'을(를) 하나로 찾지 못했습니다({len(teachers)}명).", file=sys.stderr)
                return 1
            code, row = issue_pair_code(
                db, "teacher", teacher_id=teachers[0].id, ttl=timedelta(hours=settings.PAIR_CODE_TTL_H)
            )
        else:
            office = db.scalar(select(Office).where(Office.name == args.name, Office.active.is_(True)))
            if office is None:
                print(f"활성 교무실 '{args.name}'이(가) 없습니다.", file=sys.stderr)
                return 1
            code, row = issue_pair_code(
                db, DEVICE_CODE_KINDS[args.target], office_id=office.id,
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
            teachers = {t.id: t.name for t in db.scalars(select(Teacher)).all()}
            offices = {o.id: o.name for o in db.scalars(select(Office)).all()}
            rows = db.scalars(select(Device).order_by(Device.id)).all()
            print(f"{'ID':>4}  {'종류':<15} {'대상':<14} {'이름표':<14} {'마지막 접속':<17} 상태")
            for d in rows:
                owner = (teachers.get(d.teacher_id or -1) or offices.get(d.office_id or -1)
                         or mask_student_id(d.student_id))
                seen = d.last_seen_at.astimezone(clock.TZ).strftime("%Y-%m-%d %H:%M") if d.last_seen_at else "-"
                state = "폐기" if d.revoked_at else ("만료" if d.expires_at and d.expires_at <= clock.now() else "사용")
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
    settings = get_settings()
    from app.errors import ApiError

    try:
        sid = validate_student_id(settings, args.student_id)
    except ApiError as e:
        print(e.message, file=sys.stderr)
        return 1
    with session_scope() as db:
        st = ensure_student(db, sid)
        st.blocked = args.action == "block"
        audit.record(db, f"student.{args.action}", f"student:{sid}", {"student_id": sid})
    print(f"학번 {mask_student_id(sid)}: {'차단' if args.action == 'block' else '차단 해제'}")
    return 0


def cmd_purge(args: argparse.Namespace) -> int:
    try:
        before_day = date.fromisoformat(args.before)
    except ValueError:
        print("--before는 YYYY-MM-DD 형식입니다.", file=sys.stderr)
        return 1
    cutoff = clock.local_midnight_utc(before_day)
    with session_scope() as db:
        call_ids = select(Call.id).where(Call.created_at < cutoff)
        counts = {
            "호출": db.scalar(select(func.count()).select_from(Call).where(Call.created_at < cutoff)),
            "전달": db.scalar(select(func.count()).select_from(Delivery).where(Delivery.call_id.in_(call_ids))),
            "예약": db.scalar(select(func.count()).select_from(Appointment).where(Appointment.created_at < cutoff)),
            "감사 기록": db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.at < cutoff)),
        }
        for k, v in counts.items():
            print(f"{k}: {v}건")
        if args.dry_run:
            print("(dry-run: 삭제하지 않음)")
            db.rollback()
            return 0
        db.execute(delete(Delivery).where(Delivery.call_id.in_(call_ids)))
        db.execute(delete(Call).where(Call.created_at < cutoff))
        db.execute(delete(Appointment).where(Appointment.created_at < cutoff))
        db.execute(delete(AuditLog).where(AuditLog.at < cutoff))
        audit.record(db, "purge", args.before, {k: v for k, v in zip(("calls", "deliveries", "appointments", "audit"), counts.values(), strict=True)})
    print(f"{before_day} 이전 기록 삭제 완료")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m app.cli", description="교사 호출 관리 도구")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db", help="DB 만들기·마이그레이션").set_defaults(func=cmd_init_db)

    imp = sub.add_parser("import", help="CSV 가져오기")
    imp.add_argument("kind", choices=list(IMPORTERS))
    imp.add_argument("file", type=Path)
    imp.add_argument("--dry-run", action="store_true")
    imp.set_defaults(func=cmd_import)

    pc = sub.add_parser("pair-code", help="1회용 기기 등록 코드(24시간)")
    pc.add_argument("target", choices=["teacher", "admin", *DEVICE_CODE_KINDS])
    pc.add_argument("name", nargs="?", default="", help="교사 이름 또는 교무실 이름(admin은 생략)")
    pc.set_defaults(func=cmd_pair_code)

    dv = sub.add_parser("devices", help="기기 목록·폐기")
    dv.add_argument("action", choices=["list", "revoke"])
    dv.add_argument("id", nargs="?", type=int)
    dv.set_defaults(func=cmd_devices)

    stu = sub.add_parser("student", help="학번 차단·해제")
    stu.add_argument("action", choices=["block", "unblock"])
    stu.add_argument("student_id")
    stu.set_defaults(func=cmd_student)

    pg = sub.add_parser("purge", help="오래된 호출·전달·예약·감사 기록 삭제")
    pg.add_argument("--before", required=True)
    pg.add_argument("--dry-run", action="store_true")
    pg.set_defaults(func=cmd_purge)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
