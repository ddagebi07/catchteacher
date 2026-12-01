"""시간표·교시·달력 CSV 올리기·내려받기(관리자 웹). 사용자 지시 2026-12-01.

- 형식은 CLI 가져오기와 같다(PLAN 10, 한국어 머리글 새 양식과 예전 영어 양식 모두). 먼저 미리 보기(dry_run)로 추가·변경·삭제를 보여 주고, 반영은 한 트랜잭션.
- 반영하면 바로 재실을 다시 계산해 화면에 알린다.
- 내려받기는 지금 DB 내용을 같은 머리글로 만든다(엑셀에서 열리도록 UTF-8 BOM).
- 교무실·선생님 명단은 /admin/roster 화면에서 고친다(CSV로 올리면 빠진 선생님이 꺼지므로 여기서는 받지 않는다).
"""

from __future__ import annotations

import base64
import binascii
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.auth import Auth, require_admin
from app import hwpx
from app.config import Settings, get_settings
from app.csvforms import FormError
from app.db import get_session
from app.errors import ApiError
from app.importer import ImportError_, export_csv, parse_csv, run_import_text
from app.schemas import Strict
from app.services import audit
from app.services import presence as presence_service

router = APIRouter(prefix="/admin/csv", tags=["시간표 CSV(관리자)"])
ADMIN = require_admin()
Kind = Literal["periods", "timetable", "calendar"]
FILENAMES = {"periods": "교시표.csv", "timetable": "시간표.csv", "calendar": "학사일정.csv"}
ASCII_NAMES = {"periods": "periods.csv", "timetable": "timetable.csv", "calendar": "calendar.csv"}
MAX_CSV_CHARS = 1_000_000
MAX_HWPX_B64 = 28_000_000  # 20MB 파일의 base64


class CsvUpload(Strict):
    content: str = Field(max_length=MAX_CSV_CHARS)
    dry_run: bool = True


class CsvResult(BaseModel):
    applied: bool
    added: list[str]
    changed: list[str]
    removed: list[str]
    notes: list[str]


@router.get("/{kind}", summary="CSV 내려받기", response_class=Response)
def download(kind: Kind, _: Auth = Depends(ADMIN), db: Session = Depends(get_session)) -> Response:
    body = "\ufeff" + export_csv(db, kind)
    return Response(
        body.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename=\"{ASCII_NAMES[kind]}\"; filename*=UTF-8''{quote(FILENAMES[kind])}",
            "Cache-Control": "no-store",
        },
    )


@router.post("/{kind}", response_model=CsvResult, summary="CSV 올리기(dry_run이면 미리 보기만)")
def upload(
    kind: Kind,
    body: CsvUpload,
    auth: Auth = Depends(ADMIN),
    db: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> CsvResult:
    try:
        rows = parse_csv(body.content, kind)
        plan = run_import_text(db, kind, rows, body.dry_run)
    except ImportError_ as e:
        db.rollback()
        raise ApiError(400, "invalid_csv", "CSV에 오류가 있어 아무것도 바꾸지 않았습니다.",
                       details=e.errors[:50]) from e
    if body.dry_run:
        db.rollback()
    else:
        audit.record(db, "csv.imported", kind,
                     {"added": len(plan.added), "changed": len(plan.changed), "removed": len(plan.removed)},
                     auth.device.id)
        presence_service.refresh_all(db, settings)
    return CsvResult(applied=not body.dry_run, added=plan.added, changed=plan.changed, removed=plan.removed,
                     notes=plan.notes)


class HwpxUpload(Strict):
    data: str = Field(max_length=MAX_HWPX_B64, description="hwpx 파일 내용(base64)")
    homeroom_for_blank: bool = True


class HwpxResult(BaseModel):
    csv: str
    classes: list[str]
    teachers: int
    lessons: int
    blank_cells: int
    warnings: list[str]


@router.post("/timetable/hwpx", response_model=HwpxResult, summary="학급별 시간표 hwpx → 교사별 시간표 CSV(반영하지 않음)")
def convert_hwpx(body: HwpxUpload, _: Auth = Depends(ADMIN)) -> HwpxResult:
    """변환만 한다. 돌려준 CSV를 POST /admin/csv/timetable로 미리 보기·반영한다. 원본은 저장하지 않는다."""
    try:
        raw = base64.b64decode(body.data, validate=True)
        r = hwpx.convert(raw, body.homeroom_for_blank)
    except binascii.Error as e:
        raise ApiError(400, "invalid_hwpx", "파일을 읽지 못했습니다.") from e
    except FormError as e:
        raise ApiError(400, "invalid_hwpx", "hwpx 시간표를 읽지 못했습니다.", details=e.errors[:50]) from e
    return HwpxResult(csv=r.csv, classes=r.classes, teachers=r.teachers, lessons=r.lessons,
                      blank_cells=r.blank_cells, warnings=r.warnings)
