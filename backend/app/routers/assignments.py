"""Assignment endpoints. Moodle writes are never retried."""

from datetime import timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)
from sqlalchemy import func, select

from ..models import Assignment, Student, Submission
from ..schemas import ApiResponse, ErrorDetail
from ..services import course_sync
from ..services.moodle_rest import MoodleError
from .lms import DB, active, failure, lms_errors, require_course

router = APIRouter()
UTB_TIME = timezone(timedelta(hours=7))


class AssignmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    title: str = Field(min_length=1, max_length=255)
    description_html: str | None = None
    section_number: int = Field(default=0, ge=0)
    max_grade: int = Field(default=10, ge=1, strict=True)
    category: Literal["attendance", "homework", "group", "midterm", "essay_photo"] = (
        "homework"
    )
    allow_file: bool = True
    allow_onlinetext: bool = False
    open_at: AwareDatetime | None = None
    due_at: AwareDatetime | None = None
    cutoff_at: AwareDatetime | None = None

    @field_validator("max_grade", mode="before")
    @classmethod
    def accept_integral_real(cls, value):
        # SQLite REAL returns integral point scales as floats when cloning.
        if isinstance(value, float) and value.is_integer():
            return int(value)
        return value

    @model_validator(mode="after")
    def validate_form(self):
        times = [t for t in (self.open_at, self.due_at, self.cutoff_at) if t]
        if (
            not self.title.strip()
            or not (self.allow_file or self.allow_onlinetext)
            or times != sorted(times)
        ):
            raise ValueError("Invalid assignment")
        return self

    def form_fields(self):
        fields = {
            "grade[modgrade_type]": "point",
            "grade[modgrade_point]": int(self.max_grade),
            "assignsubmission_file_enabled": int(self.allow_file),
            "assignsubmission_onlinetext_enabled": int(self.allow_onlinetext),
        }
        for key, value in (
            ("allowsubmissionsfromdate", self.open_at),
            ("duedate", self.due_at),
            ("cutoffdate", self.cutoff_at),
        ):
            fields[f"{key}[enabled]"] = int(value is not None)
            if value:
                local = value.astimezone(UTB_TIME)
                for unit in ("year", "month", "day", "hour", "minute"):
                    fields[f"{key}[{unit}]"] = getattr(local, unit)
        return fields


class CloneInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_course_ids: list[Annotated[int, Field(strict=True, gt=0)]] = Field(
        min_length=1
    )


def require_assignment(db, assignment_id):
    item = db.get(Assignment, assignment_id)
    if not item:
        raise failure(404, "NOT_FOUND", "Không tìm thấy bài tập.")
    return item


def public(item):
    data = {
        column.name: getattr(item, column.name)
        for column in Assignment.__table__.columns
    }
    for key in ("allow_file", "allow_onlinetext"):
        data[key] = bool(data[key])
    return data


@router.get("/courses/{course_id}/assignments")
def assignments(course_id: int, db: DB) -> ApiResponse[list[dict]]:
    require_course(db, course_id)
    total = db.scalar(
        select(func.count(Student.id)).where(Student.course_id == course_id)
    )
    # Only count the latest attempt per student. Unmatched photos remain independent.
    attempts = (
        select(
            Submission.assignment_id,
            Submission.status,
            Submission.grade_status,
            func.row_number()
            .over(
                partition_by=(
                    Submission.assignment_id,
                    func.coalesce(Submission.student_id, -Submission.id),
                ),
                order_by=(Submission.attempt_number.desc(), Submission.id.desc()),
            )
            .label("rank"),
        )
        .join(Assignment)
        .where(Assignment.course_id == course_id)
        .subquery()
    )
    s = attempts.c
    counts = (
        select(
            s.assignment_id,
            func.count().filter(s.status.in_(["submitted", "late"])).label("submitted"),
            *(
                func.count().filter(s.grade_status == state).label(state)
                for state in ("ai_draft", "approved", "synced")
            ),
        )
        .where(s.rank == 1)
        .group_by(s.assignment_id)
    )
    stats = {row["assignment_id"]: row for row in db.execute(counts).mappings()}
    result = []
    for item in db.scalars(
        select(Assignment)
        .where(Assignment.course_id == course_id)
        .order_by(Assignment.id)
    ):
        values = stats.get(item.id, {})
        summary = {
            key: values.get(key, 0)
            for key in ("submitted", "ai_draft", "approved", "synced")
        }
        result.append(
            {**public(item), "submission_stats": {"total_students": total, **summary}}
        )
    return ApiResponse(data=result)


