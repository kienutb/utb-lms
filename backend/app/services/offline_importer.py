"""Offline Moodle assignment importer (supports file + onlinetext submissions).

Hardened per codex-m2 cross-review (`REVIEW_AG_M1_b9e62dd.md`):
- B01: Ambiguous duplicate full names warn and never auto-assign first MSSV.
- B02: Collision-proof cache filenames keyed by relative path + SHA-256.
- H01: Content changes clear stale active grades/HTML and require re-approval
       while preserving `ai_grade_results` history.
- H02: Strict realpath + junction/symlink containment checks on source and cache.
- H03: Offline courses match strictly by canonical `local_dir` (no shortname merge).
- M01: Streaming ZIP reads with configurable entry, file, and total byte limits.
- M02: Windows-safe internal cache names (reserved devices, long names, trailing dots).
- M03: Transactional staging + DB rollback on encrypted/corrupted ZIP errors.
"""

from __future__ import annotations

import hashlib
import mimetypes
import os
import re
import shutil
import unicodedata
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Literal
from uuid import uuid4

from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Assignment, Course, Student, Submission, SubmissionFile

SubmissionKind = Literal["file", "onlinetext"]

REQUIRED_COLUMNS = ("First name", "Last name", "Username")
DEFAULT_MAX_ZIP_ENTRIES = 2000
DEFAULT_MAX_FILE_BYTES = 25 * 1024 * 1024
DEFAULT_MAX_TOTAL_BYTES = 200 * 1024 * 1024
_READ_CHUNK_BYTES = 64 * 1024

_ASSIGN_FOLDER_RE = re.compile(
    r"^(?P<name>.+?)_(?P<sub_id>\d+)_assignsubmission_(?P<kind>file|onlinetext)$"
)
_WINDOWS_INVALID_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED_STEMS = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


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
    zip_index: int | None = None
    zip_crc: int | None = None
    zip_size: int | None = None
    disk_path: Path | None = None


def normalize_name(name: str | None) -> str:
    """Normalize a Vietnamese or Lao student name using Unicode NFC."""
    if not name:
        return ""
    text = unicodedata.normalize("NFC", str(name)).strip().lower()
    return re.sub(r"\s+", " ", text)


def _strip_spaces(name: str) -> str:
    return name.replace(" ", "")


def _is_reparse_point(path: Path) -> bool:
    """Detect symlinks and Windows NTFS junctions."""
    try:
        if path.is_symlink():
            return True
    except OSError:
        return True
    is_junction = getattr(os.path, "isjunction", None)
    if is_junction is not None:
        try:
            if is_junction(path):
                return True
        except OSError:
            return True
    return False


def _ensure_safe_within(target: Path, root: Path, *, label: str) -> Path:
    """Reject symlinks/junctions anywhere from `root` down to `target` and escapes."""
    root_real = os.path.realpath(root)
    if _is_reparse_point(target):
        raise ValueError(f"Từ chối truy cập liên kết/junction không an toàn ({label}): {target}")

    # Check intermediate path segments relative to root when `target` is lexically under `root`.
    try:
        rel = target.relative_to(root)
    except ValueError:
        rel = None
    if rel is not None:
        current = root
        for part in rel.parts:
            current = current / part
            if current.exists() and _is_reparse_point(current):
                raise ValueError(
                    f"Từ chối truy cập liên kết/junction không an toàn ({label}): {current}"
                )

    target_real = os.path.realpath(target)
    try:
        common = os.path.commonpath([root_real, target_real])
    except ValueError as exc:
        raise ValueError(f"Đường dẫn nằm ngoài thư mục cho phép ({label}): {target}") from exc
    if common != root_real:
        raise ValueError(f"Đường dẫn nằm ngoài thư mục cho phép ({label}): {target}")
    return Path(target_real)


