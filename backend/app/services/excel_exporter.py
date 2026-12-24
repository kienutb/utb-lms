"""UTB 3-sheet Excel gradebook exporter (DTP, DD, All).

Generates official Tay Bac University workbook layout with:
- Sheet 1 (`DTP`): Diem thanh phan & live `TBDQT` weighted formula
- Sheet 2 (`DD`): Attendance / submission matrix (0/1) & attendance score
- Sheet 3 (`All`): Detailed student x assignment grade matrix with statuses

Safety guarantees:
- Mandatory workbook author metadata: `Phan Trung Kien`
- Formula-injection sanitization on every untrusted text cell
- Moodle scales (`max_grade <= 0`) and out-of-range scores excluded from
  official component averages and `TBDQT` (still visible on `All` with warning)
- Strict Human-in-the-loop: official `DTP` and `TBDQT` never include unapproved
  `ai_draft` grades, and stale `AIGradeResult` rows on `ungraded` submissions
  are ignored
- Exact `Decimal` + `ROUND_HALF_UP` rounding aligned with Excel `ROUND(..., 2)`
- Zero-division-proof `TBDQT` Excel formula checking active denominator directly
"""

from __future__ import annotations

import io
import math
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from urllib.parse import quote

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AIGradeResult, Assignment, Course, Student, Submission

AUTHOR_NAME = "Phan Trung Kiên"
SHEET_NAMES = ("DTP", "DD", "All")
FONT_NAME = "Times New Roman"

WEIGHT_KEYS: tuple[str, ...] = ("attendance", "homework", "group", "midterm")
DEFAULT_WEIGHTS: dict[str, Decimal] = {
    "attendance": Decimal("0.1"),
    "homework": Decimal("0.2"),
    "group": Decimal("0.2"),
    "midterm": Decimal("0.5"),
}

DTP_HEADERS: tuple[str, ...] = (
    "STT",
    "MÃ SV",
    "HỌ VÀ TÊN",
    "LỚP",
    "CHUYÊN CẦN",
    "BÀI TẬP",
    "BÀI TẬP NHÓM",
    "GIỮA KỲ 1",
    "TBĐQT",
    "GHI CHÚ",
)

_TEN = Decimal(10)
_ZERO = Decimal(0)
_Q2 = Decimal("0.01")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_FORMULA_PREFIXES = ("=", "+", "-", "@")
_INVALID_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_SUBMITTED_STATUSES = frozenset({"submitted", "late"})
_OFFICIAL_GRADE_STATUSES = frozenset({"approved", "synced"})

# Styles
_THIN_SIDE = Side(style="thin", color="334155")
_MED_BOTTOM = Side(style="medium", color="1E3A5F")
_CELL_BORDER = Border(left=_THIN_SIDE, right=_THIN_SIDE, top=_THIN_SIDE, bottom=_THIN_SIDE)
_HEADER_BORDER = Border(left=_THIN_SIDE, right=_THIN_SIDE, top=_THIN_SIDE, bottom=_MED_BOTTOM)

_HEADER_FILL = PatternFill("solid", fgColor="1E3A5F")
_ZEBRA_FILL = PatternFill("solid", fgColor="F8FAFC")
_TOTAL_FILL = PatternFill("solid", fgColor="EFF6FF")

_STATUS_FILLS: dict[str, PatternFill] = {
    "synced": PatternFill("solid", fgColor="DCFCE7"),
    "approved": PatternFill("solid", fgColor="DBEAFE"),
    "ai_draft": PatternFill("solid", fgColor="FEF3C7"),
}


@dataclass(frozen=True)
class GradebookData:
    course: Course
    assignments: list[Assignment]
    students: list[Student]
    rows: list[dict[str, Any]]
    weights: dict[str, Decimal]


def sanitize_excel_text(value: Any) -> str:
    """Sanitize untrusted text against control chars and Excel formula injection."""
    if value is None:
        return ""
    text = _CONTROL_CHARS_RE.sub("", str(value))
    if not text:
        return ""
    if text[0] in ("\t", "\r") or text.lstrip().startswith(_FORMULA_PREFIXES):
        return f"'{text}"
    return text


