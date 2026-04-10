import structlog
from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.common.exceptions import AppException

logger = structlog.get_logger()


async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    details = [{"field": str(e["loc"][-1]), "reason": e["msg"]} for e in exc.errors()]
    return JSONResponse(
        status_code=400,
        content={"error": {"code": "VALIDATION_ERROR", "message": "입력값이 유효하지 않습니다.", "details": details}},
    )


async def app_exception_handler(request: Request, exc: AppException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=exc.to_dict(),
    )


async def generic_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    # Python 3.11+ ExceptionGroup 언래핑 — anyio TaskGroup 안에서 발생한 AppException 처리
    if isinstance(exc, BaseExceptionGroup):
        for inner in exc.exceptions:
            if isinstance(inner, AppException):
                return JSONResponse(
                    status_code=inner.status_code,
                    content=inner.to_dict(),
                )

    logger.exception("Unhandled exception", path=str(request.url))
    return JSONResponse(
        status_code=500,
        content={"error": {"code": "INTERNAL_ERROR", "message": "서버 내부 오류가 발생했습니다.", "details": None}},
    )
