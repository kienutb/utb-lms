"""Unit and router tests for T17 UTB 3-sheet Excel exporter (mock data only)."""

from __future__ import annotations

import io
from decimal import Decimal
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
    _finite_decimal,
    _resolve_submission_scores,
    _scale_to_ten,
    _tbdqt_excel_formula,
    _validate_weights,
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
        max_grade=0.0,  # Moodle scale edge case (excluded from averages/TBDQT)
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
    formula_i8 = str(ws_dtp["I8"].value)
    assert formula_i8.startswith("=IF((IF(ISNUMBER(E8),0.1,0)+")
    assert '<=0,"",ROUND(' in formula_i8
    assert "nháp AI" in (ws_dtp["J8"].value or "")

    # SV2 row (row 9): scale 1.0/0 excluded from homework avg (keeps 6.5, not 3.75)
    assert ws_dtp["B9"].value == "2023a0002"
    assert ws_dtp["F9"].value == 6.5
    assert "scale" in (ws_dtp["J9"].value or "")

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

    # All sheet: shows AI draft score 7.5 with amber fill and raw scale score 1.0
    ws_all = wb["All"]
    assert ws_all["G8"].value == 7.5
    assert ws_all["G8"].fill.fgColor.rgb.endswith("FEF3C7")
    assert ws_all["E8"].fill.fgColor.rgb.endswith("DBEAFE")  # approved
    assert ws_all["F8"].fill.fgColor.rgb.endswith("DCFCE7")  # synced
    assert ws_all["H9"].value == 1.0
    assert "scale" in (ws_all["H7"].value or "")


def test_h01_moodle_scales_and_out_of_range_scores_excluded(db_session: Session):
    course = Course(shortname="252_SCALE", fullname="Lớp kiểm tra scale", source="lms")
    db_session.add(course)
    db_session.flush()

    sv = Student(
        course_id=course.id,
        mssv="2023a0101",
        full_name="Nguyễn Văn B",
        normalized_name="nguyen van b",
    )
    a_ok = Assignment(
        course_id=course.id,
        section_number=1,
        title="BT chuẩn",
        max_grade=10.0,
        category="homework",
        source="lms",
    )
    a_zero = Assignment(
        course_id=course.id,
        section_number=2,
        title="Scale 0",
        max_grade=0.0,
        category="homework",
        source="lms",
    )
    a_neg = Assignment(
        course_id=course.id,
        section_number=3,
        title="Scale -2",
        max_grade=-2.0,
        category="homework",
        source="lms",
    )
    a_high = Assignment(
        course_id=course.id,
        section_number=4,
        title="Ngoài thang cao",
        max_grade=10.0,
        category="homework",
        source="lms",
    )
    a_low = Assignment(
        course_id=course.id,
        section_number=5,
        title="Ngoài thang âm",
        max_grade=10.0,
        category="homework",
        source="lms",
    )
    db_session.add_all([sv, a_ok, a_zero, a_neg, a_high, a_low])
    db_session.flush()

    db_session.add_all(
        [
            Submission(
                assignment_id=a_ok.id,
                student_id=sv.id,
                submission_type="file",
                status="submitted",
                final_grade=6.5,
                grade_status="approved",
            ),
            Submission(
                assignment_id=a_zero.id,
                student_id=sv.id,
                submission_type="file",
                status="submitted",
                final_grade=1.0,
                grade_status="approved",
            ),
            Submission(
                assignment_id=a_neg.id,
                student_id=sv.id,
                submission_type="file",
                status="submitted",
                final_grade=25.0,
                grade_status="approved",
            ),
            Submission(
                assignment_id=a_high.id,
                student_id=sv.id,
                submission_type="file",
                status="submitted",
                final_grade=12.0,
                grade_status="approved",
            ),
            Submission(
                assignment_id=a_low.id,
                student_id=sv.id,
                submission_type="file",
                status="submitted",
                final_grade=-1.0,
                grade_status="approved",
            ),
        ]
    )
    db_session.commit()

    data = build_gradebook_data(db_session, course.id)
    row = data.rows[0]
    assert row["homework"] == 6.5
    assert row["tbdqt"] is not None and row["tbdqt"] <= 10.0
    assert row["scores"][str(a_zero.id)] == 1.0
    assert row["scores"][str(a_neg.id)] == 25.0
    assert "scale" in row["note"]
    assert "ngoài thang" in row["note"]

    xlsx_bytes, _ = export_utb_excel_bytes(db_session, course.id)
    wb = load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
    assert wb["DTP"]["F8"].value == 6.5
    assert wb["All"]["F8"].value == 1.0
    assert wb["All"]["G8"].value == 25.0
    assert "scale" in (wb["All"]["F7"].value or "")
    assert "scale" in (wb["All"]["G7"].value or "")

    # Direct helper checks for non-finite values (SQLite coerces NaN to NULL)
    assert _finite_decimal(float("nan")) is None
    assert _finite_decimal(float("inf")) is None
    assert _finite_decimal(float("-inf")) is None
    assert _finite_decimal(True) is None
    assert _scale_to_ten(Decimal(5), float("nan")) == (None, "unscaled")
    assert _scale_to_ten(Decimal(5), float("inf")) == (None, "unscaled")
    assert _scale_to_ten(Decimal(5), None) == (None, "unscaled")
    assert _scale_to_ten(Decimal(11), 10) == (None, "out_of_range")
    assert _scale_to_ten(Decimal("-0.5"), 10) == (None, "out_of_range")


