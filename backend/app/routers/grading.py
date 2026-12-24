"""LMS grading endpoints. Only explicit teacher review can approve a draft."""

import json
from decimal import Decimal
from pathlib import Path, PurePosixPath
from threading import Lock
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import FileResponse
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    ValidationError,
)
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import settings
from ..models import AIGradeResult, Rubric, Student, Submission, SubmissionFile, utc_now
from ..schemas import ApiResponse
from ..services.ai_grader import AIGraderService, round_score
from ..services.ai_providers.base import ImageInput, MissingKey, ProviderError
from ..services.file_preprocessor import preprocess_submission_file, strip_html_safely
from ..services.job_manager import jobs
from .assignments import require_assignment
from .health import load_ai_settings
from .lms import DB, failure
from .rubrics import Criterion, validate_scores

router = APIRouter()
_grade_write_lock = Lock()
PREVIEW_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
ORIGINAL_TYPES = {**PREVIEW_TYPES, ".pdf": "application/pdf"}
ARRAYS = ("criteria_scores", "improvement_suggestions", "illegible_warnings")
USAGE = ("input_tokens", "output_tokens", "latency_ms")


class GradeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rubric_id: int | None = Field(None, gt=0, strict=True)
    provider: Literal["auto", "gemini", "openai"] = "auto"
    quality: Literal["fast", "accurate"] = "fast"
    rounding_step: Literal[0, 0.25, 0.5] | None = None


class Batch(GradeRequest):
    submission_ids: list[StrictInt] | None = None
    only_ungraded: StrictBool = True


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    criterion_id: str
    score: float = Field(ge=0, strict=True)
    reasoning: str | None = None
    title: str | None = None
    max_score: float | None = None


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    criteria_scores: list[Edit] | None = Field(None, min_length=1)
    final_grade: float | None = Field(None, ge=0, strict=True)
    final_feedback: str | None = None
    override_note: str | None = None
    approve: StrictBool | None = None


def conflict():
    return failure(409, "CONFLICT", "Bài nộp hoặc kết quả đã thay đổi, hãy tải lại.")


def columns(row):
    return {c.name: getattr(row, c.name) for c in row.__table__.columns}


def result_data(row):
    data = columns(row)
    for name in ARRAYS:
        data[name] = json.loads(data.pop(name + "_json") or "[]")
    data["token_usage"] = {name: data.pop(name) for name in USAGE}
    for key in ("is_override", "fallback_triggered"):
        data[key] = bool(data[key])
    return data


def file_data(row):
    return {
        "id": row.id,
        "submission_id": row.submission_id,
        "original_filename": row.original_filename,
        "mime_type": row.mime_type,
        "file_size": row.file_size,
        "page_order": row.page_order,
        "has_preprocessed": bool(row.preprocessed_path),
        "source_url": None,
        "created_at": row.created_at,
    }


@router.get("/assignments/{assignment_id}/submissions")
def submissions(assignment_id: int, db: DB) -> ApiResponse[list[dict]]:
    assignment = require_assignment(db, assignment_id)
    ids = select(Submission.id).where(Submission.assignment_id == assignment_id)
    files = {}
    for file in db.scalars(
        select(SubmissionFile)
        .where(SubmissionFile.submission_id.in_(ids))
        .order_by(SubmissionFile.page_order, SubmissionFile.id)
    ):
        files.setdefault(file.submission_id, []).append(file_data(file))
    latest = {}
    for result in db.scalars(
        select(AIGradeResult)
        .where(AIGradeResult.submission_id.in_(ids))
        .order_by(AIGradeResult.id)
    ):
        latest[result.submission_id] = result
    rows = []
    query = (
        select(Submission, Student)
        .outerjoin(
            Student,
            (Submission.student_id == Student.id)
            & (Student.course_id == assignment.course_id),
        )
        .where(Submission.assignment_id == assignment_id)
        .order_by(Submission.id)
    )
    for sub, student in db.execute(query):
        result = latest.get(sub.id) if sub.grade_status != "ungraded" else None
        rows.append(
            {
                **columns(sub),
                "student": columns(student) if student else None,
                "files": files.get(sub.id, []),
                "latest_ai_result": result_data(result) if result else None,
            }
        )
    return ApiResponse(data=rows)


