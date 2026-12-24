"""Offline Moodle assignment importer (supports file + onlinetext submissions).

Replaces the legacy offline script logic without importing or modifying it.
Reads a participants `.xlsx` file plus Moodle `.zip` archives or extracted
directories, normalizes Vietnamese/Lao names using Unicode NFC, caches
submission files safely under `data_dir/submissions`, and persists rows to SQLite.
"""

from __future__ import annotations

import hashlib
import mimetypes
import re
import shutil
import unicodedata
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Literal

from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Assignment, Course, Student, Submission, SubmissionFile

SubmissionKind = Literal["file", "onlinetext"]

REQUIRED_COLUMNS = ("First name", "Last name", "Username")
_ASSIGN_FOLDER_RE = re.compile(
    r"^(?P<name>.+?)_(?P<sub_id>\d+)_assignsubmission_(?P<kind>file|onlinetext)$"
)
_WINDOWS_INVALID_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


@dataclass
class OfflineImportResult:
    course_id: int
    course_name: str
    students_imported: int = 0
    assignments_imported: int = 0
    submissions_imported: int = 0
    file_submissions: int = 0
    onlinetext_submissions: int = 0
    unmatched_warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class _ParsedStudent:
    mssv: str
    first_name: str
    last_name: str
    full_name: str
    normalized_name: str
    email: str | None
    class_group: str | None


@dataclass
class _RawEntry:
    kind: SubmissionKind
    student_name: str
    moodle_submission_id: int | None
    filename: str
    source_type: Literal["zip", "dir"]
    zip_member: str | None = None
    disk_path: Path | None = None


def normalize_name(name: str | None) -> str:
    """Normalize a Vietnamese or Lao student name using Unicode NFC."""
    if not name:
        return ""
    text = unicodedata.normalize("NFC", str(name)).strip().lower()
    return re.sub(r"\s+", " ", text)


def _strip_spaces(name: str) -> str:
    return name.replace(" ", "")


def _safe_filename(name: str) -> str:
    """Return a single safe filename component with no path traversal."""
    cleaned = PurePosixPath(name.replace("\\", "/")).name
    cleaned = _WINDOWS_INVALID_CHARS_RE.sub("_", cleaned).strip(" .")
    return cleaned or "unnamed_file"


def _find_participants_xlsx(base_dir: Path) -> Path:
    candidates = sorted(
        p
        for p in base_dir.iterdir()
        if p.is_file()
        and p.suffix.lower() == ".xlsx"
        and not p.name.startswith("~$")
        and not p.name.startswith("Ket_qua_nop_bai")
    )
    preferred = [p for p in candidates if "participants" in p.name.lower()]
    if preferred:
        return preferred[0]
    if candidates:
        return candidates[0]
    raise FileNotFoundError(
        f"Không tìm thấy tệp danh sách sinh viên (.xlsx) trong '{base_dir}'."
    )