def target(db, course_id):
    course = require_course(db, course_id)
    if (
        course.source != "lms"
        or not course.moodle_course_id
        or course.moodle_course_id <= 0
    ):
        raise failure(
            422, "VALIDATION_ERROR", "Học phần đích phải được liên kết với LMS."
        )
    return course.moodle_course_id


async def rest_instance(client, course_id, cmid):
    # The form returns only a course module ID. A failed optional read must
    # not turn a successful remote write into a second creation attempt.
    if not client.rest_enabled:
        return None
    try:
        payload = await client.get_assignments([course_id])
        for course in payload["courses"]:
            if int(course["id"]) == course_id:
                for item in course["assignments"]:
                    if int(item.get("cmid") or 0) == cmid:
                        return course_sync.positive(item["id"])
    except (
        MoodleError,
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        OverflowError,
    ):
        return None
    return None


async def lookup_instance(client, course_id, cmid):
    instance = await rest_instance(client, course_id, cmid)
    if instance:
        return instance
    # Session-only Moodle exposes the instance in the edit form. Read only.
    try:
        page, _ = await client.session._page(
            "course/modedit.php", params={"update": cmid}
        )
        form = page.select_one('form.mform,form[action*="modedit.php"]')
        if form:
            fields = {
                node["name"]: node.get("value")
                for node in form.select('input[type="hidden"][name]')
            }
            if (
                fields.get("modulename") == "assign"
                and fields.get("course") == str(course_id)
                and fields.get("coursemodule") == str(cmid)
            ):
                return course_sync.positive(fields["instance"])
    except (MoodleError, KeyError, TypeError, ValueError, AttributeError):
        return None
    return None


async def publish(db, client, course_id, remote_id, body):
    result = await client.create_assignment(
        remote_id,
        body.section_number,
        body.title,
        body.description_html or "",
        **body.form_fields(),
    )
    cmid = course_sync.positive(result["cmid"])
    item = Assignment(
        course_id=course_id,
        source="lms",
        moodle_cmid=cmid,
        moodle_assign_id=await lookup_instance(client, remote_id, cmid),
        **body.model_dump(mode="json"),
    )
    db.add(item)
    db.flush()
    return public(item)


@router.post("/courses/{course_id}/assignments")
async def create(course_id: int, body: AssignmentInput, db: DB) -> ApiResponse[dict]:
    remote_id = target(db, course_id)
    with lms_errors(db):
        async with course_sync.connected(active(db)) as client:
            data = await publish(db, client, course_id, remote_id, body)
        db.commit()
    return ApiResponse(data=data)


@router.post("/assignments/{assignment_id}/clone")
async def clone(
    assignment_id: int, body: CloneInput, db: DB
) -> ApiResponse[list[dict]]:
    source = require_assignment(db, assignment_id)
    ids = body.target_course_ids
    if len(ids) != len(set(ids)) or source.course_id in ids:
        raise failure(
            422, "VALIDATION_ERROR", "Các lớp đích phải khác nhau và khác lớp gốc."
        )
    destinations = {key: target(db, key) for key in ids}
    values = {key: getattr(source, key) for key in AssignmentInput.model_fields}
    values["section_number"] = source.section_number or 0
    try:
        template = AssignmentInput.model_validate(values)
    except ValidationError:
        raise failure(
            422, "VALIDATION_ERROR", "Bài gốc không phù hợp để tạo trên LMS."
        ) from None
    created = []
    key = ids[0]
    try:
        with lms_errors(db):
            connection = active(db)
            async with course_sync.connected(connection) as client:
                for key, remote_id in destinations.items():
                    data = await publish(db, client, key, remote_id, template)
                    if key != ids[-1]:
                        # Persist each success and any rotated cookie before the next write.
                        course_sync.save_session(connection, client.session)
                        db.commit()
                        created.append(data)
            # connected() persists the final session on normal exit.
            db.commit()
            created.append(data)
    except HTTPException as exc:
        if isinstance(exc.detail, ErrorDetail):
            exc.detail.details.update(
                failed_course_id=key,
                created_course_ids=[a["course_id"] for a in created],
            )
        raise
    return ApiResponse(data=created)