def cache_path(value, *, output=False):
    """Reject traversal, Windows alternate streams and links anywhere under data_dir."""
    base = settings.data_dir.resolve()
    path = Path(value or "")
    try:
        # Check the raw path before resolve() can erase traversal and links.
        if ".." in path.parts or ":" in str(path)[len(path.drive) :]:
            raise ValueError
        if not path.is_absolute():
            if path.anchor:
                raise ValueError
            path = base / path
        if path.drive.casefold() != base.drive.casefold():
            raise ValueError
        current = path
        while current != base and current != current.parent:
            if current.is_symlink() or current.is_junction():
                raise ValueError
            current = current.parent
        # Resolve both sides so Windows short names match their Unicode names.
        path = path.resolve()
        relative = path.relative_to(base)
        if not relative.parts or relative.parts[0] not in (
            "submissions",
            "preprocessed",
        ):
            raise ValueError
        if not output and not path.is_file():
            raise ValueError
    except (OSError, ValueError, RuntimeError):
        raise failure(404, "NOT_FOUND", "Không tìm thấy tệp trong cache.") from None
    return path


@router.get("/submissions/{submission_id}/files/{file_id}")
def download(
    submission_id: int,
    file_id: int,
    db: DB,
    variant: Literal["original", "preprocessed"] = "original",
):
    file = db.get(SubmissionFile, file_id)
    if not file or file.submission_id != submission_id:
        raise failure(404, "NOT_FOUND", "Không tìm thấy tệp.")
    preview = variant == "preprocessed"
    path = cache_path(file.preprocessed_path if preview else file.local_path)
    name = (
        path.name if preview else Path(file.original_filename.replace("\\", "/")).name
    )
    suffix = Path(name).suffix.lower()
    media = (PREVIEW_TYPES if preview else ORIGINAL_TYPES).get(suffix)
    # A stored MIME hint may fill in a missing suffix, never override one.
    if not preview and not suffix and not name.startswith("."):
        hint = (file.mime_type or "").strip().lower()
        if hint in ORIGINAL_TYPES.values():
            media = hint
    return FileResponse(
        path,
        filename=name or "submission",
        media_type=media or "application/octet-stream",
        content_disposition_type="inline" if media else "attachment",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
    )


def inputs(sub, files):
    texts = [strip_html_safely(sub.onlinetext_html or "")]
    images = []
    previews = {}
    output = cache_path(settings.data_dir / "preprocessed" / str(sub.id), output=True)

    def collect(doc):
        if doc.kind == "unsupported":
            raise ValueError
        if doc.text_content:
            texts.append(doc.text_content)
        for image in doc.images:
            images.append(
                ImageInput(cache_path(image.path).read_bytes(), image.mime_type)
            )

    for file in files:
        path = cache_path(file.local_path)
        doc = preprocess_submission_file(
            path,
            output,
            allowed_root=settings.data_dir,
            original_filename=file.original_filename,
        )
        collect(doc)
        if doc.images:
            previews[file.id] = str(doc.images[0].path)
        for entry in doc.extracted_files:
            member = PurePosixPath(entry.original_filename)
            if "__MACOSX" in member.parts[:-1] or member.name.casefold() in (
                ".ds_store",
                "thumbs.db",
            ):
                continue
            if member.suffix.lower() == ".zip":
                raise ValueError
            child = preprocess_submission_file(
                cache_path(entry.local_path),
                output,
                allowed_root=output,
                original_filename=entry.original_filename,
            )
            collect(child)
            if child.images:
                previews.setdefault(file.id, str(child.images[0].path))
    text = "\n".join(t for t in texts if t)
    if not text.strip() and not images:
        raise ValueError
    return text, images, previews


def rubric_for(db, assignment, rubric_id):
    key = rubric_id or assignment.active_rubric_id
    rubric = db.get(Rubric, key) if key else None
    if not rubric or rubric.assignment_id != assignment.id:
        raise failure(422, "VALIDATION_ERROR", "Cần rubric thuộc bài tập này.")
    try:
        criteria = [
            Criterion.model_validate(c) for c in json.loads(rubric.criteria_json)
        ]
        if not criteria:
            raise ValueError
        validate_scores(criteria, assignment.max_grade)
    except (ValueError, TypeError, ValidationError):
        raise failure(
            422, "VALIDATION_ERROR", "Rubric hoặc thang điểm không hợp lệ."
        ) from None
    return rubric, criteria


