"""Unit tests for offline Moodle importer using synthetic mock data only."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from openpyxl import Workbook
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.db import Base, make_engine
from app.models import Assignment, Course, Student, Submission, SubmissionFile
from app.services.offline_importer import (
    import_offline_course_directory,
    normalize_name,
)


def _create_participants_xlsx(path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["First name", "Last name", "Username", "Email address", "Groups"])
    ws.append(["Văn A", "Nguyễn", "2023a0001", "vana@example.edu.vn", "CNTT-A"])
    ws.append(["Thị B", "Trần", "2023a0002", "thib@example.edu.vn", "CNTT-A"])
    ws.append(["DOUANGKHAM", "SENGSOULIYA", "2023an001", "lao1@example.edu.vn", "CNTT-B"])
    wb.save(path)


def _make_session(tmp_path: Path):
    engine = make_engine(tmp_path / "db")
    (tmp_path / "db").mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_normalize_name_handles_nfc_and_spaces() -> None:
    nfd = "Nguy\u00ea\u0303n   Va\u0306n  A"
    assert normalize_name(nfd) == "nguyễn văn a"


def test_import_zip_with_file_onlinetext_mixed_and_zip_slip(tmp_path: Path) -> None:
    course_dir = tmp_path / "DEMO-252"
    course_dir.mkdir()
    _create_participants_xlsx(course_dir / "courseid_999_participants.xlsx")

    zip_path = course_dir / "252_ICT0001-Bài tập 1-10001.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        # Normal "Last First" Vietnamese file submission
        zf.writestr(
            "Nguyễn Văn A_501_assignsubmission_file/solution.txt",
            b"bai lam file",
        )
        # Reversed "First Last" Vietnamese onlinetext submission
        zf.writestr(
            "Thị B Trần_502_assignsubmission_onlinetext/onlinetext.html",
            "<p>Trả lời trực tuyến của SV B</p>".encode(),
        )
        # Mixed submission + space-stripped Lao name match
        zf.writestr(
            "SENGSOULIYADOUANGKHAM_503_assignsubmission_file/report.txt",
            b"bao cao lao",
        )
        zf.writestr(
            "SENGSOULIYA DOUANGKHAM_503_assignsubmission_onlinetext/onlinetext.html",
            "<p>Ghi chú nộp bài</p>".encode(),
        )
        # Unmatched student
        zf.writestr(
            "Sinh Viên Lạ_999_assignsubmission_file/unknown.txt",
            b"unknown",
        )
        # Malicious zip-slip path (must be skipped safely)
        zf.writestr(
            "../../evil_outside.txt",
            b"pwned",
        )

    db = _make_session(tmp_path)
    cache_dir = tmp_path / "cache"
    result = import_offline_course_directory(db, course_dir, storage_dir=cache_dir)

    assert result.students_imported == 3
    assert result.assignments_imported == 1
    assert result.submissions_imported == 3
    assert result.file_submissions == 2  # SV A + Lao SV
    assert result.onlinetext_submissions == 2  # SV B + Lao SV
    assert not (tmp_path / "evil_outside.txt").exists()
    assert any("Sinh Viên Lạ" in w for w in result.unmatched_warnings)
    assert any("không an toàn" in w for w in result.unmatched_warnings)

    subs = {
        db.get(Student, s.student_id).mssv: s
        for s in db.execute(select(Submission)).scalars()
    }
    assert subs["2023a0001"].submission_type == "file"
    assert subs["2023a0002"].submission_type == "onlinetext"
    assert "Trả lời trực tuyến" in (subs["2023a0002"].onlinetext_html or "")
    assert subs["2023an001"].submission_type == "mixed"
    assert "Ghi chú nộp bài" in (subs["2023an001"].onlinetext_html or "")

    # Verify idempotency (re-import does not duplicate rows)
    import_offline_course_directory(db, course_dir, storage_dir=cache_dir)
    assert db.scalar(select(func.count(Course.id))) == 1
    assert db.scalar(select(func.count(Student.id))) == 3
    assert db.scalar(select(func.count(Assignment.id))) == 1
    assert db.scalar(select(func.count(Submission.id))) == 3
    assert db.scalar(select(func.count(SubmissionFile.id))) == 4


def test_import_extracted_directory_supports_file_and_onlinetext(tmp_path: Path) -> None:
    course_dir = tmp_path / "EXTRACTED-252"
    course_dir.mkdir()
    _create_participants_xlsx(course_dir / "participants.xlsx")

    assign_dir = course_dir / "Bài tập 2"
    file_dir = assign_dir / "Nguyễn Văn A_601_assignsubmission_file"
    file_dir.mkdir(parents=True)
    (file_dir / "baitap2.asm").write_text("MOV AX, BX\n", encoding="utf-8")

    text_dir = assign_dir / "Trần Thị B_602_assignsubmission_onlinetext"
    text_dir.mkdir(parents=True)
    (text_dir / "onlinetext.html").write_text("<p>Đáp án câu 2</p>", encoding="utf-8")

    db = _make_session(tmp_path)
    cache_dir = tmp_path / "cache"
    result = import_offline_course_directory(
        db,
        course_dir,
        course_shortname="252_TEST_01",
        course_fullname="Môn Test Offline",
        semester="HK2 2025-2026",
        storage_dir=cache_dir,
    )

    assert result.course_name == "Môn Test Offline"
    assert result.assignments_imported == 1
    assert result.submissions_imported == 2
    assert result.file_submissions == 1
    assert result.onlinetext_submissions == 1
    assert result.unmatched_warnings == []

    files = list(db.execute(select(SubmissionFile)).scalars())
    assert len(files) == 2
    for f in files:
        assert Path(f.local_path).is_file()
        assert f.sha256 is not None and len(f.sha256) == 64


def test_import_errors_for_missing_dir_or_columns(tmp_path: Path) -> None:
    db = _make_session(tmp_path)
    with pytest.raises(FileNotFoundError):
        import_offline_course_directory(db, tmp_path / "does-not-exist")

    bad_dir = tmp_path / "BAD"
    bad_dir.mkdir()
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["Name Only"])
    ws.append(["Alice"])
    wb.save(bad_dir / "participants.xlsx")

    with pytest.raises(ValueError, match="cột bắt buộc"):
        import_offline_course_directory(db, bad_dir)