def _display_rel_filename(name: str) -> str:
    """Preserve original safe relative POSIX display name (M02).

    Strips traversal segments and leading slashes/backslashes, normalizes Unicode NFC,
    but retains original punctuation (`:`, `?`), trailing dots, and casing so distinct
    archive entries stay distinguishable in DB/UI. Never used directly as a disk path.
    """
    raw = unicodedata.normalize("NFC", name.replace("\\", "/"))
    raw = re.sub(r"[\x00-\x1f]", "_", raw)
    parts = [p for p in PurePosixPath(raw).parts if p not in ("", "/", ".", "..")]
    if not parts:
        return "unnamed_file"
    return "/".join(parts)


def _safe_internal_cache_name(
    original_rel_name: str,
    sha256_hex: str,
    occurrence_index: int = 0,
) -> str:
    """Generate a Windows-safe, collision-proof internal filename for disk cache.

    Keyed by `original_rel_name`, `sha256_hex`, and `occurrence_index` so:
    - Duplicate exact ZIP names (`report.pdf` x2) stay distinct on disk (B02).
    - `a/report.pdf` vs `b/report.pdf` and `Report.pdf` vs `report.pdf` never collide (B02).
    - `foo:bar.txt` vs `foo?bar.txt` keep distinct display names and cache paths (M02).
    - Reserved names (`CON.txt`, `AUX.pdf`), long names, trailing dots are safe (M02).
    """
    leaf = PurePosixPath(original_rel_name.replace("\\", "/")).name
    suffix = Path(leaf).suffix.lower()
    suffix = re.sub(r"[^a-z0-9.]", "", suffix)[:12]
    stem = Path(leaf).stem
    ascii_stem = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("._-") or "file"
    if ascii_stem.upper() in _WINDOWS_RESERVED_STEMS:
        ascii_stem = f"_{ascii_stem}"
    identity_key = hashlib.sha256(
        f"{original_rel_name}\0{sha256_hex}\0{occurrence_index}".encode()
    ).hexdigest()[:16]
    max_stem = max(8, 80 - len(identity_key) - 1 - len(suffix))
    short_stem = ascii_stem[:max_stem].rstrip("._-") or "file"
    return f"{identity_key}_{short_stem}{suffix}"


def _find_participants_xlsx(base_dir: Path) -> Path:
    candidates = sorted(
        p
        for p in base_dir.iterdir()
        if p.is_file()
        and not _is_reparse_point(p)
        and p.suffix.lower() == ".xlsx"
        and not p.name.startswith(("~$", "Ket_qua_nop_bai"))
    )
    preferred = [p for p in candidates if "participants" in p.name.lower()]
    if preferred:
        _ensure_safe_within(preferred[0], base_dir, label="source")
        return preferred[0]
    if candidates:
        _ensure_safe_within(candidates[0], base_dir, label="source")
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
            first_name = re.sub(
                r"\s+", " ", unicodedata.normalize("NFC", str(first_raw or "")).strip()
            )
            last_name = re.sub(
                r"\s+", " ", unicodedata.normalize("NFC", str(last_raw or "")).strip()
            )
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


def _build_lookup(
    students: list[_ParsedStudent],
) -> tuple[dict[str, list[str]], dict[str, list[str]], dict[str, str]]:
    """Build exact, space-stripped, and MSSV lookup maps preserving ALL candidates (B01)."""
    exact: dict[str, list[str]] = {}
    nospace: dict[str, list[str]] = {}
    by_mssv: dict[str, str] = {}
    for st in students:
        by_mssv[normalize_name(st.mssv)] = st.mssv
        variants = {
            normalize_name(f"{st.first_name} {st.last_name}"),
            normalize_name(f"{st.last_name} {st.first_name}"),
        }
        variants.discard("")
        for var in variants:
            bucket = exact.setdefault(var, [])
            if st.mssv not in bucket:
                bucket.append(st.mssv)
            compact = _strip_spaces(var)
            compact_bucket = nospace.setdefault(compact, [])
            if st.mssv not in compact_bucket:
                compact_bucket.append(st.mssv)
    return exact, nospace, by_mssv