def _read_participants(xlsx_path: Path) -> list[_ParsedStudent]:
    wb = load_workbook(xlsx_path, read_only=True, data_only=True)
    try:
        ws = wb.active
        if ws is None:
            raise ValueError(f"Tệp Excel '{xlsx_path.name}' không có sheet dữ liệu.")

        rows = ws.iter_rows(values_only=True)
        header_row = next(rows, None)
        if not header_row:
            raise ValueError(f"Tệp Excel '{xlsx_path.name}' trống.")

        headers = {
            str(val).strip(): idx
            for idx, val in enumerate(header_row)
            if val is not None and str(val).strip()
        }
        missing = [col for col in REQUIRED_COLUMNS if col not in headers]
        if missing:
            raise ValueError(
                f"Tệp Excel thiếu cột bắt buộc: {', '.join(missing)}."
            )

        email_idx = headers.get("Email address")
        groups_idx = headers.get("Groups")

        students: list[_ParsedStudent] = []
        seen_mssv: set[str] = set()
        for row in rows:
            if not row:
                continue
            raw_mssv = row[headers["Username"]] if headers["Username"] < len(row) else None
            if raw_mssv is None or not str(raw_mssv).strip():
                continue
            mssv = str(raw_mssv).strip()
            if mssv in seen_mssv:
                continue
            seen_mssv.add(mssv)

            first_raw = row[headers["First name"]] if headers["First name"] < len(row) else ""
            last_raw = row[headers["Last name"]] if headers["Last name"] < len(row) else ""
            first_name = unicodedata.normalize("NFC", str(first_raw or "")).strip()
            last_name = unicodedata.normalize("NFC", str(last_raw or "")).strip()
            full_name = re.sub(r"\s+", " ", f"{last_name} {first_name}").strip() or mssv

            email = None
            if email_idx is not None and email_idx < len(row) and row[email_idx]:
                email = str(row[email_idx]).strip() or None

            class_group = None
            if groups_idx is not None and groups_idx < len(row) and row[groups_idx]:
                class_group = str(row[groups_idx]).strip() or None

            students.append(
                _ParsedStudent(
                    mssv=mssv,
                    first_name=first_name,
                    last_name=last_name,
                    full_name=full_name,
                    normalized_name=normalize_name(full_name),
                    email=email,
                    class_group=class_group,
                )
            )
        return students
    finally:
        wb.close()


def _build_lookup(students: list[_ParsedStudent]) -> tuple[dict[str, str], dict[str, list[str]]]:
    exact: dict[str, str] = {}
    nospace: dict[str, list[str]] = {}
    for st in students:
        variants = {
            normalize_name(f"{st.first_name} {st.last_name}"),
            normalize_name(f"{st.last_name} {st.first_name}"),
            normalize_name(st.mssv),
        }
        variants.discard("")
        for var in variants:
            exact.setdefault(var, st.mssv)
            compact = _strip_spaces(var)
            nospace.setdefault(compact, [])
            if st.mssv not in nospace[compact]:
                nospace[compact].append(st.mssv)
    return exact, nospace


def _match_student_mssv(
    extracted_name: str,
    exact_lookup: dict[str, str],
    nospace_lookup: dict[str, list[str]],
) -> tuple[str | None, str | None]:
    norm = normalize_name(extracted_name)
    if not norm:
        return None, None
    if norm in exact_lookup:
        return exact_lookup[norm], "high"
    compact = _strip_spaces(norm)
    matches = nospace_lookup.get(compact, [])
    if len(matches) == 1:
        return matches[0], "medium"
    return None, None


def _parse_assign_folder(folder_name: str) -> tuple[str, int | None, SubmissionKind] | None:
    match = _ASSIGN_FOLDER_RE.match(folder_name.strip())
    if not match:
        return None
    sub_id = int(match.group("sub_id"))
    kind: SubmissionKind = (
        "onlinetext" if match.group("kind") == "onlinetext" else "file"
    )
    return match.group("name"), sub_id, kind


def _is_safe_zip_member(member_name: str) -> bool:
    normalized = member_name.replace("\\", "/")
    if normalized.startswith(("/", "\\")):
        return False
    if re.match(r"^[A-Za-z]:", normalized):
        return False
    parts = PurePosixPath(normalized).parts
    return ".." not in parts


def _scan_dir_assignment(assign_dir: Path) -> list[_RawEntry]:
    entries: list[_RawEntry] = []
    for child in sorted(assign_dir.iterdir()):
        if not child.is_dir():
            continue
        parsed = _parse_assign_folder(child.name)
        if not parsed:
            continue
        student_name, sub_id, kind = parsed
        for file_path in sorted(child.rglob("*")):
            if not file_path.is_file():
                continue
            rel_name = file_path.relative_to(child).as_posix()
            entries.append(
                _RawEntry(
                    kind=kind,
                    student_name=student_name,
                    moodle_submission_id=sub_id,
                    filename=rel_name,
                    source_type="dir",
                    disk_path=file_path,
                )
            )
    return entries


