"""Local LMS endpoints. Only the configured Moodle installation receives credentials."""

from contextlib import contextmanager, nullcontext
from typing import Annotated, Literal
from zipfile import BadZipFile

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import security
from ..config import settings
from ..db import get_db
from ..models import Assignment, Course, LMSConnection, Student, utc_now
from ..schemas import ApiResponse, ErrorDetail
from ..services import course_sync
from ..services.moodle_rest import MoodleError
from ..services.offline_importer import import_offline_course_directory

router = APIRouter(tags=["LMS"])
DB = Annotated[Session, Depends(get_db)]


class Connect(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    base_url: str | None = None
    auth_mode: Literal["rest_token", "web_session", "hybrid"] | None = None
    rest_token: SecretStr | None = None
    username: str | None = None
    password: SecretStr | None = None
    session_cookie: SecretStr | None = None

    @model_validator(mode="after")
    def validate_auth(self):
        if self.base_url is not None and self.base_url.rstrip(
            "/"
        ) != settings.lms_base_url.rstrip("/"):
            raise ValueError("Unexpected LMS address")
        token = bool(self.rest_token)
        web = bool(self.session_cookie or (self.username and self.password))
        if not (token or web) or (self.password and not self.username):
            raise ValueError("Missing credentials")
        if self.auth_mode is None:
            self.auth_mode = (
                "hybrid" if token and web else "rest_token" if token else "web_session"
            )
        if (self.auth_mode == "rest_token" and (not token or web)) or (
            self.auth_mode == "web_session" and (not web or token)
        ):
            raise ValueError("Credentials do not match mode")
        return self


class SyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    download_files: bool = True


class OfflineRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    local_dir: str = Field(min_length=1)
    course_shortname: str | None = None
    course_fullname: str | None = None
    semester: str | None = None


def failure(status, code, message):
    return HTTPException(status, detail=ErrorDetail(code=code, message=message))


@contextmanager
def lms_errors(db):
    try:
        yield
    except (MoodleError, InvalidToken) as exc:
        db.rollback()
        if isinstance(exc, InvalidToken):
            exc = MoodleError("LMS_AUTH_FAILED")
        message = {
            "LMS_NOT_CONNECTED": "Chưa kết nối LMS.",
            "LMS_AUTH_FAILED": "Phiên hoặc thông tin xác thực LMS không hợp lệ.",
        }.get(exc.code, "Không thể đọc dữ liệu Moodle.")
        raise failure(exc.status_code, exc.code, message) from None
    except IntegrityError:
        db.rollback()
        raise failure(409, "CONFLICT", "Dữ liệu đồng bộ bị trùng.") from None
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
        db.rollback()
        raise failure(
            502, "LMS_REQUEST_FAILED", "Dữ liệu Moodle không hợp lệ."
        ) from None


def active(db):
    return db.scalar(
        select(LMSConnection).where(
            LMSConnection.is_active == 1,
            LMSConnection.base_url == settings.lms_base_url.rstrip("/"),
        )
    )


def status_data(row):
    return {
        "connected": bool(row and (row.rest_enabled or row.session_enabled)),
        "base_url": settings.lms_base_url.rstrip("/"),
        "rest_enabled": bool(row and row.rest_enabled),
        "session_enabled": bool(row and row.session_enabled),
        **{
            key: getattr(row, key, None)
            for key in (
                "auth_mode",
                "username",
                "display_name",
                "moodle_user_id",
                "last_verified_at",
            )
        },
    }


@router.get("/lms/status")
def status(db: DB) -> ApiResponse[dict]:
    return ApiResponse(data=status_data(active(db)))


@router.post("/lms/connect")
async def connect(body: Connect, db: DB) -> ApiResponse[dict]:
    token = body.rest_token.get_secret_value() if body.rest_token else None
    cookie = body.session_cookie.get_secret_value() if body.session_cookie else None
    password = body.password.get_secret_value() if body.password else None
    with lms_errors(db):
        async with course_sync.connector(token, cookie, login=bool(password)) as client:
            info = await client.connect(body.username if password else None, password)
            row = LMSConnection(
                base_url=settings.lms_base_url.rstrip("/"),
                auth_mode=body.auth_mode,
                username=info["username"] or body.username,
                display_name=info["display_name"],
                moodle_user_id=info["moodle_user_id"],
                last_verified_at=utc_now(),
                rest_enabled=info["rest_enabled"],
                session_enabled=info["session_enabled"],
            )
            if row.rest_enabled:
                row.encrypted_ws_token = security.encrypt(token)
            if row.session_enabled:
                course_sync.save_session(row, client.session)
        db.execute(
            update(LMSConnection)
            .where(LMSConnection.is_active == 1)
            .values(
                is_active=0,
                encrypted_ws_token=None,
                encrypted_session_cookie=None,
                sesskey=None,
            )
        )
        db.add(row)
        db.commit()
        return ApiResponse(data=status_data(row))


def count_for(model):
    return (
        select(func.count())
        .where(model.course_id == Course.id)
        .correlate(Course)
        .scalar_subquery()
    )


@router.get("/lms/courses")
async def courses(db: DB, refresh: bool = False) -> ApiResponse[list[dict]]:
    if refresh:
        with lms_errors(db):
            row = active(db)
            async with course_sync.connected(row) as client:
                course_sync.upsert_courses(
                    db, await client.get_courses(row.moodle_user_id)
                )
            db.commit()
    query = select(
        *Course.__table__.columns,
        count_for(Student).label("student_count"),
        count_for(Assignment).label("assignment_count"),
    ).order_by(Course.shortname, Course.id)
    return ApiResponse(data=[dict(item) for item in db.execute(query).mappings()])


def require_course(db, course_id):
    course = db.get(Course, course_id)
    if not course:
        raise failure(404, "NOT_FOUND", "Không tìm thấy học phần.")
    return course


@router.get("/courses/{course_id}/students")
def students(course_id: int, db: DB) -> ApiResponse[list[dict]]:
    require_course(db, course_id)
    query = (
        select(*Student.__table__.columns)
        .where(Student.course_id == course_id)
        .order_by(Student.mssv)
    )
    return ApiResponse(data=[dict(item) for item in db.execute(query).mappings()])


@router.post("/lms/courses/{course_id}/sync")
async def sync(
    course_id: int, db: DB, body: SyncRequest | None = None
) -> ApiResponse[dict]:
    course = require_course(db, course_id)
    if course.source != "lms" or not course.moodle_course_id:
        raise failure(409, "CONFLICT", "Học phần offline cần nhập lại từ thư mục.")
    with lms_errors(db):
        row = active(db)
        if row and not row.rest_enabled:
            raise failure(
                400,
                "LMS_NOT_CONNECTED",
                "Cần kết nối REST để tải danh sách sinh viên và bài tập.",
            )
        cache = (
            course_sync.FileCache(settings.data_dir / "submissions" / "lms")
            if body is None or body.download_files
            else nullcontext()
        )
        with cache as storage:
            async with course_sync.connected(row) as client:
                result = await course_sync.sync_course(db, course, client, storage)
        db.commit()
        return ApiResponse(data=result)


@router.post("/lms/import-offline")
def import_offline(body: OfflineRequest, db: DB) -> ApiResponse[dict]:
    if body.local_dir.startswith(("\\\\", "//")):
        raise failure(422, "VALIDATION_ERROR", "Chỉ hỗ trợ thư mục cục bộ.")
    try:
        result = import_offline_course_directory(db, **body.model_dump())
    except FileNotFoundError:
        raise failure(
            404, "NOT_FOUND", "Không tìm thấy thư mục hoặc danh sách sinh viên."
        ) from None
    except (ValueError, OSError, BadZipFile):
        raise failure(
            422, "VALIDATION_ERROR", "Không đọc được dữ liệu học phần."
        ) from None
    return ApiResponse(data=result.to_dict())