def test_h02_human_in_the_loop_blocks_ai_draft_even_with_query_param(
    db_session: Session, seeded_course: Course
):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)

        for suffix in ("", "?include_ai_draft_in_dtp=true"):
            gb = client.get(f"/api/v1/courses/{seeded_course.id}/gradebook{suffix}")
            assert gb.status_code == 200
            sv1 = gb.json()["data"]["rows"][0]
            assert sv1["midterm"] is None
            # (0.1*7.5 + 0.2*8 + 0.2*9) / (0.1 + 0.2 + 0.2) = 4.15 / 0.5 = 8.3
            assert sv1["tbdqt"] == 8.3
            assert "Có bài nháp AI chưa duyệt" in sv1["note"]

            res = client.get(
                f"/api/v1/courses/{seeded_course.id}/export-utb-excel{suffix}"
            )
            assert res.status_code == 200
            wb = load_workbook(io.BytesIO(res.content), data_only=False)
            assert wb["DTP"]["H8"].value is None
            assert "Có bài nháp AI chưa duyệt" in (wb["DTP"]["J8"].value or "")
            assert wb["All"]["G8"].value == 7.5
            assert wb["All"]["G8"].fill.fgColor.rgb.endswith("FEF3C7")
    finally:
        app.dependency_overrides.clear()