def _scan_zip_assignment(zip_path: Path) -> tuple[list[_RawEntry], list[str]]:
    entries: list[_RawEntry] = []
    warnings: list[str] = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            if not _is_safe_zip_member(info.filename):
                warnings.append(
                    f"Bỏ qua đường dẫn không an toàn trong '{zip_path.name}': {info.filename}"
                )
                continue
            parts = info.filename.replace("\\", "/").split("/")
            folder_idx = None
            parsed = None
            for idx, part in enumerate(parts):
                candidate = _parse_assign_folder(part)
                if candidate:
                    folder_idx = idx
                    parsed = candidate
                    break
            if folder_idx is None or parsed is None:
                continue
            inner_parts = parts[folder_idx + 1 :]
            if not inner_parts:
                continue
            student_name, sub_id, kind = parsed
            entries.append(
                _RawEntry(
                    kind=kind,
                    student_name=student_name,
                    moodle_submission_id=sub_id,
                    filename="/".join(inner_parts),
                    source_type="zip",
                    zip_member=info.filename,
                )
            )
    return entries, warnings


def _decode_bytes_text(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1258", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _write_cached_bytes(dest_dir: Path, filename: str, raw: bytes) -> tuple[Path, str, int, str | None]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    safe_name = _safe_filename(filename)
    target = (dest_dir / safe_name).resolve()
    root_resolved = dest_dir.resolve()
    if root_resolved != target.parent and root_resolved not in target.parents:
        raise ValueError(f"Đường dẫn đích không hợp lệ: {filename}")

    target.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    mime_type, _ = mimetypes.guess_type(target.name)
    return target, digest, len(raw), mime_type


def _discover_assignments(
    base_dir: Path,
) -> tuple[list[tuple[str, Literal["dir", "zip"], Path]], list[str]]:
    found: list[tuple[str, Literal["dir", "zip"], Path]] = []
    warnings: list[str] = []
    for item in sorted(base_dir.iterdir(), key=lambda p: p.name.lower()):
        if item.is_dir():
            try:
                has_subs = any(
                    child.is_dir() and _parse_assign_folder(child.name) is not None
                    for child in item.iterdir()
                )
            except PermissionError:
                warnings.append(f"Không có quyền đọc thư mục: {item.name}")
                continue
            if has_subs:
                found.append((item.name, "dir", item))
        elif item.is_file() and item.suffix.lower() == ".zip":
            try:
                with zipfile.ZipFile(item, "r") as zf:
                    has_subs = any(
                        _parse_assign_folder(part) is not None
                        for member in zf.namelist()
                        for part in member.replace("\\", "/").split("/")
                    )
            except (zipfile.BadZipFile, OSError):
                warnings.append(f"Bỏ qua file zip hỏng hoặc không đọc được: {item.name}")
                continue
            if has_subs:
                found.append((item.stem, "zip", item))
    return found, warnings


def _extract_course_shortname(base_dir: Path, assignments: list[tuple[str, str, Path]]) -> str:
    for title, _, _ in assignments:
        if "-" in title:
            prefix = title.split("-", 1)[0].strip()
            if prefix:
                return prefix
    return base_dir.name or "offline_course"


def import_offline_course_directory(
    db: Session,
    local_dir: str | Path,
    *,
    course_shortname: str | None = None,
    course_fullname: str | None = None,
    semester: str | None = None,
    storage_dir: Path | None = None,
) -> OfflineImportResult:
    """Import an offline Moodle course directory into SQLite and file cache."""
    base_dir = Path(local_dir).expanduser().resolve()
    if not base_dir.is_dir():
        raise FileNotFoundError(f"Thư mục '{base_dir}' không tồn tại.")

    participants_path = _find_participants_xlsx(base_dir)
    parsed_students = _read_participants(participants_path)
    exact_lookup, nospace_lookup = _build_lookup(parsed_students)

    discovered, warnings = _discover_assignments(base_dir)
    if not discovered:
        raise ValueError(
            "Không tìm thấy bài tập Moodle nào chứa '_assignsubmission_file' "
            "hoặc '_assignsubmission_onlinetext'."
        )

    shortname = (course_shortname or "").strip() or _extract_course_shortname(
        base_dir, discovered
    )
    fullname = (course_fullname or "").strip() or base_dir.name or shortname

    # Idempotent Course lookup (by local_dir, then offline shortname)
    course = db.execute(
        select(Course).where(Course.local_dir == str(base_dir))
    ).scalar_one_or_none()
    if course is None:
        course = db.execute(
            select(Course).where(
                Course.source == "offline", Course.shortname == shortname
            )
        ).scalar_one_or_none()
    if course is None:
        course = Course(
            shortname=shortname,
            fullname=fullname,
            semester=semester,
            source="offline",
            local_dir=str(base_dir),
        )
        db.add(course)
        db.flush()
    else:
        course.shortname = shortname
        course.fullname = fullname
        if semester is not None:
            course.semester = semester
        course.local_dir = str(base_dir)
        db.flush()

    # Upsert Students by (course_id, mssv)
    existing_students = {
        s.mssv: s
        for s in db.execute(
            select(Student).where(Student.course_id == course.id)
        ).scalars()
    }
    for st in parsed_students:
        row = existing_students.get(st.mssv)
        if row is None:
            row = Student(
                course_id=course.id,
                mssv=st.mssv,
                first_name=st.first_name,
                last_name=st.last_name,
                full_name=st.full_name,
                normalized_name=st.normalized_name,
                email=st.email,
                class_group=st.class_group,
            )
            db.add(row)
            db.flush()
            existing_students[st.mssv] = row
        else:
            row.first_name = st.first_name
            row.last_name = st.last_name
            row.full_name = st.full_name
            row.normalized_name = st.normalized_name
            row.email = st.email
            row.class_group = st.class_group

    cache_root = Path(storage_dir) if storage_dir else (settings.data_dir / "submissions")
    cache_root.mkdir(parents=True, exist_ok=True)

    result = OfflineImportResult(
        course_id=course.id,
        course_name=course.fullname,
        students_imported=len(parsed_students),
        unmatched_warnings=list(warnings),
    )

    for title, src_type, path in discovered:
        if src_type == "dir":
            raw_entries = _scan_dir_assignment(path)
        else:
            raw_entries, zip_warnings = _scan_zip_assignment(path)
            result.unmatched_warnings.extend(zip_warnings)

        has_file_kind = any(e.kind == "file" for e in raw_entries)
        has_text_kind = any(e.kind == "onlinetext" for e in raw_entries)

        assignment = db.execute(
            select(Assignment).where(
                Assignment.course_id == course.id, Assignment.title == title
            )
        ).scalar_one_or_none()
        if assignment is None:
            assignment = Assignment(
                course_id=course.id,
                title=title,
                allow_file=1 if has_file_kind else 0,
                allow_onlinetext=1 if has_text_kind else 0,
                source="offline",
            )
            db.add(assignment)
            db.flush()
        else:
            assignment.allow_file = 1 if (assignment.allow_file or has_file_kind) else 0
            assignment.allow_onlinetext = (
                1 if (assignment.allow_onlinetext or has_text_kind) else 0
            )
        result.assignments_imported += 1

        grouped: dict[str, list[_RawEntry]] = {}
        confidence_map: dict[str, str] = {}
        warned_names: set[str] = set()
        for entry in raw_entries:
            mssv, confidence = _match_student_mssv(
                entry.student_name, exact_lookup, nospace_lookup
            )
            if mssv is None:
                warn_key = normalize_name(entry.student_name)
                if warn_key not in warned_names:
                    warned_names.add(warn_key)
                    result.unmatched_warnings.append(
                        f"Không khớp được sinh viên '{entry.student_name}' trong bài '{title}'."
                    )
                continue
            grouped.setdefault(mssv, []).append(entry)
            if confidence:
                confidence_map[mssv] = confidence

        zip_handle = zipfile.ZipFile(path, "r") if src_type == "zip" else None
        try:
            for mssv, entries in grouped.items():
                student = existing_students[mssv]
                kinds = {e.kind for e in entries}
                if "file" in kinds and "onlinetext" in kinds:
                    sub_type = "mixed"
                elif "onlinetext" in kinds:
                    sub_type = "onlinetext"
                else:
                    sub_type = "file"

                if "file" in kinds:
                    result.file_submissions += 1
                if "onlinetext" in kinds:
                    result.onlinetext_submissions += 1

                moodle_sub_id = next(
                    (e.moodle_submission_id for e in entries if e.moodle_submission_id),
                    None,
                )

                submission = db.execute(
                    select(Submission).where(
                        Submission.assignment_id == assignment.id,
                        Submission.student_id == student.id,
                    )
                ).scalar_one_or_none()
                if submission is None:
                    submission = Submission(
                        assignment_id=assignment.id,
                        student_id=student.id,
                        moodle_submission_id=moodle_sub_id,
                        submission_type=sub_type,
                        status="submitted",
                        match_confidence=confidence_map.get(mssv, "high"),
                    )
                    db.add(submission)
                    db.flush()
                else:
                    submission.submission_type = sub_type
                    submission.status = "submitted"
                    if moodle_sub_id is not None:
                        submission.moodle_submission_id = moodle_sub_id
                    submission.match_confidence = confidence_map.get(mssv, "high")

                result.submissions_imported += 1

                existing_files = {
                    (f.original_filename, f.sha256): f
                    for f in db.execute(
                        select(SubmissionFile).where(
                            SubmissionFile.submission_id == submission.id
                        )
                    ).scalars()
                }
                sub_cache_dir = (
                    cache_root
                    / f"course_{course.id}"
                    / f"assign_{assignment.id}"
                    / f"sub_{submission.id}"
                )

                html_chunks: list[str] = []
                for idx, entry in enumerate(entries):
                    if entry.source_type == "zip":
                        assert zip_handle is not None and entry.zip_member is not None
                        raw_bytes = zip_handle.read(entry.zip_member)
                    else:
                        assert entry.disk_path is not None
                        raw_bytes = entry.disk_path.read_bytes()

                    if entry.kind == "onlinetext" and entry.filename.lower().endswith(
                        (".html", ".htm")
                    ):
                        html_chunks.append(_decode_bytes_text(raw_bytes))

                    target, digest, file_size, mime_type = _write_cached_bytes(
                        sub_cache_dir, entry.filename, raw_bytes
                    )
                    orig_name = _safe_filename(entry.filename)
                    key = (orig_name, digest)
                    if key not in existing_files:
                        file_row = SubmissionFile(
                            submission_id=submission.id,
                            original_filename=orig_name,
                            local_path=str(target),
                            mime_type=mime_type,
                            file_size=file_size,
                            page_order=idx,
                            sha256=digest,
                        )
                        db.add(file_row)
                        existing_files[key] = file_row

                if html_chunks:
                    submission.onlinetext_html = "\n".join(html_chunks)
        finally:
            if zip_handle is not None:
                zip_handle.close()

    db.commit()
    return result


def cleanup_course_cache(course_id: int, storage_dir: Path | None = None) -> None:
    """Helper to remove cached files for a course (used mainly in tests/cleanup)."""
    cache_root = Path(storage_dir) if storage_dir else (settings.data_dir / "submissions")
    target = cache_root / f"course_{course_id}"
    if target.exists():
        shutil.rmtree(target)