def _match_student_mssv(
    extracted_name: str,
    exact_lookup: dict[str, list[str]],
    nospace_lookup: dict[str, list[str]],
    mssv_lookup: dict[str, str],
) -> tuple[str | None, str | None, str | None]:
    """Return `(mssv, confidence, ambiguity_warning)` without guessing duplicates (B01)."""
    norm = normalize_name(extracted_name)
    if not norm:
        return None, None, None
    if norm in mssv_lookup:
        return mssv_lookup[norm], "high", None

    exact_matches = exact_lookup.get(norm, [])
    if len(exact_matches) == 1:
        return exact_matches[0], "high", None
    if len(exact_matches) > 1:
        joined = ", ".join(sorted(exact_matches))
        return (
            None,
            None,
            f"Trùng tên sinh viên '{extracted_name}' ({joined}) — cần xác nhận thủ công.",
        )

    compact_matches = nospace_lookup.get(_strip_spaces(norm), [])
    if len(compact_matches) == 1:
        return compact_matches[0], "medium", None
    if len(compact_matches) > 1:
        joined = ", ".join(sorted(compact_matches))
        return (
            None,
            None,
            f"Trùng tên sinh viên (không khoảng trắng) '{extracted_name}' ({joined}) — cần xác nhận thủ công.",
        )
    return None, None, None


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


def _scan_dir_assignment(assign_dir: Path, source_root: Path) -> tuple[list[_RawEntry], list[str]]:
    entries: list[_RawEntry] = []
    warnings: list[str] = []
    _ensure_safe_within(assign_dir, source_root, label="source")

    for child in sorted(assign_dir.iterdir()):
        if _is_reparse_point(child):
            warnings.append(f"Bỏ qua liên kết/junction không an toàn: {child.name}")
            continue
        if not child.is_dir():
            continue
        _ensure_safe_within(child, source_root, label="source")
        parsed = _parse_assign_folder(child.name)
        if not parsed:
            continue
        student_name, sub_id, kind = parsed
        for dirpath, dirnames, filenames in os.walk(child, followlinks=False):
            current_dir = Path(dirpath)
            # Prune symlinks / junctions before descending (H02).
            safe_subdirs: list[str] = []
            for dname in sorted(dirnames):
                sub_path = current_dir / dname
                if _is_reparse_point(sub_path):
                    warnings.append(
                        f"Bỏ qua thư mục liên kết/junction không an toàn: {dname}"
                    )
                    continue
                try:
                    _ensure_safe_within(sub_path, source_root, label="source")
                except ValueError as exc:
                    warnings.append(str(exc))
                    continue
                safe_subdirs.append(dname)
            dirnames[:] = safe_subdirs

            for fname in sorted(filenames):
                file_path = current_dir / fname
                if _is_reparse_point(file_path):
                    warnings.append(
                        f"Bỏ qua tệp liên kết/junction không an toàn: {fname}"
                    )
                    continue
                try:
                    _ensure_safe_within(file_path, source_root, label="source")
                except ValueError as exc:
                    warnings.append(str(exc))
                    continue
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
    return entries, warnings


def _scan_zip_assignment(
    zip_path: Path,
    *,
    max_zip_entries: int,
) -> tuple[list[_RawEntry], list[str]]:
    entries: list[_RawEntry] = []
    warnings: list[str] = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > max_zip_entries:
            raise ValueError(
                f"File ZIP '{zip_path.name}' vượt giới hạn số entry ({len(infos)} > {max_zip_entries})."
            )
        for zip_idx, info in enumerate(infos):
            if info.is_dir():
                continue
            if info.flag_bits & 0x1:
                raise ValueError(
                    f"File ZIP '{zip_path.name}' chứa mục được mã hóa mật khẩu: {info.filename}"
                )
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
                    zip_index=zip_idx,
                    zip_crc=info.CRC,
                    zip_size=info.file_size,
                )
            )
    return entries, warnings