def guard(db, sub):
    changed = db.execute(
        update(Submission)
        .where(
            Submission.id == sub.id,
            Submission.updated_at == sub.updated_at,
            Submission.grade_status == sub.grade_status,
            Submission.assignment_id == sub.assignment_id,
        )
        .values(updated_at=Submission.updated_at)
    )
    if not changed.rowcount:
        raise conflict()


def grade_one(db, key, body, config, assignment_id=None):
    sub = db.get(Submission, key)
    if not sub or (assignment_id is not None and sub.assignment_id != assignment_id):
        raise failure(404, "NOT_FOUND", "Không tìm thấy bài nộp.")
    if (
        sub.status not in ("submitted", "late")
        or sub.grade_status not in ("ungraded", "ai_draft")
        or (
            isinstance(body, Batch)
            and body.only_ungraded
            and sub.grade_status != "ungraded"
        )
    ):
        raise conflict()
    assignment = require_assignment(db, sub.assignment_id)
    rubric, criteria = rubric_for(db, assignment, body.rubric_id)
    step = (
        body.rounding_step if body.rounding_step is not None else rubric.rounding_step
    )
    config = config.model_copy(update={"rounding_step": step})
    files = list(
        db.scalars(
            select(SubmissionFile)
            .where(SubmissionFile.submission_id == key)
            .order_by(SubmissionFile.page_order, SubmissionFile.id)
        )
    )
    # Keep a detached snapshot. Do not occupy a pooled connection during OCR,
    # model retries or backoff. The conditional write below checks its version.
    db.expunge_all()
    db.rollback()
    try:
        text, images, previews = inputs(sub, files)
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 - parsers can include local paths and file contents in errors
        raise failure(
            422, "VALIDATION_ERROR", "Không thể đọc đầy đủ nội dung bài nộp."
        ) from None
    try:
        payload = AIGraderService(config=config).grade(
            text=text,
            images=images,
            rubric=criteria,
            prompt_instructions=rubric.prompt_instructions,
            sample_answer=rubric.sample_answer,
        )
    except MissingKey:
        raise failure(400, "AI_KEY_MISSING", "Chưa cấu hình khóa AI.") from None
    except ProviderError:
        raise failure(502, "AI_PROVIDER_ERROR", "Không thể chấm bài bằng AI.") from None
    data = payload.model_dump()
    for name in ARRAYS:
        data[name + "_json"] = json.dumps(data.pop(name), ensure_ascii=False)
    data.update(data.pop("token_usage"))
    result = AIGradeResult(submission_id=key, rubric_id=rubric.id, **data)
    # Serialize only SQLite writes. Commit or rollback before releasing the lock.
    with _grade_write_lock, db.begin():
        guard(db, sub)
        maximum = assignment.max_grade
        assignment = require_assignment(db, sub.assignment_id)
        sub = db.get(Submission, key)
        if (
            body.rubric_id is None and assignment.active_rubric_id != rubric.id
        ) or assignment.max_grade != maximum:
            raise conflict()
        for file in db.scalars(
            select(SubmissionFile).where(SubmissionFile.submission_id == key)
        ):
            file.preprocessed_path = previews.get(file.id)
        db.add(result)
        sub.updated_at = utc_now()
        sub.grade_status = "ai_draft"
        sub.final_grade = sub.final_feedback = None
        db.flush()
        response = result_data(result)
    return response


def config_for(body):
    return load_ai_settings().model_copy(
        update=body.model_dump(include={"provider", "quality"}, exclude_unset=True)
    )


@router.post("/submissions/{submission_id}/grade-ai")
def grade(
    submission_id: int, db: DB, body: GradeRequest | None = None
) -> ApiResponse[dict]:
    body = body or GradeRequest()
    return ApiResponse(data=grade_one(db, submission_id, body, config_for(body)))


