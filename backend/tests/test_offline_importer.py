"""Unit & regression tests for offline Moodle importer (mock data only).

Covers codex-m2 review findings: B01, B02, H01, H02, H03, M01, M02, M03, L01.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from openpyxl import Workbook
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.db import Base, make_engine
from app.models import (
    AIGradeResult,
    Assignment,
    Course,
    Student,
    Submission,
    SubmissionFile,
)
from app.services.offline_importer import (
    import_offline_course_directory,
    normalize_name,
)


def _create_participants_xlsx(
    path: Path,
    rows: list[tuple[str, str, str, str, str]] | None = None,
) -> None:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["First name", "Last name", "Username", "Email address", "Groups"])
    data = rows or [
        ("Văn A", "Nguyễn", "2023a0001", "vana@example.edu.vn", "CNTT-A"),
        ("Thị B", "Trần", "2023a0002", "thib@example.edu.vn", "CNTT-A"),
        ("DOUANGKHAM", "SENGSOULIYA", "2023an001", "lao1@example.edu.vn", "CNTT-B"),
        ("ດວງຄຳ", "  ສົມຊາຍ  ", "2023an002", "lao2@example.edu.vn", "CNTT-B"),
    ]
    for row in data:
        ws.append(list(row))
    wb.save(path)


def _make_session(tmp_path: Path):
    db_dir = tmp_path / "db"
    db_dir.mkdir(parents=True, exist_ok=True)
    engine = make_engine(db_dir)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _create_junction(link_path: Path, target_path: Path) -> bool:
    """Create a directory junction on Windows (or symlink elsewhere) for H02 test."""
    if sys.platform == "win32":
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link_path), str(target_path)],
            check=False,
            capture_output=True,
            text=True,
        )
        return proc.returncode == 0
    try:
        os.symlink(target_path, link_path)
        return True
    except OSError:
        return False


def test_normalize_name_handles_nfc_and_spaces() -> None:
    nfd = "Nguy\u00ea\u0303n   Va\u0306n  A"
    assert normalize_name(nfd) == "nguyễn văn a"


def test_import_zip_with_file_onlinetext_mixed_lao_and_zip_slip(tmp_path: Path) -> None:
    course_dir = tmp_path / "DEMO-252"
    course_dir.mkdir()
    _create_participants_xlsx(course_dir / "courseid_999_participants.xlsx")

    zip_path = course_dir / "252_ICT0001-Bài tập 1-10001.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(
            "Nguyễn Văn A_501_assignsubmission_file/solution.txt",
            b"bai lam file",
        )
        zf.writestr(
            "Thị B Trần_502_assignsubmission_onlinetext/onlinetext.html",
            "<p>Trả lời trực tuyến của SV B</p>".encode(),
        )
        zf.writestr(
            "SENGSOULIYADOUANGKHAM_503_assignsubmission_file/report.txt",
            b"bao cao lao",
        )
        zf.writestr(
            "SENGSOULIYA DOUANGKHAM_503_assignsubmission_onlinetext/onlinetext.html",
            "<p>Ghi chú nộp bài</p>".encode(),
        )
        # L01: real Lao script mock name with extra spaces
        zf.writestr(
            "ສົມຊາຍ   ດວງຄຳ_504_assignsubmission_file/lao_answer.txt",
            "ຄຳຕອບພາສາລາວ".encode(),
        )
        zf.writestr(
            "Sinh Viên Lạ_999_assignsubmission_file/unknown.txt",
            b"unknown",
        )
        zf.writestr("../../evil_outside.txt", b"pwned")

    db = _make_session(tmp_path)
    cache_dir = tmp_path / "cache"
    result = import_offline_course_directory(db, course_dir, storage_dir=cache_dir)

    assert result.students_imported == 4
    assert result.assignments_imported == 1
    assert result.submissions_imported == 4
    assert result.file_submissions == 3
    assert result.onlinetext_submissions == 2
    assert not (tmp_path / "evil_outside.txt").exists()
    assert any("Sinh Viên Lạ" in w for w in result.unmatched_warnings)
    assert any("không an toàn" in w for w in result.unmatched_warnings)

    subs = {
        db.get(Student, s.student_id).mssv: s
        for s in db.execute(select(Submission)).scalars()
    }
    assert subs["2023a0001"].submission_type == "file"
    assert subs["2023a0002"].submission_type == "onlinetext"
    assert subs["2023an001"].submission_type == "mixed"
    assert subs["2023an002"].submission_type == "file"
    lao_student = db.execute(
        select(Student).where(Student.mssv == "2023an002")
    ).scalar_one()
    assert lao_student.full_name == "ສົມຊາຍ ດວງຄຳ"

    # Idempotency check
    import_offline_course_directory(db, course_dir, storage_dir=cache_dir)
    assert db.scalar(select(func.count(Course.id))) == 1
    assert db.scalar(select(func.count(Student.id))) == 4
    assert db.scalar(select(func.count(Assignment.id))) == 1
    assert db.scalar(select(func.count(Submission.id))) == 4
    assert db.scalar(select(func.count(SubmissionFile.id))) == 5


@pytest.mark.parametrize("reverse_order", [False, True])
def test_b01_duplicate_names_never_auto_assigned(tmp_path: Path, reverse_order: bool) -> None:
    rows = [
        ("Văn A", "Nguyễn", "2023a0001", "a1@example.edu.vn", "CNTT-A"),
        ("Văn A", "Nguyễn", "2023a0002", "a2@example.edu.vn", "CNTT-B"),
    ]
    if reverse_order:
        rows.reverse()

    course_dir = tmp_path / f"DUP-{reverse_order}"
    course_dir.mkdir()
    _create_participants_xlsx(course_dir / "participants.xlsx", rows=rows)

    zip_path = course_dir / "252_DUP-Bài 1-101.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(
            "Nguyễn Văn A_701_assignsubmission_file/ans.txt",
            b"ambiguous submission",
        )

    db = _make_session(tmp_path)
    result = import_offline_course_directory(db, course_dir, storage_dir=tmp_path / "cache")

    assert result.submissions_imported == 0
    assert db.scalar(select(func.count(Submission.id))) == 0
    assert any(
        "Trùng tên" in w and "2023a0001" in w and "2023a0002" in w
        for w in result.unmatched_warnings
    )


def test_b02_exact_duplicate_zip_names_and_m02_display_names(tmp_path: Path) -> None:
    """Exact codex-m1 reproduction: duplicate exact names + colliding sanitized names."""
    course_dir = tmp_path / "DUPZIP-252"
    course_dir.mkdir()
    _create_participants_xlsx(course_dir / "participants.xlsx")

    entries = [
        ("report.pdf", b"first"),
        ("report.pdf", b"last"),
        ("foo:bar.txt", b"a"),
        ("foo?bar.txt", b"a"),
        ("same.txt", b"dup"),
        ("same.txt", b"dup"),
    ]
    zip_path = course_dir / "252_COL-Bài tập-102.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        for name, content in entries:
            zf.writestr(f"Nguyễn Văn A_801_assignsubmission_file/{name}", content)

    db = _make_session(tmp_path)
    cache_dir = tmp_path / "cache"

    for _attempt in range(2):
        import_offline_course_directory(db, course_dir, storage_dir=cache_dir)
        files = list(
            db.execute(select(SubmissionFile).order_by(SubmissionFile.page_order)).scalars()
        )
        assert len(files) == len(entries)
        assert len({f.local_path.lower() for f in files}) == len(entries)
        for row, (expected_name, expected_bytes) in zip(files, entries, strict=True):
            assert row.original_filename == expected_name
            disk_bytes = Path(row.local_path).read_bytes()
            assert disk_bytes == expected_bytes
            assert hashlib.sha256(disk_bytes).hexdigest() == row.sha256


def test_b02_and_m02_collisions_case_reserved_and_long_filenames(tmp_path: Path) -> None:
    course_dir = tmp_path / "COLLISION-252"
    course_dir.mkdir()
    _create_participants_xlsx(course_dir / "participants.xlsx")

    long_stem = "very_long_filename_" * 10
    entries = {
        "Nguyễn Văn A_801_assignsubmission_file/a/report.pdf": b"PDF_A_CONTENT",
        "Nguyễn Văn A_801_assignsubmission_file/b/report.pdf": b"PDF_B_CONTENT",
        "Nguyễn Văn A_801_assignsubmission_file/Report.pdf": b"PDF_UPPER_CONTENT",
        "Nguyễn Văn A_801_assignsubmission_file/report.pdf": b"PDF_LOWER_CONTENT",
        "Nguyễn Văn A_801_assignsubmission_file/CON.txt": b"RESERVED_CON",
        "Nguyễn Văn A_801_assignsubmission_file/AUX.pdf": b"RESERVED_AUX",
        f"Nguyễn Văn A_801_assignsubmission_file/{long_stem}.txt": b"LONG_NAME",
        "Nguyễn Văn A_801_assignsubmission_file/trailing.txt.": b"TRAILING_DOT",
        "Nguyễn Văn A_801_assignsubmission_file/foo:bar.txt": b"COLON_NAME",
        "Nguyễn Văn A_801_assignsubmission_file/foo?bar.txt": b"QUESTION_NAME",
    }
    zip_path = course_dir / "252_COL-Bài tập-102.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)

    db = _make_session(tmp_path)
    cache_dir = tmp_path / "cache"
    import_offline_course_directory(db, course_dir, storage_dir=cache_dir)

    files = list(db.execute(select(SubmissionFile)).scalars())
    assert len(files) == len(entries)
    local_paths = {f.local_path.lower() for f in files}
    assert len(local_paths) == len(entries)
    for f in files:
        p = Path(f.local_path)
        assert p.is_file()
        assert len(p.name) <= 80
        assert _sha256_file(p) == f.sha256

    # Re-import and re-verify hashes remain intact
    import_offline_course_directory(db, course_dir, storage_dir=cache_dir)
    files_after = list(db.execute(select(SubmissionFile)).scalars())
    assert len(files_after) == len(entries)
    for f in files_after:
        assert _sha256_file(Path(f.local_path)) == f.sha256


def test_h01_content_change_invalidates_approved_but_keeps_history(tmp_path: Path) -> None:
    course_dir = tmp_path / "CHANGE-252"
    course_dir.mkdir()
    _create_participants_xlsx(course_dir / "participants.xlsx")
    zip_path = course_dir / "252_CHG-Bài 1-103.zip"

    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("Nguyễn Văn A_901_assignsubmission_file/v1.txt", b"version 1")
        zf.writestr(
            "Nguyễn Văn A_901_assignsubmission_onlinetext/onlinetext.html",
            b"<p>html v1</p>",
        )

    db = _make_session(tmp_path)
    cache_dir = tmp_path / "cache"
    import_offline_course_directory(db, course_dir, storage_dir=cache_dir)

    sub = db.execute(select(Submission)).scalar_one()
    assert sub.submission_type == "mixed"
    assert sub.onlinetext_html is not None
    sub.grade_status = "approved"
    sub.final_grade = 8.5
    sub.final_feedback = "Đạt yêu cầu v1"
    db.add(
        AIGradeResult(
            submission_id=sub.id,
            provider_used="gemini",
            model_used="gemini-2.5-flash",
            criteria_scores_json="[]",
            raw_total=8.5,
            rounded_total=8.5,
        )
    )
    db.commit()

    # Re-import unchanged -> approved grade MUST remain intact
    import_offline_course_directory(db, course_dir, storage_dir=cache_dir)
    db.refresh(sub)
    assert sub.grade_status == "approved"
    assert sub.final_grade == 8.5

    # Re-import changed (file replaced, HTML removed) -> reset approval, keep history
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("Nguyễn Văn A_901_assignsubmission_file/v2.txt", b"version 2")
    import_offline_course_directory(db, course_dir, storage_dir=cache_dir)
    db.refresh(sub)
    assert sub.submission_type == "file"
    assert sub.onlinetext_html is None
    assert sub.grade_status == "ungraded"
    assert sub.final_grade is None
    assert sub.final_feedback is None
    assert db.scalar(select(func.count(AIGradeResult.id))) == 1
    active_files = list(
        db.execute(select(SubmissionFile).where(SubmissionFile.submission_id == sub.id)).scalars()
    )
    assert [f.original_filename for f in active_files] == ["v2.txt"]


def test_h02_junction_escape_blocked(tmp_path: Path) -> None:
    outside = tmp_path / "outside_secret"
    outside.mkdir()
    secret_file = outside / "secret.txt"
    secret_file.write_text("TOP_SECRET", encoding="utf-8")

    course_dir = tmp_path / "JUNC-252"
    course_dir.mkdir()
    _create_participants_xlsx(course_dir / "participants.xlsx")
    sub_folder = course_dir / "Bài tập 1" / "Nguyễn Văn A_111_assignsubmission_file"
    sub_folder.mkdir(parents=True)
    (sub_folder / "safe.txt").write_text("safe", encoding="utf-8")

    link_path = sub_folder / "escape_dir"
    if not _create_junction(link_path, outside):
        pytest.skip("Environment cannot create junctions/symlinks")

    db = _make_session(tmp_path)
    result = import_offline_course_directory(db, course_dir, storage_dir=tmp_path / "cache")
    files = list(db.execute(select(SubmissionFile)).scalars())
    assert [f.original_filename for f in files] == ["safe.txt"]
    assert any("junction" in w or "liên kết" in w for w in result.unmatched_warnings)

    # Also test junction as cache_dir target (must raise)
    cache_link = tmp_path / "cache_link"
    if _create_junction(cache_link, outside):
        with pytest.raises(ValueError, match="junction|liên kết"):
            import_offline_course_directory(db, course_dir, storage_dir=cache_link)


def test_h03_same_shortname_different_dirs_not_merged(tmp_path: Path) -> None:
    dir1 = tmp_path / "SEM1-251"
    dir2 = tmp_path / "SEM2-252"
    for d, sem in ((dir1, "HK1 2025-2026"), (dir2, "HK2 2025-2026")):
        d.mkdir()
        _create_participants_xlsx(d / "participants.xlsx")
        with zipfile.ZipFile(d / "ICT0099-BT1-1.zip", "w") as zf:
            zf.writestr(
                "Nguyễn Văn A_123_assignsubmission_file/ans.txt",
                sem.encode(),
            )

    db = _make_session(tmp_path)
    r1 = import_offline_course_directory(
        db, dir1, course_shortname="ICT0099", semester="HK1 2025-2026", storage_dir=tmp_path / "c1"
    )
    r2 = import_offline_course_directory(
        db, dir2, course_shortname="ICT0099", semester="HK2 2025-2026", storage_dir=tmp_path / "c1"
    )
    assert r1.course_id != r2.course_id
    c1 = db.get(Course, r1.course_id)
    c2 = db.get(Course, r2.course_id)
    assert c1 is not None and c2 is not None
    assert c1.local_dir == str(dir1.resolve())
    assert c2.local_dir == str(dir2.resolve())

    # Re-importing dir1 reuses course 1
    r1_again = import_offline_course_directory(
        db, dir1, course_shortname="ICT0099", storage_dir=tmp_path / "c1"
    )
    assert r1_again.course_id == r1.course_id


def test_m01_zip_limits_enforced(tmp_path: Path) -> None:
    course_dir = tmp_path / "LIMIT-252"
    course_dir.mkdir()
    _create_participants_xlsx(course_dir / "participants.xlsx")
    zip_path = course_dir / "252_LIM-BT1-104.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("Nguyễn Văn A_201_assignsubmission_file/big1.txt", b"A" * 500)
        zf.writestr("Nguyễn Văn A_201_assignsubmission_file/big2.txt", b"B" * 500)

    db = _make_session(tmp_path)
    with pytest.raises(ValueError, match="số entry"):
        import_offline_course_directory(
            db, course_dir, storage_dir=tmp_path / "cache", max_zip_entries=1
        )
    with pytest.raises(ValueError, match="dung lượng"):
        import_offline_course_directory(
            db, course_dir, storage_dir=tmp_path / "cache", max_file_bytes=200
        )
    with pytest.raises(ValueError, match="Tổng dung lượng"):
        import_offline_course_directory(
            db, course_dir, storage_dir=tmp_path / "cache", max_file_bytes=600, max_total_bytes=800
        )


def test_m03_corrupted_zip_rolls_back_db_and_staging(tmp_path: Path) -> None:
    course_dir = tmp_path / "ATOMIC-252"
    course_dir.mkdir()
    _create_participants_xlsx(course_dir / "participants.xlsx")
    zip_path = course_dir / "252_ATO-BT1-105.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("Nguyễn Văn A_301_assignsubmission_file/good.txt", b"good v1")

    db = _make_session(tmp_path)
    cache_dir = tmp_path / "cache"
    import_offline_course_directory(db, course_dir, storage_dir=cache_dir)
    good_file = db.execute(select(SubmissionFile)).scalar_one()
    good_hash = good_file.sha256

    # Replace zip with one valid entry + one corrupted CRC entry
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("Nguyễn Văn A_301_assignsubmission_file/new_first.txt", b"partial")
        zf.writestr("Nguyễn Văn A_301_assignsubmission_file/corrupt.txt", b"hello world")
    raw = bytearray(zip_path.read_bytes())
    # Flip bytes inside the second entry's compressed payload/CRC to force BadZipFile
    crc_idx = raw.rfind(b"corrupt.txt")
    assert crc_idx > 0
    raw[crc_idx - 10] ^= 0xFF
    zip_path.write_bytes(bytes(raw))

    with pytest.raises((zipfile.BadZipFile, ValueError)):
        import_offline_course_directory(db, course_dir, storage_dir=cache_dir)

    # Prior good record & file hash remain intact, no staging dirs left
    db.expire_all()
    files_after = list(db.execute(select(SubmissionFile)).scalars())
    assert [f.original_filename for f in files_after] == ["good.txt"]
    assert _sha256_file(Path(files_after[0].local_path)) == good_hash
    assert not list(cache_dir.glob(".staging_*"))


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
