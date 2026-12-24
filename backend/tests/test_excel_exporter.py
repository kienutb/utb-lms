"""Unit and router tests for T17 UTB 3-sheet Excel exporter (mock data only)."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db import Base, get_db
from app.main import app
from app.models import AIGradeResult, Assignment, Course, Student, Submission
from app.services.excel_exporter import (
    AUTHOR_NAME,
    DTP_HEADERS,
    SHEET_NAMES,
    build_gradebook_data,
    export_utb_excel_bytes,
    safe_download_filename,
    sanitize_excel_text,
)


@pytest.fixture
def db_session(tmp_path: Path):
    db_file = tmp_path / "test_export.sqlite"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_local()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def seeded_course(db_session: Session) -> Course:
    course = Course(
        moodle_course_id=9901,
        shortname="252_MOCK_01",
        fullname="Học phần Giả lập - K65",
        semester="Học kỳ 2 năm học 2025-2026",
        source="lms",
    )
    db_session.add(course)
    db_session.flush()

    sv1 = Student(
        course_id=course.id,
        mssv="2023a0001",
        full_name="Nguyễn Văn A",
        normalized_name="nguyen van a",
        class_group="K65 CNTT A",
    )
    sv2 = Student(
        course_id=course.id,
        mssv="2023a0002",
        full_name="Bounmy Kham",
        normalized_name="bounmy kham",
        class_group="K65 CNTT B",
    )
    # Formula-injection test student
    sv3 = Student(
        course_id=course.id,
        mssv="2023a0003",
        full_name="=SUM(1,2)",
        normalized_name="sum 1 2",
        class_group="+cmd|'/c calc'!A0",
    )
    db_session.add_all([sv1, sv2, sv3])
    db_session.flush()

    a_hw = Assignment(
        course_id=course.id,
        section_number=1,
        title="Bài tập 1",
        max_grade=10.0,
        category="homework",
        source="lms",
    )
    a_grp = Assignment(
        course_id=course.id,
        section_number=2,
        title="Bài tập nhóm",
        max_grade=20.0,  # should normalize to /10
        category="group",
        source="lms",
    )
    a_mid = Assignment(
        course_id=course.id,
        section_number=3,
        title="Kiểm tra giữa kỳ",
        max_grade=10.0,
        category="essay_photo",  # contributes to GIỮA KỲ 1
        source="photo_local",
    )
    a_scale = Assignment(
        course_id=course.id,
        section_number=4,
        title="Đánh giá scale",
        max_grade=0.0,  # Moodle scale edge case (no divide by zero)
        category="homework",
        source="lms",
    )
    db_session.add_all([a_hw, a_grp, a_mid, a_scale])
    db_session.flush()

    # SV1: older attempt superseded by newer approved attempt
    db_session.add(
        Submission(
            assignment_id=a_hw.id,
            student_id=sv1.id,
            attempt_number=0,
            submission_type="file",
            status="submitted",
            final_grade=4.0,
            grade_status="approved",
        )
    )
    db_session.add(
        Submission(
            assignment_id=a_hw.id,
            student_id=sv1.id,
            attempt_number=1,
            submission_type="file",
            status="submitted",
            final_grade=8.0,
            grade_status="approved",
        )
    )
    db_session.add(
        Submission(
            assignment_id=a_grp.id,
            student_id=sv1.id,
            submission_type="file",
            status="late",
            final_grade=18.0,  # 18/20 => 9.0/10
            grade_status="synced",
        )
    )
    sub_sv1_mid = Submission(
        assignment_id=a_mid.id,
        student_id=sv1.id,
        submission_type="photo_essay",
        status="submitted",
        grade_status="ai_draft",
    )
    db_session.add(sub_sv1_mid)
    db_session.flush()
    db_session.add(
        AIGradeResult(
            submission_id=sub_sv1_mid.id,
            provider_used="gemini",
            model_used="gemini-2.5-flash",
            criteria_scores_json="[]",
            raw_total=7.5,
            rounded_total=7.5,
        )
    )

    # SV2: LMS grade + unscaled assignment + draft (not counted in DD)
    db_session.add(
        Submission(
            assignment_id=a_hw.id,
            student_id=sv2.id,
            submission_type="onlinetext",
            status="submitted",
            lms_current_grade=6.5,
            grade_status="synced",
        )
    )
    db_session.add(
        Submission(
            assignment_id=a_grp.id,
            student_id=sv2.id,
            submission_type="file",
            status="draft",  # draft should count as 0 in DD
            grade_status="ungraded",
        )
    )
    db_session.add(
        Submission(
            assignment_id=a_scale.id,
            student_id=sv2.id,
            submission_type="file",
            status="submitted",
            final_grade=1.0,
            grade_status="approved",
        )
    )

    db_session.commit()
    return course


def test_sanitize_and_safe_filename():
    assert sanitize_excel_text("=SUM(A1:A2)") == "'=SUM(A1:A2)"
    assert sanitize_excel_text("+1+2") == "'+1+2"
    assert sanitize_excel_text("-cmd") == "'-cmd"
    assert sanitize_excel_text("@evil") == "'@evil"
    assert sanitize_excel_text("  =1+1") == "'  =1+1"
    assert sanitize_excel_text("\tcmd") == "'\tcmd"
    assert sanitize_excel_text("\rcmd") == "'\rcmd"
    assert sanitize_excel_text("Nguyễn\x00 Văn A") == "Nguyễn Văn A"
    assert sanitize_excel_text(None) == ""

    ascii_name, utf8_name = safe_download_filename("../Lớp/CNTT:2026\r\n")
    assert "/" not in ascii_name and "\\" not in ascii_name and "\r" not in ascii_name
    assert ascii_name.endswith(".xlsx")
    assert utf8_name.endswith(".xlsx")


def test_export_three_sheets_headers_metadata_and_formulas(
    db_session: Session, seeded_course: Course
):
    xlsx_bytes, shortname = export_utb_excel_bytes(db_session, seeded_course.id)
    assert shortname == "252_MOCK_01"

    wb = load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
    assert tuple(wb.sheetnames) == SHEET_NAMES
    assert wb.properties.creator == AUTHOR_NAME
    assert wb.properties.lastModifiedBy == AUTHOR_NAME

    ws_dtp = wb["DTP"]
    assert ws_dtp["A1"].value == "BỘ GIÁO DỤC VÀ ĐÀO TẠO"
    assert ws_dtp["A2"].value == "TRƯỜNG ĐẠI HỌC TÂY BẮC"
    assert ws_dtp["A4"].value == "BẢNG ĐIỂM KIỂM TRA GIỮA KỲ VÀ BÀI TẬP"
    headers = tuple(ws_dtp.cell(7, i).value for i in range(1, 11))
    assert headers == DTP_HEADERS

    # SV1 row (row 8): attendance 3/4=7.5, homework=8.0, group=18/20=9.0, midterm excluded (ai_draft)
    assert ws_dtp["B8"].value == "2023a0001"
    assert ws_dtp["E8"].value == 7.5
    assert ws_dtp["F8"].value == 8.0
    assert ws_dtp["G8"].value == 9.0
    assert ws_dtp["H8"].value is None
    assert str(ws_dtp["I8"].value).startswith("=IF(COUNT(E8:H8)=0")
    assert "nháp AI" in (ws_dtp["J8"].value or "")

    # SV2 row (row 9): unscaled assignment flagged cleanly without ZeroDivisionError
    assert ws_dtp["B9"].value == "2023a0002"
    assert "chưa chuẩn thang 10" in (ws_dtp["J9"].value or "")

    # SV3 row (row 10): formula injection neutralized
    assert ws_dtp["C10"].value == "'=SUM(1,2)"
    assert ws_dtp["D10"].value == "'+cmd|'/c calc'!A0"

    # DD sheet: 0/1 flags + SUM/ratio/CC formulas
    ws_dd = wb["DD"]
    assert ws_dd["E8"].value == 1  # SV1 hw submitted
    assert ws_dd["F8"].value == 1  # SV1 group late
    assert ws_dd["G8"].value == 1  # SV1 midterm photo submitted
    assert ws_dd["H8"].value == 0  # SV1 scale missing
    assert ws_dd["F9"].value == 0  # SV2 group draft => 0
    assert str(ws_dd["I8"].value) == "=SUM(E8:H8)"
    assert str(ws_dd["J8"].value) == "=ROUND(I8/4*100,1)"
    assert str(ws_dd["K8"].value) == "=ROUND(I8/4*10,2)"

    # All sheet: shows AI draft score 7.5 with amber fill
    ws_all = wb["All"]
    assert ws_all["G8"].value == 7.5
    assert ws_all["G8"].fill.fgColor.rgb.endswith("FEF3C7")
    assert ws_all["E8"].fill.fgColor.rgb.endswith("DBEAFE")  # approved
    assert ws_all["F8"].fill.fgColor.rgb.endswith("DCFCE7")  # synced


def test_include_ai_draft_in_dtp_opt_in(db_session: Session, seeded_course: Course):
    data_default = build_gradebook_data(db_session, seeded_course.id)
    sv1_default = data_default.rows[0]
    assert sv1_default["midterm"] is None
    # (0.1*7.5 + 0.2*8 + 0.2*9) / (0.1 + 0.2 + 0.2) = 4.15 / 0.5 = 8.3
    assert sv1_default["tbdqt"] == 8.3
    assert "nháp AI" in sv1_default["note"]

    data_with_draft = build_gradebook_data(
        db_session, seeded_course.id, include_ai_draft_in_dtp=True
    )
    sv1_draft = data_with_draft.rows[0]
    assert sv1_draft["midterm"] == 7.5
    assert sv1_draft["note"] == ""
    # 0.1*7.5 + 0.2*8 + 0.2*9 + 0.5*7.5 = 0.75 + 1.6 + 1.8 + 3.75 = 7.9
    assert sv1_draft["tbdqt"] == 7.9


def test_empty_course_exports_cleanly(db_session: Session):
    empty = Course(
        shortname="252_EMPTY",
        fullname="Lớp trống",
        source="offline",
    )
    db_session.add(empty)
    db_session.commit()

    xlsx_bytes, _ = export_utb_excel_bytes(db_session, empty.id)
    wb = load_workbook(io.BytesIO(xlsx_bytes))
    assert tuple(wb.sheetnames) == SHEET_NAMES
    assert wb.properties.creator == AUTHOR_NAME
    assert wb.properties.lastModifiedBy == AUTHOR_NAME


def test_export_router_endpoints(db_session: Session, seeded_course: Course):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)

        missing = client.get("/api/v1/courses/99999/gradebook")
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "NOT_FOUND"

        gb = client.get(f"/api/v1/courses/{seeded_course.id}/gradebook")
        assert gb.status_code == 200
        body = gb.json()
        assert body["ok"] is True
        assert body["data"]["course"]["shortname"] == "252_MOCK_01"
        assert len(body["data"]["assignments"]) == 4
        assert len(body["data"]["rows"]) == 3
        assert body["data"]["rows"][0]["student"]["mssv"] == "2023a0001"

        res = client.get(f"/api/v1/courses/{seeded_course.id}/export-utb-excel")
        assert res.status_code == 200
        assert res.headers["x-content-type-options"] == "nosniff"
        assert "attachment;" in res.headers["content-disposition"]
        assert (
            res.headers["content-type"]
            == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        wb = load_workbook(io.BytesIO(res.content))
        assert tuple(wb.sheetnames) == SHEET_NAMES
        assert wb.properties.creator == AUTHOR_NAME
        assert wb.properties.lastModifiedBy == AUTHOR_NAME
    finally:
        app.dependency_overrides.clear()
