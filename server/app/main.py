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

from fastapi import APIRouter, FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api import admin_classrooms, admin_csv, admin_policy, admin_schools, admin_devices, agent, appointments, board, calls, classroom, devices, duties, layout, roster, staff, stream, students, teachers, waitlist
from app.config import Settings, get_settings
from app.db import get_engine, session_scope
from app.errors import install_handlers
from app.schemas import Health

log = logging.getLogger("teachercall")


PRESENCE_REFRESH_S = 10
_last_presence_refresh = float("-inf")
# 스케줄러가 마지막으로 성공한 때. 이만큼 성공하지 못하면 healthz가 실패한다(호출 알림이 조용히 멈추는 것을 알리려고).
SCHEDULER_STALL_S = 60
_last_tick_ok = float("-inf")


def _tick(settings: Settings) -> None:
    global _last_presence_refresh
    from app.services import calls as call_service
    from app.services import class_notice, lunch_ask
    from app.services import escalation
    from app.services import presence as presence_service
    from app.services import waitlist as waitlist_service
    from app.services import announcements, classrooms
    from app.services import retention, student_calls

    with session_scope() as db:
        call_service.expire_due(db)
        escalation.escalate_due(db, settings)
        call_service.announce_due(db, settings)
        presence_service.expire_notes(db)
        waitlist_service.purge_old(db)
        # 학급 전자칠판(docs/EBOARD_PLAN.md)
        student_calls.expire_due(db)
        student_calls.escalate_due(db, settings)
        announcements.refresh_due(db)
        classrooms.publish_phases(db)
        # 재실 자동 판정(시간표·근무 시간)은 10초마다(PLAN 3.1)
        mono = time.monotonic()
        if mono - _last_presence_refresh >= PRESENCE_REFRESH_S:
            _last_presence_refresh = mono
            presence_service.refresh_all(db, settings)
            class_notice.notify_due(db, settings)
            lunch_ask.ask_due(db, settings)
            retention.run_due(db, settings)


NEIS_CHECK_S = 600
NEIS_MAX_AGE_S = 6 * 3600


def _neis_tick(settings: Settings) -> None:
    """NEIS 급식·학사일정을 6시간마다 가져온다. 바깥 서버라 느릴 수 있어 1초 스케줄러와 따로 돈다."""
    from app import clock
    from app.models import NeisCache
    from app.services import neis

    from app.services import tenancy

    with session_scope() as db:
        school_ids = tenancy.active_school_ids(db)
    for sid in school_ids:  # 학교마다 따로 커밋(한 학교가 실패해도 다른 학교는 갱신)
        with session_scope() as db:
            if not neis.enabled(db, settings, sid):
                continue
            row = db.get(NeisCache, (sid, "meal", clock.local_now().date().isoformat()))
            if row is not None and (clock.now() - row.fetched_at).total_seconds() < NEIS_MAX_AGE_S:
                continue
            try:
                neis.refresh(db, settings, sid, clock.local_now().date())
            except neis.NeisError as e:
                log.warning("NEIS 갱신 실패(학교 %s): %s", sid, e)


async def _neis_loop(stop: asyncio.Event, settings: Settings) -> None:
    while not stop.is_set():
        try:
            await asyncio.to_thread(_neis_tick, settings)
        except Exception:  # noqa: BLE001
            log.exception("NEIS 갱신 오류")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=NEIS_CHECK_S)


async def _scheduler(stop: asyncio.Event, settings: Settings) -> None:
    """1초마다 DB에서 기한이 지난 항목을 처리한다(PLAN 3.3). 타이머를 메모리에만 두지 않는다."""
    global _last_tick_ok
    while not stop.is_set():
        try:
            await asyncio.to_thread(_tick, settings)
            _last_tick_ok = time.monotonic()
        except Exception:  # noqa: BLE001
            log.exception("스케줄러 오류")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=1.0)


def create_app(settings: Settings | None = None, *, run_scheduler: bool = True) -> FastAPI:
    settings = settings or get_settings()

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        global _last_presence_refresh, _last_tick_ok
        _last_tick_ok = time.monotonic()  # 켜지는 동안은 멈춘 것으로 보지 않는다
        _last_presence_refresh = float("-inf")  # 시작하자마자 한 번 계산
        stop = asyncio.Event()
        tasks = [asyncio.create_task(_scheduler(stop, settings)), asyncio.create_task(_neis_loop(stop, settings))] \
            if run_scheduler else []
        yield
        stop.set()
        for task in tasks:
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
    def healthz(response: Response) -> Health:
        """정상이 아니면 503. 바깥 감시 서비스와 deploy/monitor.sh가 상태 코드만 보고도 알 수 있다."""
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
            db_ok = True
        except Exception:  # noqa: BLE001
            log.exception("DB 상태 확인 실패")
            db_ok = False
        ticking = not run_scheduler or time.monotonic() - _last_tick_ok < SCHEDULER_STALL_S
        if not (db_ok and ticking):
            response.status_code = 503
        return Health(ok=db_ok and ticking, db=db_ok, scheduler=ticking)

    for module in (devices, students, teachers, layout, roster, admin_devices, admin_csv, board, calls, appointments, waitlist, duties, stream, agent,
                   staff, classroom, admin_classrooms, admin_schools, admin_policy):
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
