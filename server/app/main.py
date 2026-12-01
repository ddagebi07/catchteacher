"""FastAPI 앱.

실행: uvicorn --factory app.main:create_app --host 127.0.0.1 --port 8000 --workers 1
워커는 반드시 1개(PLAN 1). SSE 구독자와 속도 제한이 프로세스 메모리에 있다.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api import admin_csv, admin_devices, agent, appointments, board, calls, devices, duties, layout, roster, stream, students, teachers, waitlist
from app.config import Settings, get_settings
from app.db import get_engine, session_scope
from app.errors import install_handlers
from app.schemas import Health

log = logging.getLogger("teachercall")


PRESENCE_REFRESH_S = 10
_last_presence_refresh = float("-inf")


def _tick(settings: Settings) -> None:
    global _last_presence_refresh
    from app.services import calls as call_service
    from app.services import class_notice, lunch_ask
    from app.services import escalation
    from app.services import presence as presence_service
    from app.services import waitlist as waitlist_service

    with session_scope() as db:
        call_service.expire_due(db)
        escalation.escalate_due(db, settings)
        call_service.announce_due(db, settings)
        presence_service.expire_notes(db)
        waitlist_service.purge_old(db)
        # 재실 자동 판정(시간표·근무 시간)은 10초마다(PLAN 3.1)
        mono = time.monotonic()
        if mono - _last_presence_refresh >= PRESENCE_REFRESH_S:
            _last_presence_refresh = mono
            presence_service.refresh_all(db, settings)
            class_notice.notify_due(db, settings)
            lunch_ask.ask_due(db, settings)


async def _scheduler(stop: asyncio.Event, settings: Settings) -> None:
    """1초마다 DB에서 기한이 지난 항목을 처리한다(PLAN 3.3). 타이머를 메모리에만 두지 않는다."""
    while not stop.is_set():
        try:
            await asyncio.to_thread(_tick, settings)
        except Exception:  # noqa: BLE001
            log.exception("스케줄러 오류")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=1.0)


def create_app(settings: Settings | None = None, *, run_scheduler: bool = True) -> FastAPI:
    settings = settings or get_settings()

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        global _last_presence_refresh
        _last_presence_refresh = float("-inf")  # 시작하자마자 한 번 계산
        stop = asyncio.Event()
        task = asyncio.create_task(_scheduler(stop, settings)) if run_scheduler else None
        yield
        stop.set()
        if task:
            await task

    app = FastAPI(
        lifespan=lifespan,
        title="교사 호출 API",
        version="0.1.0",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    install_handlers(app)
    if settings.APP_ORIGINS:
        # 교사 앱(Capacitor)만 허용. 앱은 Bearer를 쓰므로 쿠키(credentials)는 허용하지 않는다(PLAN 6.3).
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.APP_ORIGINS,
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
            allow_credentials=False,
        )

    api = APIRouter(prefix="/api")

    @api.get("/healthz", response_model=Health, tags=["상태"], summary="서버와 DB 상태")
    def healthz() -> Health:
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
            return Health(ok=True, db=True)
        except Exception:  # noqa: BLE001
            log.exception("DB 상태 확인 실패")
            return Health(ok=False, db=False)

    for module in (devices, students, teachers, layout, roster, admin_devices, admin_csv, board, calls, appointments, waitlist, duties, stream, agent):
        api.include_router(module.router)
    api.include_router(teachers.teacher_router)
    app.include_router(api)
    if settings.DEV_INSECURE_HTTP:
        log.warning("DEV_INSECURE_HTTP가 켜져 있습니다. 개발·시험 전용이며 운영에서 쓰지 않습니다.")
    if settings.WEB_DIST:
        _mount_web(app, settings.WEB_DIST)
    return app


def _mount_web(app: FastAPI, dist) -> None:  # noqa: ANN001
    """빌드한 웹을 제공한다. /api 밖의 경로는 SPA라 index.html로 돌린다(운영에서는 Caddy가 맡는다)."""
    from pathlib import Path

    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    dist = Path(dist).resolve()
    index = dist / "index.html"
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        if path.startswith("api/"):
            from fastapi import HTTPException

            raise HTTPException(404)
        f = (dist / path).resolve()
        if path and f.is_file() and dist in f.parents:
            return FileResponse(f)
        return FileResponse(index)
