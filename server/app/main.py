"""FastAPI 앱.

실행: uvicorn --factory app.main:create_app --host 127.0.0.1 --port 8000 --workers 1
워커는 반드시 1개(PLAN 1). SSE 구독자와 속도 제한이 프로세스 메모리에 있다.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api import appointments, calls, devices, layout, stream, students, teachers
from app.config import Settings, get_settings
from app.db import get_engine, session_scope
from app.errors import install_handlers
from app.schemas import Health

log = logging.getLogger("teachercall")


def _tick() -> None:
    from app.services import calls as call_service

    with session_scope() as db:
        call_service.expire_due(db)


async def _scheduler(stop: asyncio.Event) -> None:
    """1초마다 DB에서 기한이 지난 항목을 처리한다(PLAN 3.3). 타이머를 메모리에만 두지 않는다."""
    while not stop.is_set():
        try:
            await asyncio.to_thread(_tick)
        except Exception:  # noqa: BLE001
            log.exception("스케줄러 오류")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=1.0)


def create_app(settings: Settings | None = None, *, run_scheduler: bool = True) -> FastAPI:
    settings = settings or get_settings()

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        stop = asyncio.Event()
        task = asyncio.create_task(_scheduler(stop)) if run_scheduler else None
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

    for module in (devices, students, teachers, layout, calls, appointments, stream):
        api.include_router(module.router)
    api.include_router(teachers.teacher_router)
    app.include_router(api)
    return app
