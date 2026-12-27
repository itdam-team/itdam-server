"""명세 A1 에러 형식: {"code", "message", "fields"?, "details"?}"""
import logging

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger(__name__)


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, *, details: dict | None = None,
                 fields: dict | None = None, headers: dict | None = None):
        self.status, self.code, self.message = status, code, message
        self.details, self.fields, self.headers = details, fields, headers


def _body(code: str, message: str, details: dict | None = None, fields: dict | None = None) -> dict:
    body = {"code": code, "message": message}
    if fields:
        body["fields"] = fields
    if details:
        body["details"] = details
    return body


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError):
        return JSONResponse(_body(exc.code, exc.message, exc.details, exc.fields), status_code=exc.status,
                            headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        fields = {}
        for e in exc.errors():
            loc = [str(p) for p in e.get("loc", ()) if p not in ("body", "query", "path")]
            fields[".".join(loc) or "body"] = e.get("type", "invalid")
        return JSONResponse(_body("VALIDATION_FAILED", "입력 형식 오류", fields=fields), status_code=400)

    # DB에 넣을 수 없는 값(NUL, 짝 없는 서로게이트 등). 트랜잭션은 이미 되돌려졌다.
    @app.exception_handler(psycopg.DataError)
    @app.exception_handler(UnicodeEncodeError)
    async def unstorable_value(_: Request, exc: Exception):
        log.warning("unstorable value: %s", type(exc).__name__)
        return JSONResponse(_body("VALIDATION_FAILED", "저장할 수 없는 값"), status_code=400)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException):
        code = {404: "NOT_FOUND", 405: "NOT_FOUND"}.get(exc.status_code, "INTERNAL_ERROR")
        return JSONResponse(_body(code, str(exc.detail)), status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception):
        log.exception("unhandled error")
        return JSONResponse(_body("INTERNAL_ERROR", "서버 오류"), status_code=500)