@router.post("/assignments/{assignment_id}/grade-ai-batch")
def batch(
    assignment_id: int, body: Batch, background: BackgroundTasks, db: DB
) -> ApiResponse[dict]:
    assignment = require_assignment(db, assignment_id)
    rubric, _ = rubric_for(db, assignment, body.rubric_id)
    query = select(Submission).where(Submission.assignment_id == assignment_id)
    if body.submission_ids is not None:
        query = query.where(Submission.id.in_(body.submission_ids))
    rows = list(db.scalars(query.order_by(Submission.id)))
    if body.submission_ids is not None and len(rows) != len(body.submission_ids):
        raise failure(
            422, "VALIDATION_ERROR", "Danh sách bài nộp trùng hoặc không thuộc bài tập."
        )
    ids = [
        s.id
        for s in rows
        if s.status in ("submitted", "late")
        and (
            s.grade_status == "ungraded"
            or (not body.only_ungraded and s.grade_status == "ai_draft")
        )
    ]
    config = config_for(body)
    request = body.model_copy(update={"rubric_id": rubric.id})
    engine = db.get_bind()
    db.rollback()

    def worker(key):
        with Session(engine) as session:
            grade_one(session, key, request, config, assignment_id)

    job_id = jobs.create(len(ids))
    background.add_task(jobs.run, job_id, ids, worker, config.concurrency)
    return ApiResponse(data={"job_id": job_id})


@router.get("/jobs/{job_id}")
def job_status(job_id: str) -> ApiResponse[dict]:
    status = jobs.get(job_id)
    if not status:
        raise failure(404, "NOT_FOUND", "Không tìm thấy job.")
    return ApiResponse(data=status)


@router.patch("/grades/{result_id}")
def review(result_id: int, body: Review, db: DB) -> ApiResponse[dict]:
    result = db.get(AIGradeResult, result_id)
    if not result:
        raise failure(404, "NOT_FOUND", "Không tìm thấy kết quả.")
    sub = db.get(Submission, result.submission_id)
    if not sub or sub.grade_status not in ("ai_draft", "approved"):
        raise conflict()
    guard(db, sub)
    latest = db.scalar(
        select(AIGradeResult.id)
        .where(AIGradeResult.submission_id == sub.id)
        .order_by(AIGradeResult.id.desc())
        .limit(1)
    )
    if latest != result_id:
        raise conflict()
    assignment = require_assignment(db, sub.assignment_id)
    if not result.rubric_id:
        raise conflict()
    rubric, criteria = rubric_for(db, assignment, result.rubric_id)
    scores = json.loads(result.criteria_scores_json)
    by_id = {mark["criterion_id"]: mark for mark in scores}
    limits = {item.criterion_id: item.max_score for item in criteria}
    if by_id.keys() != limits.keys() or len(scores) != len(limits):
        raise conflict()
    if not body.model_dump(exclude_none=True):
        raise failure(422, "VALIDATION_ERROR", "Thiếu nội dung chỉnh sửa.")
    if body.criteria_scores:
        seen = set()
        for edit in body.criteria_scores:
            key = edit.criterion_id
            if key in seen or key not in limits or edit.score > limits[key]:
                raise failure(422, "VALIDATION_ERROR", "Điểm tiêu chí không hợp lệ.")
            seen.add(key)
            by_id[key]["score"] = edit.score
            if edit.reasoning is not None:
                by_id[key]["reasoning"] = edit.reasoning
        result.criteria_scores_json = json.dumps(scores, ensure_ascii=False)
        result.raw_total = float(sum(Decimal(str(mark["score"])) for mark in scores))
        result.rounded_total = min(
            assignment.max_grade, round_score(result.raw_total, rubric.rounding_step)
        )
        if body.final_grade is None:
            sub.final_grade = result.rounded_total
    if body.final_grade is not None:
        if body.final_grade > assignment.max_grade:
            raise failure(422, "VALIDATION_ERROR", "Điểm vượt thang điểm.")
        sub.final_grade = body.final_grade
    if body.final_feedback is not None:
        sub.final_feedback = body.final_feedback
    if body.override_note is not None:
        result.override_note = body.override_note
    edited = (
        body.criteria_scores is not None
        or body.final_grade is not None
        or body.final_feedback is not None
    )
    if edited:
        result.is_override = 1
    if body.approve is True:
        if sub.final_grade is None:
            sub.final_grade = result.rounded_total
        if not 0 <= sub.final_grade <= assignment.max_grade:
            raise conflict()
        if sub.final_feedback is None:
            sub.final_feedback = result.feedback_vi
        sub.grade_status = "approved"
    elif body.approve is False or edited:
        sub.grade_status = "ai_draft"
    sub.updated_at = utc_now()
    db.flush()
    data = {
        **result_data(result),
        "grade_status": sub.grade_status,
        "final_grade": sub.final_grade,
        "final_feedback": sub.final_feedback,
    }
    db.commit()
    return ApiResponse(data=data)