def safe_download_filename(shortname: str, *, suffix: str = "UTB_Bang_diem") -> tuple[str, str]:
    """Return `(ascii_fallback, utf8_filename)` safe for HTTP Content-Disposition."""
    raw = unicodedata.normalize("NFC", shortname or "course").strip()
    cleaned = _INVALID_FILENAME_RE.sub("_", raw).strip(" .") or "course"
    utf8_name = f"{suffix}_{cleaned}.xlsx"
    ascii_stem = (
        unicodedata.normalize("NFKD", cleaned)
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    ascii_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", ascii_stem).strip("._-") or "course"
    ascii_fallback = f"{suffix}_{ascii_stem}.xlsx"
    return ascii_fallback, utf8_name


def content_disposition_attachment(shortname: str) -> str:
    """Build RFC 5987 safe attachment header value."""
    ascii_name, utf8_name = safe_download_filename(shortname)
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(utf8_name)}"


def _finite_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        if not value.is_finite():
            return None
        return _ZERO if value == _ZERO else value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        dec = Decimal(str(value))
        return _ZERO if dec == _ZERO else dec
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not dec.is_finite():
        return None
    return _ZERO if dec == _ZERO else dec


def _round_half_up(value: Decimal, quantum: Decimal = _Q2) -> Decimal:
    rounded = value.quantize(quantum, rounding=ROUND_HALF_UP)
    return _ZERO if rounded == _ZERO else rounded


