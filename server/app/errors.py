"""오류 형식: {"error": {"code", "message", "retry_after"?}}. PLAN 5장."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class ApiError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        retry_after: int | None = None,
        details: list[str] | None = None,
        extra: dict | None = None,
    ) -> None:
        super().__init__(code)
        self.extra = extra
        self.details = details
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after


def _body(
    code: str, message: str, retry_after: int | None = None, details: list[str] | None = None, extra: dict | None = None
) -> dict:
    err: dict = {"code": code, "message": message}
    if retry_after is not None:
        err["retry_after"] = retry_after
    if details:
        err["details"] = details
    if extra:
        err.update(extra)
    return {"error": err}


_HTTP_MESSAGES = {
    401: ("unauthorized", "등록된 기기가 아닙니다. 다시 등록해 주세요."),
    403: ("forbidden", "권한이 없습니다."),
    404: ("not_found", "찾을 수 없습니다."),
    405: ("method_not_allowed", "지원하지 않는 요청입니다."),
}


def install_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_req: Request, exc: ApiError) -> JSONResponse:
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        return JSONResponse(
            _body(exc.code, exc.message, exc.retry_after, exc.details, exc.extra), status_code=exc.status, headers=headers
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_req: Request, exc: RequestValidationError) -> JSONResponse:
        # 입력값은 응답·로그에 되돌려 보내지 않는다(QR 원문, 코드 등이 섞일 수 있음). 잘못된 항목의 위치(이름)만 알려 준다.
        fields: list[str] = []
        for e in exc.errors():
            loc = ".".join(str(x) for x in e.get("loc", ()) if x not in ("body", "query", "path", "header", "cookie"))
            if loc and loc not in fields:
                fields.append(loc)
        shown = fields[:5]
        msg = "요청 형식이 올바르지 않습니다."
        if shown:
            msg += f" (잘못된 항목: {', '.join(shown)}{' 외' if len(fields) > 5 else ''})"
        return JSONResponse(_body("invalid_request", msg, details=fields[:20]), status_code=400)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_req: Request, exc: StarletteHTTPException) -> JSONResponse:
        code, msg = _HTTP_MESSAGES.get(exc.status_code, ("error", "요청을 처리할 수 없습니다."))
        return JSONResponse(_body(code, msg), status_code=exc.status_code)
