"""SQLite mappings for API_CONTRACT section 2."""

from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe

from sqlalchemy import (
    REAL,
    Column,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    text,
)

from .db import Base


def utc_now(hours=0):
    return (
        (datetime.now(UTC) + timedelta(hours=hours)).isoformat().replace("+00:00", "Z")
    )


class LMSConnection(Base):
    __tablename__ = "lms_connections"
    __table_args__ = (
        Index(
            "uq_active_connection",
            "is_active",
            unique=True,
            sqlite_where=text("is_active = 1"),
        ),
        {"sqlite_autoincrement": True},
    )
    id = Column(Integer, primary_key=True)
    base_url = Column(Text, nullable=False, server_default="https://lms.utb.edu.vn")
    auth_mode = Column(Text, nullable=False)
    username = Column(Text)
    display_name = Column(Text)
    moodle_user_id = Column(Integer)
    encrypted_ws_token = Column(Text)
    encrypted_session_cookie = Column(Text)
    sesskey = Column(Text)
    rest_enabled = Column(Integer, server_default=text("0"))
    session_enabled = Column(Integer, server_default=text("0"))
    is_active = Column(Integer, server_default=text("1"))
    last_verified_at = Column(Text)
    created_at = Column(Text, nullable=False, default=utc_now)
    updated_at = Column(Text, nullable=False, default=utc_now, onupdate=utc_now)


class Course(Base):
    __tablename__ = "courses"
    __table_args__ = ({"sqlite_autoincrement": True},)
    id = Column(Integer, primary_key=True)
    moodle_course_id = Column(Integer, unique=True)
    shortname = Column(Text, nullable=False)
    fullname = Column(Text, nullable=False)
    semester = Column(Text)
    source = Column(Text, nullable=False)
    local_dir = Column(Text)
    last_synced_at = Column(Text)
    created_at = Column(Text, nullable=False, default=utc_now)
    updated_at = Column(Text, nullable=False, default=utc_now, onupdate=utc_now)


class Student(Base):
    __tablename__ = "students"
    __table_args__ = (
        UniqueConstraint("course_id", "mssv"),
        {"sqlite_autoincrement": True},
    )
    id = Column(Integer, primary_key=True)
    course_id = Column(
        Integer, ForeignKey("courses.id", ondelete="CASCADE"), nullable=False
    )
    moodle_user_id = Column(Integer)
    mssv = Column(Text, nullable=False)
    first_name = Column(Text)
    last_name = Column(Text)
    full_name = Column(Text, nullable=False)
    normalized_name = Column(Text, nullable=False)
    email = Column(Text)
    class_group = Column(Text)
    created_at = Column(Text, nullable=False, default=utc_now)


class Assignment(Base):
    __tablename__ = "assignments"
    __table_args__ = ({"sqlite_autoincrement": True},)
    id = Column(Integer, primary_key=True)
    course_id = Column(
        Integer, ForeignKey("courses.id", ondelete="CASCADE"), nullable=False
    )
    moodle_assign_id = Column(Integer)
    moodle_cmid = Column(Integer)
    section_number = Column(Integer)
    title = Column(Text, nullable=False)
    description_html = Column(Text)
    max_grade = Column(REAL, server_default=text("10.0"))
    category = Column(Text, server_default="homework")
    allow_file = Column(Integer, server_default=text("1"))
    allow_onlinetext = Column(Integer, server_default=text("0"))
    open_at = Column(Text)
    due_at = Column(Text)
    cutoff_at = Column(Text)
    source = Column(Text, nullable=False)
    active_rubric_id = Column(Integer)
    last_synced_at = Column(Text)
    created_at = Column(Text, nullable=False, default=utc_now)
    updated_at = Column(Text, nullable=False, default=utc_now, onupdate=utc_now)


class Rubric(Base):
    __tablename__ = "rubrics"
    __table_args__ = ({"sqlite_autoincrement": True},)
    id = Column(Integer, primary_key=True)
    assignment_id = Column(
        Integer, ForeignKey("assignments.id", ondelete="CASCADE"), nullable=False
    )
    name = Column(Text, nullable=False)
    version = Column(Integer, server_default=text("1"))
    rounding_step = Column(REAL, server_default=text("0.25"))
    prompt_instructions = Column(Text)
    sample_answer = Column(Text)
    criteria_json = Column(Text, nullable=False)
    created_at = Column(Text, nullable=False, default=utc_now)
    updated_at = Column(Text, nullable=False, default=utc_now, onupdate=utc_now)