def test_h03_stale_ai_result_after_reset_and_unapproved_final_vs_lms(
    db_session: Session,
):
    course = Course(shortname="252_H03", fullname="Lớp kiểm tra reset", source="lms")
    db_session.add(course)
    db_session.flush()

    sv_a = Student(course_id=course.id, mssv="2023a0201", full_name="SV A", normalized_name="sv a")
    sv_b = Student(course_id=course.id, mssv="2023a0202", full_name="SV B", normalized_name="sv b")
    sv_c = Student(course_id=course.id, mssv="2023a0203", full_name="SV C", normalized_name="sv c")
    sv_d = Student(course_id=course.id, mssv="2023a0204", full_name="SV D", normalized_name="sv d")
    assign = Assignment(
        course_id=course.id,
        section_number=1,
        title="BT H03",
        max_grade=10.0,
        category="homework",
        source="lms",
    )
    db_session.add_all([sv_a, sv_b, sv_c, sv_d, assign])
    db_session.flush()

    # Case A: reset to ungraded by T06, stale AIGradeResult still exists
    sub_a = Submission(
        assignment_id=assign.id,
        student_id=sv_a.id,
        submission_type="file",
        status="submitted",
        final_grade=None,
        lms_current_grade=None,
        grade_status="ungraded",
    )
    # Case B: ai_draft with final_grade=9 and valid lms_current_grade=6
    sub_b = Submission(
        assignment_id=assign.id,
        student_id=sv_b.id,
        submission_type="file",
        status="submitted",
        final_grade=9.0,
        lms_current_grade=6.0,
        grade_status="ai_draft",
    )
    # Case C: ungraded with leftover final_grade=9 and valid lms_current_grade=6
    sub_c = Submission(
        assignment_id=assign.id,
        student_id=sv_c.id,
        submission_type="file",
        status="submitted",
        final_grade=9.0,
        lms_current_grade=6.0,
        grade_status="ungraded",
    )
    # Case D: older approved attempt superseded by newer ungraded attempt with stale AI
    sub_d0 = Submission(
        assignment_id=assign.id,
        student_id=sv_d.id,
        attempt_number=0,
        submission_type="file",
        status="submitted",
        final_grade=4.0,
        grade_status="approved",
    )
    sub_d1 = Submission(
        assignment_id=assign.id,
        student_id=sv_d.id,
        attempt_number=1,
        submission_type="file",
        status="submitted",
        final_grade=None,
        lms_current_grade=None,
        grade_status="ungraded",
    )
    db_session.add_all([sub_a, sub_b, sub_c, sub_d0, sub_d1])
    db_session.flush()

    db_session.add_all(
        [
            AIGradeResult(
                submission_id=sub_a.id,
                provider_used="gemini",
                model_used="gemini-2.5-flash",
                criteria_scores_json="[]",
                raw_total=7.5,
                rounded_total=7.5,
            ),
            AIGradeResult(
                submission_id=sub_d1.id,
                provider_used="gemini",
                model_used="gemini-2.5-flash",
                criteria_scores_json="[]",
                raw_total=8.5,
                rounded_total=8.5,
            ),
        ]
    )
    db_session.commit()

    data = build_gradebook_data(db_session, course.id)
    by_mssv = {r["student"]["mssv"]: r for r in data.rows}
    key = str(assign.id)

    # Case A
    assert by_mssv["2023a0201"]["scores"][key] is None
    assert by_mssv["2023a0201"]["official_scores"][key] is None
    assert by_mssv["2023a0201"]["homework"] is None
    assert "nháp AI" not in by_mssv["2023a0201"]["note"]

    # Case B: draft displays 9.0, official keeps LMS 6.0
    assert by_mssv["2023a0202"]["scores"][key] == 9.0
    assert by_mssv["2023a0202"]["official_scores"][key] == 6.0
    assert by_mssv["2023a0202"]["homework"] == 6.0
    assert "nháp AI" in by_mssv["2023a0202"]["note"]

    # Case C: unapproved final_grade does not mask LMS 6.0
    assert by_mssv["2023a0203"]["scores"][key] == 6.0
    assert by_mssv["2023a0203"]["official_scores"][key] == 6.0
    assert by_mssv["2023a0203"]["homework"] == 6.0
    assert "nháp AI" not in by_mssv["2023a0203"]["note"]

    # Case D: latest ungraded attempt wins without leaking stale AI 8.5 or old 4.0
    assert by_mssv["2023a0204"]["scores"][key] is None
    assert by_mssv["2023a0204"]["official_scores"][key] is None
    assert by_mssv["2023a0204"]["homework"] is None

    # Direct helper check with non-finite final_grade falling back to LMS
    sub_nf = Submission(
        final_grade=float("nan"),
        lms_current_grade=6.25,
        grade_status="approved",
    )
    disp, off, status, is_draft = _resolve_submission_scores(sub_nf, None)
    assert disp == Decimal("6.25") and off == Decimal("6.25")
    assert status == "approved" and is_draft is False


