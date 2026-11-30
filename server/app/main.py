"""FastAPI 앱.

실행: uvicorn --factory app.main:create_app --host 127.0.0.1 --port 8000 --workers 1
워커는 반드시 1개(PLAN 1). SSE 구독자와 속도 제한이 프로세스 메모리에 있다.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api import appointments, calls, devices, stream, students, teachers
from app.config import Settings, get_settings
from app.db import get_engine
from app.errors import install_handlers
from app.schemas import Health

log = logging.getLogger("teachercall")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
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

    for module in (devices, students, teachers, calls, appointments, stream):
        api.include_router(module.router)
    api.include_router(teachers.teacher_router)
    app.include_router(api)
    return app