class Submission(Base):
    __tablename__ = "submissions"
    __table_args__ = ({"sqlite_autoincrement": True},)
    id = Column(Integer, primary_key=True)
    assignment_id = Column(
        Integer, ForeignKey("assignments.id", ondelete="CASCADE"), nullable=False
    )
    student_id = Column(Integer, ForeignKey("students.id", ondelete="SET NULL"))
    moodle_submission_id = Column(Integer)
    attempt_number = Column(Integer, server_default=text("0"))
    submission_type = Column(Text, nullable=False)
    status = Column(Text, nullable=False)
    onlinetext_html = Column(Text)
    submitted_at = Column(Text)
    lms_current_grade = Column(REAL)
    lms_feedback = Column(Text)
    final_grade = Column(REAL)
    final_feedback = Column(Text)
    grade_status = Column(Text, server_default="ungraded")
    photo_batch_id = Column(
        Integer, ForeignKey("photo_batches.id", ondelete="SET NULL")
    )
    match_confidence = Column(Text)
    created_at = Column(Text, nullable=False, default=utc_now)
    updated_at = Column(Text, nullable=False, default=utc_now, onupdate=utc_now)


class SubmissionFile(Base):
    __tablename__ = "submission_files"
    __table_args__ = ({"sqlite_autoincrement": True},)
    id = Column(Integer, primary_key=True)
    submission_id = Column(
        Integer, ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False
    )
    original_filename = Column(Text, nullable=False)
    local_path = Column(Text, nullable=False)
    preprocessed_path = Column(Text)
    mime_type = Column(Text)
    file_size = Column(Integer)
    page_order = Column(Integer, server_default=text("0"))
    source_url = Column(Text)
    sha256 = Column(Text)
    created_at = Column(Text, nullable=False, default=utc_now)


class PhotoBatch(Base):
    __tablename__ = "photo_batches"
    __table_args__ = ({"sqlite_autoincrement": True},)
    id = Column(Integer, primary_key=True)
    course_id = Column(
        Integer, ForeignKey("courses.id", ondelete="CASCADE"), nullable=False
    )
    assignment_id = Column(Integer, ForeignKey("assignments.id", ondelete="SET NULL"))
    title = Column(Text, nullable=False)
    status = Column(Text, server_default="uploading")
    total_images = Column(Integer, server_default=text("0"))
    created_at = Column(Text, nullable=False, default=utc_now)
    updated_at = Column(Text, nullable=False, default=utc_now, onupdate=utc_now)


class AIGradeResult(Base):
    __tablename__ = "ai_grade_results"
    __table_args__ = ({"sqlite_autoincrement": True},)
    id = Column(Integer, primary_key=True)
    submission_id = Column(
        Integer, ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False
    )
    rubric_id = Column(Integer, ForeignKey("rubrics.id", ondelete="SET NULL"))
    provider_used = Column(Text, nullable=False)
    model_used = Column(Text, nullable=False)
    fallback_triggered = Column(Integer, server_default=text("0"))
    ocr_text = Column(Text)
    detected_student_name = Column(Text)
    detected_mssv = Column(Text)
    illegible_warnings_json = Column(Text)
    criteria_scores_json = Column(Text, nullable=False)
    raw_total = Column(REAL, nullable=False)
    rounded_total = Column(REAL, nullable=False)
    confidence = Column(REAL)
    feedback_vi = Column(Text)
    improvement_suggestions_json = Column(Text)
    input_tokens = Column(Integer, server_default=text("0"))
    output_tokens = Column(Integer, server_default=text("0"))
    latency_ms = Column(Integer, server_default=text("0"))
    is_override = Column(Integer, server_default=text("0"))
    override_note = Column(Text)
    created_at = Column(Text, nullable=False, default=utc_now)
    updated_at = Column(Text, nullable=False, default=utc_now, onupdate=utc_now)


class GradeSyncLog(Base):
    __tablename__ = "grade_sync_logs"
    __table_args__ = ({"sqlite_autoincrement": True},)
    id = Column(Integer, primary_key=True)
    assignment_id = Column(
        Integer, ForeignKey("assignments.id", ondelete="CASCADE"), nullable=False
    )
    submission_id = Column(
        Integer, ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False
    )
    student_id = Column(
        Integer, ForeignKey("students.id", ondelete="CASCADE"), nullable=False
    )
    previous_lms_grade = Column(REAL)
    pushed_grade = Column(REAL, nullable=False)
    pushed_feedback = Column(Text)
    method = Column(Text, nullable=False)
    status = Column(Text, nullable=False)
    error_message = Column(Text)
    pushed_at = Column(Text, nullable=False, default=utc_now)


class MobileUploadSession(Base):
    __tablename__ = "mobile_upload_sessions"
    __table_args__ = ({"sqlite_autoincrement": True},)
    id = Column(Integer, primary_key=True)
    photo_batch_id = Column(
        Integer, ForeignKey("photo_batches.id", ondelete="CASCADE"), nullable=False
    )
    token = Column(Text, nullable=False, unique=True, default=lambda: token_urlsafe(32))
    lan_url = Column(Text, nullable=False)
    is_active = Column(Integer, server_default=text("1"))
    expires_at = Column(Text, nullable=False, default=lambda: utc_now(2))
    upload_count = Column(Integer, server_default=text("0"))
    created_at = Column(Text, nullable=False, default=utc_now)
