import logging
from contextlib import asynccontextmanager
from importlib import import_module
from pkgutil import iter_modules

from fastapi import APIRouter, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from . import __version__, db, routers
from .schemas import ApiError, ErrorDetail


@asynccontextmanager
async def lifespan(app):
    db.init_db()
    try:
        yield
    finally:
        db.engine.dispose()


app = FastAPI(title="UTB-LMS", version=__version__, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def error(status, code, message):
    body = ApiError(error=ErrorDetail(code=code, message=message))
    return JSONResponse(body.model_dump(), status_code=status)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    # Pydantic errors can contain the entire input, including credentials.
    return error(422, "VALIDATION_ERROR", "Dữ liệu không hợp lệ.")


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    if isinstance(exc.detail, ErrorDetail):
        return JSONResponse(
            ApiError(error=exc.detail).model_dump(), status_code=exc.status_code
        )
    code = {404: "NOT_FOUND", 409: "CONFLICT", 422: "VALIDATION_ERROR"}.get(
        exc.status_code, "HTTP_ERROR"
    )
    return error(
        exc.status_code,
        code,
        "Không tìm thấy tài nguyên." if exc.status_code == 404 else "Yêu cầu thất bại.",
    )


@app.exception_handler(Exception)
async def internal_error(request, exc):
    logging.getLogger(__name__).exception("Unhandled error")
    return error(500, "INTERNAL_ERROR", "Lỗi nội bộ.")


for module in iter_modules(routers.__path__, routers.__name__ + "."):
    if not module.ispkg:
        router = getattr(import_module(module.name), "router", None)
        if isinstance(router, APIRouter):
            app.include_router(router, prefix="/api/v1")