def _read_zip_member_limited(
    zf: zipfile.ZipFile,
    entry: _RawEntry,
    *,
    max_file_bytes: int,
    max_total_bytes: int,
    total_read_so_far: int,
) -> bytes:
    """Stream-read an exact ZipInfo entry by index (B02) with byte limits (M01, M03)."""
    infos = zf.infolist()
    if entry.zip_index is None or entry.zip_index >= len(infos):
        raise ValueError(f"Mục ZIP không còn khớp chỉ mục: {entry.zip_member}")
    info = infos[entry.zip_index]
    if (
        info.filename != entry.zip_member
        or info.CRC != entry.zip_crc
        or info.file_size != entry.zip_size
    ):
        raise ValueError(
            f"Tệp ZIP đã thay đổi trong lúc đọc (mục #{entry.zip_index}: {entry.zip_member})."
        )
    chunks: list[bytes] = []
    member_bytes = 0
    with zf.open(info, "r") as handle:
        while True:
            chunk = handle.read(_READ_CHUNK_BYTES)
            if not chunk:
                break
            member_bytes += len(chunk)
            if member_bytes > max_file_bytes:
                raise ValueError(
                    f"Tệp '{info.filename}' trong ZIP vượt giới hạn dung lượng ({max_file_bytes} bytes)."
                )
            if total_read_so_far + member_bytes > max_total_bytes:
                raise ValueError(
                    f"Tổng dung lượng giải nén ZIP vượt giới hạn ({max_total_bytes} bytes)."
                )
            chunks.append(chunk)
    return b"".join(chunks)


def _decode_bytes_text(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1258", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _submission_fingerprint(
    sub_type: str,
    files: list[tuple[str, str | None]],
    onlinetext_html: str | None,
) -> str:
    canonical = (
        sub_type,
        sorted((name, digest or "") for name, digest in files),
        (onlinetext_html or "").strip(),
    )
    return hashlib.sha256(repr(canonical).encode()).hexdigest()