def test_m01_decimal_round_half_up_matches_excel_round(db_session: Session):
    course = Course(shortname="252_M01", fullname="Lớp kiểm tra làm tròn", source="lms")
    db_session.add(course)
    db_session.flush()

    sv = Student(
        course_id=course.id,
        mssv="2023a0301",
        full_name="Nguyễn Văn C",
        normalized_name="nguyen van c",
    )
    a_cc = Assignment(
        course_id=course.id, section_number=1, title="CC", max_grade=10.0, category="attendance", source="lms"
    )
    a_hw = Assignment(
        course_id=course.id, section_number=2, title="BT", max_grade=10.0, category="homework", source="lms"
    )
    a_grp = Assignment(
        course_id=course.id, section_number=3, title="BTN", max_grade=10.0, category="group", source="lms"
    )
    a_mid = Assignment(
        course_id=course.id, section_number=4, title="GK", max_grade=10.0, category="midterm", source="lms"
    )
    db_session.add_all([sv, a_cc, a_hw, a_grp, a_mid])
    db_session.flush()

    for assign, score in ((a_cc, 7.50), (a_hw, 8.00), (a_grp, 9.00), (a_mid, 7.13)):
        db_session.add(
            Submission(
                assignment_id=assign.id,
                student_id=sv.id,
                submission_type="file",
                status="submitted",
                final_grade=score,
                grade_status="approved",
            )
        )
    db_session.commit()

    # Exact weighted sum: 7.50*0.1 + 8.00*0.2 + 9.00*0.2 + 7.13*0.5 = 7.715 -> 7.72 (ROUND_HALF_UP)
    data = build_gradebook_data(db_session, course.id)
    assert data.rows[0]["tbdqt"] == 7.72

    xlsx_bytes, _ = export_utb_excel_bytes(db_session, course.id)
    wb = load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
    assert wb["All"]["M8"].value == 7.72
    assert "ROUND(" in str(wb["DTP"]["I8"].value)


def test_m02_partial_weights_no_div_zero_and_weight_validation(db_session: Session):
    course = Course(shortname="252_M02", fullname="Lớp kiểm tra trọng số", source="lms")
    db_session.add(course)
    db_session.flush()

    sv = Student(
        course_id=course.id,
        mssv="2023a0401",
        full_name="Nguyễn Văn D",
        normalized_name="nguyen van d",
    )
    a_hw = Assignment(
        course_id=course.id,
        section_number=1,
        title="BT",
        max_grade=10.0,
        category="homework",
        source="lms",
    )
    db_session.add_all([sv, a_hw])
    db_session.flush()
    db_session.add(
        Submission(
            assignment_id=a_hw.id,
            student_id=sv.id,
            submission_type="file",
            status="submitted",
            final_grade=8.0,
            grade_status="approved",
        )
    )
    db_session.commit()

    # Only midterm has weight; student only has homework -> tbdqt is None & Excel avoids #DIV/0!
    partial = {"midterm": 1.0}
    data = build_gradebook_data(db_session, course.id, weights=partial)
    assert data.rows[0]["homework"] == 8.0
    assert data.rows[0]["midterm"] is None
    assert data.rows[0]["tbdqt"] is None

    xlsx_bytes, _ = export_utb_excel_bytes(db_session, course.id, weights=partial)
    wb = load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
    expected_formula = (
        '=IF((IF(ISNUMBER(H8),1,0))<=0,"",'
        'ROUND((IF(ISNUMBER(H8),H8*1,0))/(IF(ISNUMBER(H8),1,0)),2))'
    )
    assert wb["DTP"]["I8"].value == expected_formula
    assert _tbdqt_excel_formula(8, _validate_weights(partial)) == expected_formula

    for bad_weights in (
        {"midterm": -0.5},
        {"midterm": float("nan")},
        {"midterm": float("inf")},
        {"midterm": 0},
        {"attendance": 0.0, "homework": 0.0},
        {"unknown": 1.0},
        {"midterm": True},
    ):
        with pytest.raises(ValueError):
            _validate_weights(bad_weights)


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