def _to_float_or_none(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


def _format_decimal_literal(value: Decimal) -> str:
    normalized = value.normalize()
    text = format(normalized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _scale_to_ten(
    score: Decimal | None,
    max_grade: Any,
) -> tuple[Decimal | None, str | None]:
    """Scale a valid score in `[0, max_grade]` onto the 10-point scale (H01, M01).

    Returns `(scaled_score, issue)` where `issue` is:
    - `"unscaled"` when `max_grade` is missing, non-finite, or `<= 0` (Moodle scale)
    - `"out_of_range"` when `score < 0` or `score > max_grade`
    - `None` when successfully scaled
    """
    if score is None:
        return None, None
    cap = _finite_decimal(max_grade)
    if cap is None or cap <= _ZERO:
        return None, "unscaled"
    if score < _ZERO or score > cap:
        return None, "out_of_range"
    if cap == _TEN:
        return _round_half_up(score), None
    return _round_half_up((score / cap) * _TEN), None


def _compute_weighted_tbdqt(
    components: dict[str, Decimal | None],
    weights: dict[str, Decimal],
) -> Decimal | None:
    numerator = _ZERO
    denominator = _ZERO
    for key in WEIGHT_KEYS:
        val = components.get(key)
        weight = weights[key]
        if val is not None and weight > _ZERO:
            numerator += val * weight
            denominator += weight
    if denominator <= _ZERO:
        return None
    return _round_half_up(numerator / denominator)


def _serialize_course(course: Course) -> dict[str, Any]:
    return {
        "id": course.id,
        "moodle_course_id": course.moodle_course_id,
        "shortname": course.shortname,
        "fullname": course.fullname,
        "semester": course.semester,
        "source": course.source,
        "local_dir": course.local_dir,
        "last_synced_at": course.last_synced_at,
        "created_at": course.created_at,
        "updated_at": course.updated_at,
    }


def _serialize_student(student: Student) -> dict[str, Any]:
    return {
        "id": student.id,
        "course_id": student.course_id,
        "moodle_user_id": student.moodle_user_id,
        "mssv": student.mssv,
        "first_name": student.first_name,
        "last_name": student.last_name,
        "full_name": student.full_name,
        "normalized_name": student.normalized_name,
        "email": student.email,
        "class_group": student.class_group,
        "created_at": student.created_at,
    }


def _serialize_assignment(assignment: Assignment) -> dict[str, Any]:
    return {
        "id": assignment.id,
        "course_id": assignment.course_id,
        "moodle_assign_id": assignment.moodle_assign_id,
        "moodle_cmid": assignment.moodle_cmid,
        "section_number": assignment.section_number,
        "title": assignment.title,
        "description_html": assignment.description_html,
        "max_grade": assignment.max_grade,
        "category": assignment.category,
        "allow_file": bool(assignment.allow_file),
        "allow_onlinetext": bool(assignment.allow_onlinetext),
        "open_at": assignment.open_at,
        "due_at": assignment.due_at,
        "cutoff_at": assignment.cutoff_at,
        "source": assignment.source,
        "active_rubric_id": assignment.active_rubric_id,
        "last_synced_at": assignment.last_synced_at,
        "created_at": assignment.created_at,
        "updated_at": assignment.updated_at,
    }


def _validate_weights(
    weights: dict[str, float | int | Decimal] | None,
) -> dict[str, Decimal]:
    if weights is None:
        return dict(DEFAULT_WEIGHTS)
    if not isinstance(weights, dict):
        raise TypeError("Cấu hình trọng số TBĐQT phải là dictionary.")
    unknown = sorted(set(weights.keys()) - set(WEIGHT_KEYS))
    if unknown:
        raise ValueError(f"Tên trọng số TBĐQT không hợp lệ: {', '.join(unknown)}.")
    resolved: dict[str, Decimal] = {}
    for key in WEIGHT_KEYS:
        if key not in weights:
            resolved[key] = _ZERO
            continue
        dec = _finite_decimal(weights[key])
        if dec is None or dec < _ZERO:
            raise ValueError(f"Trọng số không hợp lệ cho '{key}'.")
        resolved[key] = dec
    if sum(resolved.values(), _ZERO) <= _ZERO:
        raise ValueError("Tổng trọng số TBĐQT phải lớn hơn 0.")
    return resolved


def _resolve_submission_scores(
    sub: Submission | None,
    ai_res: AIGradeResult | None,
) -> tuple[Decimal | None, Decimal | None, str, bool]:
    """Return `(display_score, official_score, grade_status, has_pending_ai_draft)` (H02, H03).

    - `official_score` is strictly for official DTP/TBĐQT:
      1. `final_grade` ONLY when `grade_status in ("approved", "synced")`
      2. fallback to valid `lms_current_grade`
      Unapproved `final_grade` or `ai_draft` never enters `official_score` or masks
      a valid `lms_current_grade`.
    - `display_score` is for `All` and the gradebook API preview:
      - When `grade_status == "ai_draft"`: shows `final_grade` (if present), else
        latest `AIGradeResult.rounded_total`, else `official_score`.
      - When `grade_status != "ai_draft"` (e.g. reset to `"ungraded"` by T06):
        never leaks stale `AIGradeResult` rows; returns `official_score`.
    """
    if sub is None:
        return None, None, "ungraded", False

    grade_status = sub.grade_status or "ungraded"
    final_val = _finite_decimal(sub.final_grade)
    lms_val = _finite_decimal(sub.lms_current_grade)
    ai_val = _finite_decimal(ai_res.rounded_total) if ai_res is not None else None

    if grade_status in _OFFICIAL_GRADE_STATUSES and final_val is not None:
        official_score: Decimal | None = final_val
    elif lms_val is not None:
        official_score = lms_val
    else:
        official_score = None

    if grade_status == "ai_draft":
        if final_val is not None:
            display_score: Decimal | None = final_val
        elif ai_val is not None:
            display_score = ai_val
        else:
            display_score = official_score
        return display_score, official_score, grade_status, True

    return official_score, official_score, grade_status, False


def build_gradebook_data(
    db: Session,
    course_id: int,
    *,
    weights: dict[str, float | int | Decimal] | None = None,
) -> GradebookData:
    """Query course data and build normalized student × assignment matrix."""
    course = db.get(Course, course_id)
    if course is None:
        raise LookupError(f"Không tìm thấy học phần id={course_id}.")

    active_weights = _validate_weights(weights)
    students = list(
        db.scalars(
            select(Student)
            .where(Student.course_id == course_id)
            .order_by(Student.mssv.asc(), Student.full_name.asc(), Student.id.asc())
        )
    )
    assignments = list(
        db.scalars(
            select(Assignment)
            .where(Assignment.course_id == course_id)
            .order_by(
                Assignment.section_number.is_(None),
                Assignment.section_number.asc(),
                Assignment.id.asc(),
            )
        )
    )

    assignment_ids = [a.id for a in assignments]
    latest_submissions: dict[tuple[int, int], Submission] = {}
    latest_ai_results: dict[int, AIGradeResult] = {}

    if assignment_ids:
        subs = list(
            db.scalars(
                select(Submission)
                .where(
                    Submission.assignment_id.in_(assignment_ids),
                    Submission.student_id.is_not(None),
                )
                .order_by(Submission.attempt_number.asc(), Submission.id.asc())
            )
        )
        for sub in subs:
            if sub.student_id is not None:
                latest_submissions[(sub.assignment_id, sub.student_id)] = sub

        sub_ids = [s.id for s in latest_submissions.values()]
        if sub_ids:
            ai_rows = list(
                db.scalars(
                    select(AIGradeResult)
                    .where(AIGradeResult.submission_id.in_(sub_ids))
                    .order_by(AIGradeResult.id.asc())
                )
            )
            for res in ai_rows:
                latest_ai_results[res.submission_id] = res

    rows: list[dict[str, Any]] = []
    for student in students:
        scores: dict[str, float | None] = {}
        official_scores: dict[str, float | None] = {}
        statuses: dict[str, str] = {}
        submitted_flags: dict[str, int] = {}
        buckets: dict[str, list[Decimal]] = {
            "attendance": [],
            "homework": [],
            "group": [],
            "midterm": [],
        }
        has_pending_ai_draft = False
        unscaled_count = 0
        out_of_range_count = 0
        total_submitted = 0

        for assign in assignments:
            key = str(assign.id)
            sub = latest_submissions.get((assign.id, student.id))
            is_submitted = 1 if (sub and sub.status in _SUBMITTED_STATUSES) else 0
            submitted_flags[key] = is_submitted
            total_submitted += is_submitted

            ai_res = latest_ai_results.get(sub.id) if sub is not None else None
            display_dec, official_dec, grade_status, is_draft = (
                _resolve_submission_scores(sub, ai_res)
            )
            if is_draft:
                has_pending_ai_draft = True

            statuses[key] = grade_status
            scores[key] = _to_float_or_none(display_dec)
            official_scores[key] = _to_float_or_none(official_dec)

            if official_dec is not None:
                scaled, issue = _scale_to_ten(official_dec, assign.max_grade)
                if issue == "unscaled":
                    unscaled_count += 1
                elif issue == "out_of_range":
                    out_of_range_count += 1
                elif scaled is not None:
                    cat = (assign.category or "homework").lower()
                    if cat == "essay_photo":
                        cat = "midterm"
                    if cat in buckets:
                        buckets[cat].append(scaled)
            elif display_dec is not None:
                # Flag scale / out-of-range issues on visible draft scores as well.
                _, issue = _scale_to_ten(display_dec, assign.max_grade)
                if issue == "unscaled":
                    unscaled_count += 1
                elif issue == "out_of_range":
                    out_of_range_count += 1

        attendance_dec: Decimal | None
        if buckets["attendance"]:
            attendance_dec = _round_half_up(
                sum(buckets["attendance"], _ZERO) / Decimal(len(buckets["attendance"]))
            )
        elif assignments:
            attendance_dec = _round_half_up(
                (Decimal(total_submitted) / Decimal(len(assignments))) * _TEN
            )
        else:
            attendance_dec = None

        homework_dec = (
            _round_half_up(
                sum(buckets["homework"], _ZERO) / Decimal(len(buckets["homework"]))
            )
            if buckets["homework"]
            else None
        )
        group_dec = (
            _round_half_up(
                sum(buckets["group"], _ZERO) / Decimal(len(buckets["group"]))
            )
            if buckets["group"]
            else None
        )
        midterm_dec = (
            _round_half_up(
                sum(buckets["midterm"], _ZERO) / Decimal(len(buckets["midterm"]))
            )
            if buckets["midterm"]
            else None
        )

        components = {
            "attendance": attendance_dec,
            "homework": homework_dec,
            "group": group_dec,
            "midterm": midterm_dec,
        }
        tbdqt_dec = _compute_weighted_tbdqt(components, active_weights)

        notes: list[str] = []
        if has_pending_ai_draft:
            notes.append("Có bài nháp AI chưa duyệt")
        if unscaled_count:
            notes.append("Có bài scale chưa quy đổi thang 10 (không tính vào TBĐQT)")
        if out_of_range_count:
            notes.append("Có bài điểm ngoài thang (không tính vào TBĐQT)")

        rows.append(
            {
                "student": _serialize_student(student),
                "scores": scores,
                "official_scores": official_scores,
                "statuses": statuses,
                "submitted_flags": submitted_flags,
                "total_submitted": total_submitted,
                "total_assignments": len(assignments),
                "attendance": _to_float_or_none(attendance_dec),
                "homework": _to_float_or_none(homework_dec),
                "group": _to_float_or_none(group_dec),
                "midterm": _to_float_or_none(midterm_dec),
                "tbdqt": _to_float_or_none(tbdqt_dec),
                "note": "; ".join(notes),
            }
        )

    return GradebookData(
        course=course,
        assignments=assignments,
        students=students,
        rows=rows,
        weights=active_weights,
    )


def get_gradebook_payload(
    db: Session,
    course_id: int,
    *,
    weights: dict[str, float | int | Decimal] | None = None,
) -> dict[str, Any]:
    """Return JSON payload matching frontend `GradebookResponse`."""
    data = build_gradebook_data(db, course_id, weights=weights)
    return {
        "course": _serialize_course(data.course),
        "assignments": [_serialize_assignment(a) for a in data.assignments],
        "rows": data.rows,
        "weights": {k: float(v) for k, v in data.weights.items()},
    }


def _apply_font(
    size: int = 11,
    *,
    bold: bool = False,
    italic: bool = False,
    color: str = "0F172A",
) -> Font:
    return Font(name=FONT_NAME, size=size, bold=bold, italic=italic, color=color)


def _setup_print_page(ws) -> None:
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.views.sheetView[0].showGridLines = True


def _write_utb_banner(ws, course: Course, total_cols: int, title_text: str) -> int:
    end_col = max(total_cols, 10)
    mid = max(4, end_col // 2)

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=mid)
    ws.cell(1, 1, "BỘ GIÁO DỤC VÀ ĐÀO TẠO").font = _apply_font(11, bold=False)
    ws.cell(1, 1).alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=mid)
    ws.cell(2, 1, "TRƯỜNG ĐẠI HỌC TÂY BẮC").font = _apply_font(11, bold=True)
    ws.cell(2, 1).alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells(start_row=1, start_column=mid + 1, end_row=1, end_column=end_col)
    ws.cell(1, mid + 1, "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM").font = _apply_font(11, bold=True)
    ws.cell(1, mid + 1).alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells(start_row=2, start_column=mid + 1, end_row=2, end_column=end_col)
    ws.cell(2, mid + 1, "Độc lập - Tự do - Hạnh phúc").font = _apply_font(11, italic=True)
    ws.cell(2, mid + 1).alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells(start_row=4, start_column=1, end_row=4, end_column=end_col)
    title_cell = ws.cell(4, 1, title_text)
    title_cell.font = _apply_font(14, bold=True, color="1E3A5F")
    title_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[4].height = 24

    info = f"Học phần: {sanitize_excel_text(course.fullname)} ({sanitize_excel_text(course.shortname)})"
    if course.semester:
        info += f"  |  {sanitize_excel_text(course.semester)}"
    ws.merge_cells(start_row=5, start_column=1, end_row=5, end_column=end_col)
    info_cell = ws.cell(5, 1, info)
    info_cell.font = _apply_font(11, italic=True)
    info_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[5].height = 18

    return 7


def _tbdqt_excel_formula(row_idx: int, weights: dict[str, Decimal]) -> str:
    """Build division-by-zero-safe Excel formula checking active denominator directly (M02)."""
    col_map = (
        ("attendance", "E"),
        ("homework", "F"),
        ("group", "G"),
        ("midterm", "H"),
    )
    num_terms: list[str] = []
    den_terms: list[str] = []
    for key, col in col_map:
        weight = weights[key]
        if weight > _ZERO:
            w_lit = _format_decimal_literal(weight)
            num_terms.append(f"IF(ISNUMBER({col}{row_idx}),{col}{row_idx}*{w_lit},0)")
            den_terms.append(f"IF(ISNUMBER({col}{row_idx}),{w_lit},0)")
    num = "+".join(num_terms)
    den = "+".join(den_terms)
    return f'=IF(({den})<=0,"",ROUND(({num})/({den}),2))'


def _write_dtp_sheet(ws, data: GradebookData) -> None:
    _setup_print_page(ws)
    header_row = _write_utb_banner(
        ws, data.course, len(DTP_HEADERS), "BẢNG ĐIỂM KIỂM TRA GIỮA KỲ VÀ BÀI TẬP"
    )
    ws.row_dimensions[header_row].height = 28
    for col_idx, text in enumerate(DTP_HEADERS, start=1):
        cell = ws.cell(header_row, col_idx, text)
        cell.font = _apply_font(11, bold=True, color="FFFFFF")
        cell.fill = _HEADER_FILL
        cell.border = _HEADER_BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    start_data_row = header_row + 1
    for idx, row in enumerate(data.rows, start=1):
        r = start_data_row + idx - 1
        student = row["student"]
        fill = _ZEBRA_FILL if idx % 2 == 0 else None
        values = [
            idx,
            sanitize_excel_text(student["mssv"]),
            sanitize_excel_text(student["full_name"]),
            sanitize_excel_text(student.get("class_group") or ""),
            row["attendance"],
            row["homework"],
            row["group"],
            row["midterm"],
            _tbdqt_excel_formula(r, data.weights),
            sanitize_excel_text(row["note"]),
        ]
        for col_idx, val in enumerate(values, start=1):
            cell = ws.cell(r, col_idx, val)
            cell.font = _apply_font(11, bold=(col_idx == 9))
            cell.border = _CELL_BORDER
            if fill is not None:
                cell.fill = fill
            if col_idx in (1, 2, 4, 5, 6, 7, 8, 9):
                cell.alignment = Alignment(horizontal="center", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            if col_idx in (5, 6, 7, 8, 9):
                cell.number_format = "0.00"
        ws.row_dimensions[r].height = 20

    # Summary average row
    if data.rows:
        end_data_row = start_data_row + len(data.rows) - 1
        avg_row = end_data_row + 1
        ws.merge_cells(start_row=avg_row, start_column=1, end_row=avg_row, end_column=4)
        label_cell = ws.cell(avg_row, 1, "Trung bình lớp")
        label_cell.font = _apply_font(11, bold=True)
        label_cell.alignment = Alignment(horizontal="right", vertical="center")
        for col_idx in range(1, 5):
            ws.cell(avg_row, col_idx).fill = _TOTAL_FILL
            ws.cell(avg_row, col_idx).border = _CELL_BORDER
        for col_idx in (5, 6, 7, 8, 9):
            col_letter = get_column_letter(col_idx)
            c = ws.cell(
                avg_row,
                col_idx,
                f'=IF(COUNT({col_letter}{start_data_row}:{col_letter}{end_data_row})=0,"",ROUND(AVERAGE({col_letter}{start_data_row}:{col_letter}{end_data_row}),2))',
            )
            c.font = _apply_font(11, bold=True)
            c.fill = _TOTAL_FILL
            c.border = _CELL_BORDER
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.number_format = "0.00"
        note_c = ws.cell(avg_row, 10, f"Sĩ số: {len(data.rows)} SV")
        note_c.font = _apply_font(10, italic=True)
        note_c.fill = _TOTAL_FILL
        note_c.border = _CELL_BORDER
        note_c.alignment = Alignment(horizontal="center", vertical="center")
        sig_row = avg_row + 2
    else:
        sig_row = start_data_row + 2

    # Signature block
    today = datetime.now(UTC)
    ws.merge_cells(start_row=sig_row, start_column=7, end_row=sig_row, end_column=10)
    date_cell = ws.cell(
        sig_row, 7, f"Sơn La, ngày {today.day:02d} tháng {today.month:02d} năm {today.year}"
    )
    date_cell.font = _apply_font(11, italic=True)
    date_cell.alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells(start_row=sig_row + 1, start_column=7, end_row=sig_row + 1, end_column=10)
    role_cell = ws.cell(sig_row + 1, 7, "GIẢNG VIÊN GIẢNG DẠY")
    role_cell.font = _apply_font(11, bold=True)
    role_cell.alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells(start_row=sig_row + 4, start_column=7, end_row=sig_row + 4, end_column=10)
    author_cell = ws.cell(sig_row + 4, 7, AUTHOR_NAME)
    author_cell.font = _apply_font(11, bold=True)
    author_cell.alignment = Alignment(horizontal="center", vertical="center")

    widths = [6, 14, 28, 16, 12, 12, 14, 12, 12, 34]
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width
    ws.freeze_panes = f"A{start_data_row}"


def _write_dd_sheet(ws, data: GradebookData) -> None:
    _setup_print_page(ws)
    assign_headers = [sanitize_excel_text(a.title) for a in data.assignments]
    headers = ["STT", "MÃ SV", "HỌ VÀ TÊN", "LỚP", *assign_headers, "TỔNG NỘP", "TỶ LỆ (%)", "ĐIỂM CC"]
    header_row = _write_utb_banner(
        ws, data.course, len(headers), "BẢNG THEO DÕI CHUYÊN CẦN & NỘP BÀI (0/1)"
    )
    ws.row_dimensions[header_row].height = 34
    for col_idx, text in enumerate(headers, start=1):
        cell = ws.cell(header_row, col_idx, text)
        cell.font = _apply_font(10, bold=True, color="FFFFFF")
        cell.fill = _HEADER_FILL
        cell.border = _HEADER_BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    start_data_row = header_row + 1
    n_assign = len(data.assignments)
    first_assign_col = 5
    last_assign_col = 4 + n_assign
    total_col = last_assign_col + 1
    ratio_col = total_col + 1
    cc_col = ratio_col + 1

    for idx, row in enumerate(data.rows, start=1):
        r = start_data_row + idx - 1
        student = row["student"]
        fill = _ZEBRA_FILL if idx % 2 == 0 else None

        base = [
            idx,
            sanitize_excel_text(student["mssv"]),
            sanitize_excel_text(student["full_name"]),
            sanitize_excel_text(student.get("class_group") or ""),
        ]
        for col_idx, val in enumerate(base, start=1):
            c = ws.cell(r, col_idx, val)
            c.font = _apply_font(11)
            c.border = _CELL_BORDER
            if fill is not None:
                c.fill = fill
            c.alignment = Alignment(
                horizontal="left" if col_idx == 3 else "center",
                vertical="center",
            )

        for offset, assign in enumerate(data.assignments):
            flag = row["submitted_flags"].get(str(assign.id), 0)
            c = ws.cell(r, first_assign_col + offset, flag)
            c.font = _apply_font(11, bold=bool(flag), color="166534" if flag else "94A3B8")
            c.border = _CELL_BORDER
            if fill is not None:
                c.fill = fill
            c.alignment = Alignment(horizontal="center", vertical="center")

        if n_assign > 0:
            start_let = get_column_letter(first_assign_col)
            end_let = get_column_letter(last_assign_col)
            sum_formula = f"=SUM({start_let}{r}:{end_let}{r})"
            ratio_formula = f"=ROUND({get_column_letter(total_col)}{r}/{n_assign}*100,1)"
            cc_formula = f"=ROUND({get_column_letter(total_col)}{r}/{n_assign}*10,2)"
        else:
            sum_formula = 0
            ratio_formula = None
            cc_formula = None

        for col_idx, val, num_fmt in (
            (total_col, sum_formula, "0"),
            (ratio_col, ratio_formula, "0.0"),
            (cc_col, cc_formula, "0.00"),
        ):
            c = ws.cell(r, col_idx, val)
            c.font = _apply_font(11, bold=(col_idx == cc_col))
            c.border = _CELL_BORDER
            if fill is not None:
                c.fill = fill
            c.alignment = Alignment(horizontal="center", vertical="center")
            if num_fmt:
                c.number_format = num_fmt

        ws.row_dimensions[r].height = 20

    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 28
    ws.column_dimensions["D"].width = 16
    for offset in range(n_assign):
        ws.column_dimensions[get_column_letter(first_assign_col + offset)].width = 14
    ws.column_dimensions[get_column_letter(total_col)].width = 12
    ws.column_dimensions[get_column_letter(ratio_col)].width = 12
    ws.column_dimensions[get_column_letter(cc_col)].width = 12
    ws.freeze_panes = f"E{start_data_row}"


def _write_all_sheet(ws, data: GradebookData) -> None:
    _setup_print_page(ws)
    assign_headers: list[str] = []
    for a in data.assignments:
        cap = _finite_decimal(a.max_grade)
        if cap is not None and cap > _ZERO:
            assign_headers.append(
                f"{sanitize_excel_text(a.title)}\n({a.category or 'homework'}, /{_format_decimal_literal(cap)})"
            )
        else:
            assign_headers.append(
                f"{sanitize_excel_text(a.title)}\n({a.category or 'homework'}, scale)"
            )
    headers = [
        "STT",
        "MÃ SV",
        "HỌ VÀ TÊN",
        "LỚP",
        *assign_headers,
        "CHUYÊN CẦN",
        "TB BÀI TẬP",
        "TB NHÓM",
        "GIỮA KỲ 1",
        "TBĐQT",
        "GHI CHÚ",
    ]
    header_row = _write_utb_banner(
        ws, data.course, len(headers), "BẢNG TỔNG HỢP CHI TIẾT ĐIỂM TẤT CẢ BÀI TẬP"
    )
    ws.row_dimensions[header_row].height = 38
    for col_idx, text in enumerate(headers, start=1):
        cell = ws.cell(header_row, col_idx, text)
        cell.font = _apply_font(10, bold=True, color="FFFFFF")
        cell.fill = _HEADER_FILL
        cell.border = _HEADER_BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    start_data_row = header_row + 1
    first_assign_col = 5
    summary_start = first_assign_col + len(data.assignments)

    for idx, row in enumerate(data.rows, start=1):
        r = start_data_row + idx - 1
        student = row["student"]
        zebra = _ZEBRA_FILL if idx % 2 == 0 else None

        base = [
            idx,
            sanitize_excel_text(student["mssv"]),
            sanitize_excel_text(student["full_name"]),
            sanitize_excel_text(student.get("class_group") or ""),
        ]
        for col_idx, val in enumerate(base, start=1):
            c = ws.cell(r, col_idx, val)
            c.font = _apply_font(11)
            c.border = _CELL_BORDER
            if zebra is not None:
                c.fill = zebra
            c.alignment = Alignment(
                horizontal="left" if col_idx == 3 else "center",
                vertical="center",
            )

        for offset, assign in enumerate(data.assignments):
            key = str(assign.id)
            score = row["scores"].get(key)
            status = row["statuses"].get(key, "ungraded")
            c = ws.cell(r, first_assign_col + offset, score)
            c.font = _apply_font(11)
            c.border = _CELL_BORDER
            fill = _STATUS_FILLS.get(status, zebra)
            if fill is not None:
                c.fill = fill
            c.alignment = Alignment(horizontal="center", vertical="center")
            if score is not None:
                c.number_format = "0.00"

        summary_vals = [
            row["attendance"],
            row["homework"],
            row["group"],
            row["midterm"],
            row["tbdqt"],
            sanitize_excel_text(row["note"]),
        ]
        for offset, val in enumerate(summary_vals):
            col_idx = summary_start + offset
            c = ws.cell(r, col_idx, val)
            c.font = _apply_font(11, bold=(offset == 4))
            c.border = _CELL_BORDER
            if zebra is not None:
                c.fill = zebra
            c.alignment = Alignment(
                horizontal="left" if offset == 5 else "center",
                vertical="center",
                wrap_text=(offset == 5),
            )
            if offset < 5:
                c.number_format = "0.00"

        ws.row_dimensions[r].height = 20

    # Color status legend at bottom
    legend_row = start_data_row + len(data.rows) + 1
    ws.cell(legend_row, 1, "Chú thích màu:").font = _apply_font(10, bold=True)
    for idx_leg, (code, label) in enumerate(
        (
            ("synced", "Đã đẩy LMS"),
            ("approved", "Đã duyệt"),
            ("ai_draft", "Nháp AI (chưa duyệt)"),
        ),
        start=2,
    ):
        cell = ws.cell(legend_row, idx_leg + 1, label)
        cell.font = _apply_font(10)
        cell.fill = _STATUS_FILLS[code]
        cell.border = _CELL_BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center")

    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 28
    ws.column_dimensions["D"].width = 16
    for offset in range(len(data.assignments)):
        ws.column_dimensions[get_column_letter(first_assign_col + offset)].width = 16
    for offset, width in enumerate((12, 12, 12, 12, 12, 34)):
        ws.column_dimensions[get_column_letter(summary_start + offset)].width = width
    ws.freeze_panes = f"E{start_data_row}"


def export_utb_excel_bytes(
    db: Session,
    course_id: int,
    *,
    weights: dict[str, float | int | Decimal] | None = None,
) -> tuple[bytes, str]:
    """Generate official UTB 3-sheet `.xlsx` workbook bytes and course shortname."""
    data = build_gradebook_data(db, course_id, weights=weights)

    wb = Workbook()
    # Mandatory author metadata per AGENTS.md and T17 acceptance criteria
    wb.properties.creator = AUTHOR_NAME
    wb.properties.lastModifiedBy = AUTHOR_NAME
    wb.properties.title = sanitize_excel_text(f"Bảng điểm UTB - {data.course.shortname}")
    wb.properties.subject = sanitize_excel_text(data.course.fullname)

    ws_dtp = wb.active
    ws_dtp.title = "DTP"
    ws_dd = wb.create_sheet(title="DD")
    ws_all = wb.create_sheet(title="All")

    _write_dtp_sheet(ws_dtp, data)
    _write_dd_sheet(ws_dd, data)
    _write_all_sheet(ws_all, data)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), data.course.shortname