def _discover_assignments(
    base_dir: Path,
) -> tuple[list[tuple[str, Literal["dir", "zip"], Path]], list[str]]:
    found: list[tuple[str, Literal["dir", "zip"], Path]] = []
    warnings: list[str] = []
    for item in sorted(base_dir.iterdir(), key=lambda p: p.name.lower()):
        if _is_reparse_point(item):
            warnings.append(f"Bỏ qua liên kết/junction không an toàn: {item.name}")
            continue
        if item.is_dir():
            try:
                _ensure_safe_within(item, base_dir, label="source")
                has_subs = any(
                    child.is_dir()
                    and not _is_reparse_point(child)
                    and _parse_assign_folder(child.name) is not None
                    for child in item.iterdir()
                )
            except (PermissionError, ValueError) as exc:
                warnings.append(f"Bỏ qua thư mục '{item.name}': {exc}")
                continue
            if has_subs:
                found.append((item.name, "dir", item))
        elif item.is_file() and item.suffix.lower() == ".zip":
            try:
                _ensure_safe_within(item, base_dir, label="source")
                with zipfile.ZipFile(item, "r") as zf:
                    has_subs = any(
                        _parse_assign_folder(part) is not None
                        for member in zf.namelist()
                        for part in member.replace("\\", "/").split("/")
                    )
            except (zipfile.BadZipFile, OSError, ValueError):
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
    max_zip_entries: int = DEFAULT_MAX_ZIP_ENTRIES,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
) -> OfflineImportResult:
    """Import an offline Moodle course directory into SQLite and file cache."""
    raw_base = Path(local_dir).expanduser()
    if _is_reparse_point(raw_base):
        raise ValueError(f"Từ chối thư mục nguồn là liên kết/junction: '{raw_base}'.")
    base_dir = raw_base.resolve()
    if not base_dir.is_dir():
        raise FileNotFoundError(f"Thư mục '{base_dir}' không tồn tại.")

    participants_path = _find_participants_xlsx(base_dir)
    parsed_students = _read_participants(participants_path)
    exact_lookup, nospace_lookup, mssv_lookup = _build_lookup(parsed_students)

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

    cache_root_raw = Path(storage_dir) if storage_dir else (settings.data_dir / "submissions")
    if cache_root_raw.exists() and _is_reparse_point(cache_root_raw):
        raise ValueError(f"Thư mục cache không an toàn (liên kết/junction): '{cache_root_raw}'.")
    cache_root_raw.mkdir(parents=True, exist_ok=True)
    cache_root = cache_root_raw.resolve()

    staging_dir = cache_root / f".staging_{uuid4().hex}"
    staging_dir.mkdir(parents=True, exist_ok=False)
    staged_promotions: list[tuple[Path, Path]] = []
    promoted_new_files: list[Path] = []
    total_zip_bytes_read = 0

    try:
        # H03: match offline course STRICTLY by canonical `local_dir` (never shortname fallback).
        course = db.execute(
            select(Course).where(Course.local_dir == str(base_dir))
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
            db.flush()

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

        result = OfflineImportResult(
            course_id=course.id,
            course_name=course.fullname,
            students_imported=len(parsed_students),
            unmatched_warnings=list(warnings),
        )

        for title, src_type, path in discovered:
            if src_type == "dir":
                raw_entries, dir_warnings = _scan_dir_assignment(path, base_dir)
                result.unmatched_warnings.extend(dir_warnings)
            else:
                raw_entries, zip_warnings = _scan_zip_assignment(
                    path, max_zip_entries=max_zip_entries
                )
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
            warned_keys: set[str] = set()
            for entry in raw_entries:
                mssv, confidence, ambiguity_warning = _match_student_mssv(
                    entry.student_name, exact_lookup, nospace_lookup, mssv_lookup
                )
                if mssv is None:
                    warn_key = normalize_name(entry.student_name)
                    if warn_key not in warned_keys:
                        warned_keys.add(warn_key)
                        result.unmatched_warnings.append(
                            ambiguity_warning
                            or f"Không khớp được sinh viên '{entry.student_name}' trong bài '{title}'."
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

                    is_new_submission = submission is None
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
                        existing_file_rows: list[SubmissionFile] = []
                        old_fingerprint = None
                    else:
                        existing_file_rows = list(
                            db.execute(
                                select(SubmissionFile).where(
                                    SubmissionFile.submission_id == submission.id
                                )
                            ).scalars()
                        )
                        old_fingerprint = _submission_fingerprint(
                            submission.submission_type,
                            [(f.original_filename, f.sha256) for f in existing_file_rows],
                            submission.onlinetext_html,
                        )

                    result.submissions_imported += 1

                    sub_cache_dir = (
                        cache_root
                        / f"course_{course.id}"
                        / f"assign_{assignment.id}"
                        / f"sub_{submission.id}"
                    )
                    _ensure_safe_within(sub_cache_dir, cache_root, label="cache")

                    html_chunks: list[str] = []
                    new_file_specs: list[tuple[str, str, int, int, str | None, int, Path]] = []
                    occurrence_counts: dict[tuple[str, str], int] = {}
                    for idx, entry in enumerate(entries):
                        if entry.source_type == "zip":
                            assert zip_handle is not None and entry.zip_member is not None
                            raw_bytes = _read_zip_member_limited(
                                zip_handle,
                                entry,
                                max_file_bytes=max_file_bytes,
                                max_total_bytes=max_total_bytes,
                                total_read_so_far=total_zip_bytes_read,
                            )
                            total_zip_bytes_read += len(raw_bytes)
                        else:
                            assert entry.disk_path is not None
                            _ensure_safe_within(entry.disk_path, base_dir, label="source")
                            raw_bytes = entry.disk_path.read_bytes()

                        if entry.kind == "onlinetext" and entry.filename.lower().endswith(
                            (".html", ".htm")
                        ):
                            html_chunks.append(_decode_bytes_text(raw_bytes))

                        orig_rel_name = _display_rel_filename(entry.filename)
                        digest = hashlib.sha256(raw_bytes).hexdigest()
                        occ_key = (orig_rel_name, digest)
                        occ_idx = occurrence_counts.get(occ_key, 0)
                        occurrence_counts[occ_key] = occ_idx + 1

                        internal_name = _safe_internal_cache_name(
                            orig_rel_name, digest, occ_idx
                        )

                        staged_path = staging_dir / f"{uuid4().hex}_{internal_name}"
                        staged_path.write_bytes(raw_bytes)
                        final_path = sub_cache_dir / internal_name
                        _ensure_safe_within(final_path, cache_root, label="cache")
                        staged_promotions.append((staged_path, final_path))

                        mime_type, _ = mimetypes.guess_type(orig_rel_name)
                        new_file_specs.append(
                            (
                                orig_rel_name,
                                digest,
                                occ_idx,
                                len(raw_bytes),
                                mime_type,
                                idx,
                                final_path,
                            )
                        )

                    new_onlinetext_html = "\n".join(html_chunks) if html_chunks else None
                    new_fingerprint = _submission_fingerprint(
                        sub_type,
                        [(spec[0], spec[1]) for spec in new_file_specs],
                        new_onlinetext_html,
                    )

                    submission.submission_type = sub_type
                    submission.status = "submitted"
                    if moodle_sub_id is not None:
                        submission.moodle_submission_id = moodle_sub_id
                    submission.match_confidence = confidence_map.get(mssv, "high")

                    content_changed = is_new_submission or (old_fingerprint != new_fingerprint)
                    if content_changed:
                        submission.onlinetext_html = new_onlinetext_html
                        # H01: invalidate stale draft/approved grade while keeping ai_grade_results history.
                        if not is_new_submission and (
                            submission.grade_status != "ungraded"
                            or submission.final_grade is not None
                            or submission.final_feedback is not None
                        ):
                            submission.final_grade = None
                            submission.final_feedback = None
                            submission.grade_status = "ungraded"

                        # B02/M02: match existing DB rows by ordered queue per (original_filename, sha256)
                        # so duplicate exact ZIP names with identical bytes preserve every occurrence.
                        existing_queues: dict[tuple[str, str | None], list[SubmissionFile]] = {}
                        for old_row in sorted(
                            existing_file_rows, key=lambda r: (r.page_order or 0, r.id or 0)
                        ):
                            existing_queues.setdefault(
                                (old_row.original_filename, old_row.sha256), []
                            ).append(old_row)

                        matched_ids: set[int] = set()
                        for (
                            orig_rel_name,
                            digest,
                            _occ_idx,
                            file_size,
                            mime_type,
                            idx,
                            final_path,
                        ) in new_file_specs:
                            queue = existing_queues.get((orig_rel_name, digest), [])
                            row = queue.pop(0) if queue else None
                            if row is None:
                                db.add(
                                    SubmissionFile(
                                        submission_id=submission.id,
                                        original_filename=orig_rel_name,
                                        local_path=str(final_path),
                                        mime_type=mime_type,
                                        file_size=file_size,
                                        page_order=idx,
                                        sha256=digest,
                                    )
                                )
                            else:
                                matched_ids.add(row.id)
                                row.local_path = str(final_path)
                                row.page_order = idx

                        for old_row in existing_file_rows:
                            if old_row.id not in matched_ids:
                                db.delete(old_row)
            finally:
                if zip_handle is not None:
                    zip_handle.close()

        # Promote staged files into final cache destinations ONLY after all reads succeeded (M03).
        for staged_path, final_path in staged_promotions:
            _ensure_safe_within(final_path.parent, cache_root, label="cache")
            final_path.parent.mkdir(parents=True, exist_ok=True)
            _ensure_safe_within(final_path, cache_root, label="cache")
            if not final_path.exists():
                shutil.move(str(staged_path), str(final_path))
                promoted_new_files.append(final_path)
            else:
                # Content-addressed target already exists; keep existing valid file.
                staged_path.unlink(missing_ok=True)

        db.commit()
        return result
    except Exception:
        db.rollback()
        for created in promoted_new_files:
            created.unlink(missing_ok=True)
        raise
    finally:
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)


def cleanup_course_cache(course_id: int, storage_dir: Path | None = None) -> None:
    """Helper to remove cached files for a course (used mainly in tests/cleanup)."""
    cache_root = Path(storage_dir) if storage_dir else (settings.data_dir / "submissions")
    target = cache_root / f"course_{course_id}"
    if target.exists():
        shutil.rmtree(target)
