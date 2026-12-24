"""File & image preprocessing pipeline for AI grading (T10).

Supports:
- Images (`.png`, `.jpg`, `.jpeg`, `.webp`): EXIF auto-rotate, resize <= 2048px,
  subtle contrast enhancement for handwriting, token-efficient PNG/JPEG output.
- PDF (`.pdf`): PyMuPDF page rendering to PNG (default cap: 15 pages) + text extraction.
- Word (`.docx`): ordered paragraph + table extraction + embedded media extraction
  (read safely by exact `ZipInfo` index with byte/count limits).
- HTML / Text / Code (`.html`, `.htm`, `.asm`, `.txt`, `.py`, `.c`, ...):
  UTF-8 with `cp1258`/`latin-1` fallback and safe HTML stripping.
- ZIP archives (`.zip`): traversal/symlink/encryption/bomb checks + atomic staging
  using exact `ZipInfo` index reads and collision-proof safe disk filenames.
"""

from __future__ import annotations

import codecs
import hashlib
import os
import re
import shutil
import stat
import unicodedata
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from typing import Literal
from uuid import uuid4

import pymupdf
from bs4 import BeautifulSoup, Comment
from docx import Document as DocxDocument
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
from PIL import Image, ImageEnhance, ImageOps, UnidentifiedImageError

DEFAULT_MAX_IMAGE_DIM = 2048
DEFAULT_CONTRAST_FACTOR = 1.15
DEFAULT_JPEG_QUALITY = 85
DEFAULT_MAX_PDF_PAGES = 15
DEFAULT_MAX_TEXT_BYTES = 5 * 1024 * 1024
DEFAULT_MAX_ZIP_ENTRIES = 500
DEFAULT_MAX_ZIP_FILE_BYTES = 25 * 1024 * 1024
DEFAULT_MAX_ZIP_TOTAL_BYTES = 100 * 1024 * 1024
DEFAULT_MAX_DOCX_IMAGES = 20
DEFAULT_MAX_DOCX_ENTRIES = 500
DEFAULT_MAX_DOCX_FILE_BYTES = 25 * 1024 * 1024
DEFAULT_MAX_DOCX_TOTAL_BYTES = 100 * 1024 * 1024
_READ_CHUNK_BYTES = 64 * 1024

IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
HTML_EXTENSIONS = frozenset({".html", ".htm"})
TEXT_EXTENSIONS = frozenset(
    {".asm", ".txt", ".py", ".c", ".h", ".cpp", ".cc", ".js", ".ts", ".md", ".csv", ".json"}
)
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
_BLOCK_HTML_TAGS = frozenset({"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "pre"})
_STRIP_HTML_TAGS = ("script", "style", "noscript", "svg", "iframe", "object", "embed")

PreprocessKind = Literal["image", "pdf", "docx", "html", "text", "zip", "unsupported"]


@dataclass
class PreprocessedImage:
    path: Path
    mime_type: str
    width: int
    height: int
    page_index: int
    source_name: str

    def to_dict(self) -> dict:
        data = asdict(self)
        data["path"] = str(self.path)
        return data


@dataclass
class ZipExtractedFile:
    original_filename: str
    local_path: Path
    size: int
    sha256: str


@dataclass
class ZipInspectionReport:
    safe_entries: list[str] = field(default_factory=list)
    rejected_entries: list[str] = field(default_factory=list)
    extracted_files: list[ZipExtractedFile] = field(default_factory=list)


@dataclass
class PreprocessedDocument:
    source_path: Path
    kind: PreprocessKind
    text_content: str = ""
    images: list[PreprocessedImage] = field(default_factory=list)
    extracted_files: list[ZipExtractedFile] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    truncated_pages: int = 0

    def to_dict(self) -> dict:
        return {
            "source_path": str(self.source_path),
            "kind": self.kind,
            "text_content": self.text_content,
            "images": [img.to_dict() for img in self.images],
            "extracted_files": [
                {
                    "original_filename": f.original_filename,
                    "local_path": str(f.local_path),
                    "size": f.size,
                    "sha256": f.sha256,
                }
                for f in self.extracted_files
            ],
            "warnings": list(self.warnings),
            "truncated_pages": self.truncated_pages,
        }


def _is_reparse_point(path: Path) -> bool:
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


def _ensure_within_root(path: Path, root: Path) -> Path:
    if _is_reparse_point(path):
        raise ValueError(f"Từ chối truy cập symlink/junction không an toàn: {path}")
    root_real = os.path.realpath(root)
    target_real = os.path.realpath(path)
    try:
        common = os.path.commonpath([root_real, target_real])
    except ValueError as exc:
        raise ValueError(f"Đường dẫn nằm ngoài thư mục cho phép: {path}") from exc
    if common != root_real:
        raise ValueError(f"Đường dẫn nằm ngoài thư mục cho phép: {path}")
    return Path(target_real)


def _safe_cache_name(source_label: str, suffix: str, *, key_extra: str = "") -> str:
    clean_suffix = re.sub(r"[^a-z0-9.]", "", suffix.lower())[:12]
    if clean_suffix and not clean_suffix.startswith("."):
        clean_suffix = f".{clean_suffix}"
    stem = Path(source_label.replace("\\", "/")).stem
    ascii_stem = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("._-") or "file"
    if ascii_stem.upper() in _WINDOWS_RESERVED_STEMS:
        ascii_stem = f"_{ascii_stem}"
    digest = hashlib.sha256(f"{source_label}\0{key_extra}".encode()).hexdigest()[:16]
    max_stem = max(8, 80 - len(digest) - 1 - len(clean_suffix))
    short_stem = ascii_stem[:max_stem].rstrip("._-") or "file"
    return f"{digest}_{short_stem}{clean_suffix}"


def _decode_text_bytes(raw: bytes, *, truncated: bool = False) -> str:
    """Decode text bytes cleanly; preserve complete UTF-8 prefix when truncated (M02)."""
    if truncated:
        encoding = "utf-8-sig" if raw.startswith(codecs.BOM_UTF8) else "utf-8"
        decoder = codecs.getincrementaldecoder(encoding)(errors="strict")
        try:
            return decoder.decode(raw, final=False)
        except UnicodeDecodeError:
            pass
    for encoding in ("utf-8-sig", "utf-8", "cp1258", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        with NamedTemporaryFile(dir=target.parent, delete=False) as handle:
            temp_path = Path(handle.name)
            handle.write(data)
        temp_path.replace(target)
        temp_path = None
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _file_matches_digest(path: Path, expected_size: int, expected_sha256: str) -> bool:
    if _is_reparse_point(path) or not path.is_file():
        return False
    try:
        if path.stat().st_size != expected_size:
            return False
        return hashlib.sha256(path.read_bytes()).hexdigest() == expected_sha256
    except OSError:
        return False


def strip_html_safely(html: str) -> str:
    """Strip unsafe HTML tags/comments and return readable plain text."""
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
        comment.extract()
    for tag in soup.find_all(_STRIP_HTML_TAGS):
        tag.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for block in soup.find_all(_BLOCK_HTML_TAGS):
        block.append("\n")
    text = soup.get_text()
    lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in text.splitlines()]
    compact = "\n".join(line for line in lines if line)
    return unicodedata.normalize("NFC", compact)


def _flatten_to_rgb(img: Image.Image) -> Image.Image:
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[-1])
        return background
    if img.mode != "RGB":
        return img.convert("RGB")
    return img


def preprocess_image(
    source_path: Path,
    output_dir: Path,
    *,
    max_dimension: int = DEFAULT_MAX_IMAGE_DIM,
    contrast_factor: float = DEFAULT_CONTRAST_FACTOR,
    jpeg_quality: int = DEFAULT_JPEG_QUALITY,
    output_format: Literal["auto", "png", "jpeg"] = "auto",
    page_index: int = 0,
    source_name: str | None = None,
) -> PreprocessedImage:
    """EXIF-transpose, resize <= `max_dimension`, enhance contrast, and save optimized image."""
    output_dir.mkdir(parents=True, exist_ok=True)
    label = source_name or source_path.name

    try:
        with Image.open(source_path) as raw_img:
            img = ImageOps.exif_transpose(raw_img)
            img = _flatten_to_rgb(img)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError(f"Không thể xử lý ảnh '{label}': {exc}") from exc

    width, height = img.size
    longest = max(width, height)
    if longest > max_dimension:
        scale = max_dimension / float(longest)
        new_size = (max(1, round(width * scale)), max(1, round(height * scale)))
        img = img.resize(new_size, Image.Resampling.LANCZOS)

    if contrast_factor != 1.0:
        img = ImageEnhance.Contrast(img).enhance(contrast_factor)

    chosen_format = output_format
    if chosen_format == "auto":
        label_ext = Path(label.replace("\\", "/")).suffix.lower()
        src_ext = source_path.suffix.lower()
        chosen_format = "png" if (label_ext or src_ext) == ".png" else "jpeg"

    raw_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()
    # H01: include every output-affecting parameter in the cache filename key.
    cache_key = (
        f"img:{page_index}:{raw_hash}:d={max_dimension}:c={contrast_factor}"
        f":f={chosen_format}:q={jpeg_quality if chosen_format == 'jpeg' else 0}"
    )
    if chosen_format == "png":
        ext = ".png"
        mime = "image/png"
        out_path = output_dir / _safe_cache_name(label, ext, key_extra=cache_key)
        save_kwargs = {"format": "PNG", "optimize": True}
    else:
        ext = ".jpg"
        mime = "image/jpeg"
        out_path = output_dir / _safe_cache_name(label, ext, key_extra=cache_key)
        save_kwargs = {"format": "JPEG", "quality": jpeg_quality, "optimize": True}

    temp_path: Path | None = None
    try:
        with NamedTemporaryFile(dir=output_dir, suffix=ext, delete=False) as handle:
            temp_path = Path(handle.name)
        img.save(temp_path, **save_kwargs)
        temp_path.replace(out_path)
        temp_path = None
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)

    return PreprocessedImage(
        path=out_path,
        mime_type=mime,
        width=img.size[0],
        height=img.size[1],
        page_index=page_index,
        source_name=label,
    )


def preprocess_pdf(
    source_path: Path,
    output_dir: Path,
    *,
    max_pages: int = DEFAULT_MAX_PDF_PAGES,
    max_dimension: int = DEFAULT_MAX_IMAGE_DIM,
    source_name: str | None = None,
) -> PreprocessedDocument:
    """Render up to `max_pages` PDF pages to PNG and extract selectable text."""
    output_dir.mkdir(parents=True, exist_ok=True)
    label = source_name or source_path.name
    label_stem = Path(label.replace("\\", "/")).stem or source_path.stem
    doc = pymupdf.open(source_path)
    images: list[PreprocessedImage] = []
    text_parts: list[str] = []
    warnings: list[str] = []
    truncated = 0

    try:
        total_pages = doc.page_count
        limit = max(0, min(total_pages, max_pages))
        if total_pages > limit:
            truncated = total_pages - limit
            warnings.append(
                f"PDF có {total_pages} trang; chỉ xử lý {limit} trang đầu để giới hạn token."
            )

        pdf_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()[:16]
        for idx in range(limit):
            page = doc.load_page(idx)
            rect = page.rect
            longest_pt = max(rect.width, rect.height, 1.0)
            scale = min(2.0, max(1.0, max_dimension / longest_pt))
            if longest_pt * scale > max_dimension:
                scale = max_dimension / longest_pt
            matrix = pymupdf.Matrix(scale, scale)
            pix = page.get_pixmap(matrix=matrix, alpha=False)

            # H01: key rendered PNG by content hash, page index, max_dimension, and page cap.
            out_name = _safe_cache_name(
                f"{label_stem}_page_{idx + 1}",
                ".png",
                key_extra=f"pdf:{pdf_hash}:{idx}:d={max_dimension}:p={limit}",
            )
            out_path = output_dir / out_name
            _atomic_write_bytes(out_path, pix.tobytes("png"))
            images.append(
                PreprocessedImage(
                    path=out_path,
                    mime_type="image/png",
                    width=pix.width,
                    height=pix.height,
                    page_index=idx,
                    source_name=f"{label}#page={idx + 1}",
                )
            )
            page_text = (page.get_text("text") or "").strip()
            if page_text:
                text_parts.append(f"--- Trang {idx + 1} ---\n{page_text}")
    finally:
        doc.close()

    return PreprocessedDocument(
        source_path=source_path,
        kind="pdf",
        text_content=unicodedata.normalize("NFC", "\n\n".join(text_parts)),
        images=images,
        warnings=warnings,
        truncated_pages=truncated,
    )


def _is_safe_zip_member(info: zipfile.ZipInfo) -> tuple[bool, str | None]:
    # Reject symlinks inside ZIP archives.
    unix_mode = info.external_attr >> 16
    if unix_mode and stat.S_ISLNK(unix_mode):
        return False, "symlink"
    normalized = info.filename.replace("\\", "/")
    if normalized.startswith(("/", "\\")):
        return False, "absolute_path"
    if re.match(r"^[A-Za-z]:", normalized):
        return False, "drive_path"
    parts = PurePosixPath(normalized).parts
    if ".." in parts:
        return False, "path_traversal"
    if any(":" in p for p in parts):
        return False, "alternate_data_stream"
    return True, None


def _display_rel_filename(name: str) -> str:
    raw = unicodedata.normalize("NFC", name.replace("\\", "/"))
    raw = re.sub(r"[\x00-\x1f]", "_", raw)
    parts = [p for p in PurePosixPath(raw).parts if p not in ("", "/", ".", "..")]
    return "/".join(parts) if parts else "unnamed_file"


def _read_zip_info_limited(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    *,
    max_file_bytes: int,
    max_total_bytes: int,
    total_read_so_far: int,
) -> bytes:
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
                    f"Tệp '{info.filename}' trong ZIP vượt giới hạn ({max_file_bytes} bytes)."
                )
            if total_read_so_far + member_bytes > max_total_bytes:
                raise ValueError(
                    f"Tổng dung lượng giải nén ZIP vượt giới hạn ({max_total_bytes} bytes)."
                )
            chunks.append(chunk)
    return b"".join(chunks)


def inspect_and_extract_zip(
    zip_path: Path,
    output_dir: Path,
    *,
    max_entries: int = DEFAULT_MAX_ZIP_ENTRIES,
    max_file_bytes: int = DEFAULT_MAX_ZIP_FILE_BYTES,
    max_total_bytes: int = DEFAULT_MAX_ZIP_TOTAL_BYTES,
) -> ZipInspectionReport:
    """Safely validate and extract a student ZIP archive using exact ZipInfo entries."""
    output_dir.mkdir(parents=True, exist_ok=True)
    report = ZipInspectionReport()
    staging_dir = output_dir / f".staging_{uuid4().hex}"
    staging_dir.mkdir(parents=True, exist_ok=False)
    staged: list[tuple[Path, Path, str, int, str]] = []
    promoted: list[Path] = []
    total_bytes = 0

    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > max_entries:
                raise ValueError(
                    f"ZIP vượt giới hạn số entry ({len(infos)} > {max_entries})."
                )
            for idx, info in enumerate(infos):
                if info.is_dir():
                    continue
                if info.flag_bits & 0x1:
                    raise ValueError(
                        f"ZIP chứa mục được mã hóa mật khẩu: {info.filename}"
                    )
                is_safe, reason = _is_safe_zip_member(info)
                if not is_safe:
                    report.rejected_entries.append(f"{info.filename} ({reason})")
                    continue

                raw = _read_zip_info_limited(
                    zf,
                    info,
                    max_file_bytes=max_file_bytes,
                    max_total_bytes=max_total_bytes,
                    total_read_so_far=total_bytes,
                )
                total_bytes += len(raw)
                display_name = _display_rel_filename(info.filename)
                digest = hashlib.sha256(raw).hexdigest()
                suffix = Path(PurePosixPath(display_name).name).suffix
                disk_name = _safe_cache_name(
                    display_name, suffix, key_extra=f"{idx}:{digest}"
                )
                staged_path = staging_dir / f"{uuid4().hex}_{disk_name}"
                staged_path.write_bytes(raw)
                final_path = output_dir / disk_name
                _ensure_within_root(final_path, output_dir)
                staged.append((staged_path, final_path, display_name, len(raw), digest))
                report.safe_entries.append(display_name)

        for staged_path, final_path, display_name, size, digest in staged:
            if final_path.exists():
                # H02: reuse cached file ONLY when regular file inside root matches size & SHA-256.
                _ensure_within_root(final_path, output_dir)
                if _file_matches_digest(final_path, size, digest):
                    staged_path.unlink(missing_ok=True)
                else:
                    staged_path.replace(final_path)
            else:
                shutil.move(str(staged_path), str(final_path))
                promoted.append(final_path)
            report.extracted_files.append(
                ZipExtractedFile(
                    original_filename=display_name,
                    local_path=final_path,
                    size=size,
                    sha256=digest,
                )
            )
        return report
    except Exception:
        for created in promoted:
            created.unlink(missing_ok=True)
        raise
    finally:
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)


def _validate_docx_package(
    source_path: Path,
    *,
    max_entries: int,
    max_file_bytes: int,
    max_total_bytes: int,
) -> None:
    """M01: Inspect and stream-verify the entire DOCX ZIP (incl. XML) BEFORE opening DocxDocument."""
    total_bytes = 0
    with zipfile.ZipFile(source_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > max_entries:
            raise ValueError(
                f"DOCX vượt giới hạn số entry ({len(infos)} > {max_entries})."
            )
        for info in infos:
            if info.is_dir():
                continue
            if info.flag_bits & 0x1:
                raise ValueError(f"DOCX chứa mục được mã hóa mật khẩu: {info.filename}")
            is_safe, reason = _is_safe_zip_member(info)
            if not is_safe:
                raise ValueError(
                    f"DOCX chứa đường dẫn không an toàn: {info.filename} ({reason})"
                )
            raw = _read_zip_info_limited(
                zf,
                info,
                max_file_bytes=max_file_bytes,
                max_total_bytes=max_total_bytes,
                total_read_so_far=total_bytes,
            )
            total_bytes += len(raw)


def preprocess_docx(
    source_path: Path,
    output_dir: Path,
    *,
    max_images: int = DEFAULT_MAX_DOCX_IMAGES,
    max_dimension: int = DEFAULT_MAX_IMAGE_DIM,
    max_image_bytes: int = DEFAULT_MAX_ZIP_FILE_BYTES,
    max_entries: int = DEFAULT_MAX_DOCX_ENTRIES,
    max_file_bytes: int = DEFAULT_MAX_DOCX_FILE_BYTES,
    max_total_bytes: int = DEFAULT_MAX_DOCX_TOTAL_BYTES,
    source_name: str | None = None,
) -> PreprocessedDocument:
    """Extract ordered paragraphs/tables and embedded images from a `.docx` file."""
    output_dir.mkdir(parents=True, exist_ok=True)
    label = source_name or source_path.name
    # M01: Validate full archive before invoking python-docx parser.
    _validate_docx_package(
        source_path,
        max_entries=max_entries,
        max_file_bytes=max_file_bytes,
        max_total_bytes=max_total_bytes,
    )
    doc = DocxDocument(str(source_path))
    blocks: list[str] = []
    warnings: list[str] = []

    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            para = Paragraph(child, doc)
            text = para.text.strip()
            if text:
                blocks.append(text)
        elif isinstance(child, CT_Tbl):
            table = Table(child, doc)
            rows_md: list[str] = []
            for row in table.rows:
                cells = [re.sub(r"\s+", " ", cell.text.strip()) for cell in row.cells]
                rows_md.append("| " + " | ".join(cells) + " |")
            if rows_md:
                blocks.append("\n".join(rows_md))

    images: list[PreprocessedImage] = []
    temp_dir = output_dir / f".docx_media_{uuid4().hex}"
    try:
        temp_dir.mkdir(parents=True, exist_ok=False)
        with zipfile.ZipFile(source_path, "r") as zf:
            media_infos = [
                (idx, info)
                for idx, info in enumerate(zf.infolist())
                if not info.is_dir()
                and info.filename.replace("\\", "/").startswith("word/media/")
                and Path(info.filename).suffix.lower() in IMAGE_EXTENSIONS
            ]
            if len(media_infos) > max_images:
                warnings.append(
                    f"DOCX có {len(media_infos)} ảnh nhúng; chỉ xử lý {max_images} ảnh đầu."
                )
                media_infos = media_infos[:max_images]

            total_media_bytes = 0
            for out_idx, (_zip_idx, info) in enumerate(media_infos):
                is_safe, reason = _is_safe_zip_member(info)
                if not is_safe:
                    warnings.append(f"Bỏ qua ảnh nhúng không an toàn: {info.filename} ({reason})")
                    continue
                raw = _read_zip_info_limited(
                    zf,
                    info,
                    max_file_bytes=max_image_bytes,
                    max_total_bytes=DEFAULT_MAX_ZIP_TOTAL_BYTES,
                    total_read_so_far=total_media_bytes,
                )
                total_media_bytes += len(raw)
                raw_path = temp_dir / _safe_cache_name(
                    Path(info.filename).name,
                    Path(info.filename).suffix,
                    key_extra=str(out_idx),
                )
                raw_path.write_bytes(raw)
                try:
                    processed = preprocess_image(
                        raw_path,
                        output_dir,
                        max_dimension=max_dimension,
                        page_index=out_idx,
                        source_name=f"{label}#media={Path(info.filename).name}",
                    )
                    images.append(processed)
                except ValueError as exc:
                    warnings.append(str(exc))
    finally:
        if temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)

    return PreprocessedDocument(
        source_path=source_path,
        kind="docx",
        text_content=unicodedata.normalize("NFC", "\n\n".join(blocks)),
        images=images,
        warnings=warnings,
    )


def preprocess_text_file(
    source_path: Path,
    *,
    is_html: bool = False,
    max_bytes: int = DEFAULT_MAX_TEXT_BYTES,
) -> PreprocessedDocument:
    """Read text/code/HTML with UTF-8 -> cp1258 -> latin-1 fallback and byte limit."""
    with source_path.open("rb") as handle:
        raw = handle.read(max_bytes + 1)
    warnings: list[str] = []
    truncated = len(raw) > max_bytes
    if truncated:
        raw = raw[:max_bytes]
        warnings.append(f"Tệp văn bản vượt giới hạn {max_bytes} bytes và đã được cắt bớt.")
    decoded = _decode_text_bytes(raw, truncated=truncated)
    text_content = strip_html_safely(decoded) if is_html else unicodedata.normalize("NFC", decoded)
    return PreprocessedDocument(
        source_path=source_path,
        kind="html" if is_html else "text",
        text_content=text_content,
        warnings=warnings,
    )


def preprocess_submission_file(
    source_path: str | Path,
    output_dir: str | Path,
    *,
    allowed_root: str | Path | None = None,
    original_filename: str | None = None,
    max_dimension: int = DEFAULT_MAX_IMAGE_DIM,
    max_pdf_pages: int = DEFAULT_MAX_PDF_PAGES,
) -> PreprocessedDocument:
    """Dispatch preprocessing cleanly by file extension with containment guards.

    `original_filename` is used ONLY for extension detection and display labels when
    reading extensionless content-addressed cache paths from T06 (B01); it is never
    used to open files, construct output paths, or bypass `allowed_root`.
    """
    src = Path(source_path)
    out = Path(output_dir)
    if _is_reparse_point(src):
        raise ValueError(f"Từ chối tệp đầu vào là symlink/junction: {src}")
    if allowed_root is not None:
        src = _ensure_within_root(src, Path(allowed_root))
    if not src.is_file():
        raise FileNotFoundError(f"Không tìm thấy tệp đầu vào: {src}")

    display_label = (
        _display_rel_filename(original_filename) if original_filename else src.name
    )
    ext = src.suffix.lower()
    if not ext and original_filename:
        ext = Path(PurePosixPath(display_label).name).suffix.lower()

    if ext in IMAGE_EXTENSIONS:
        img = preprocess_image(
            src, out, max_dimension=max_dimension, source_name=display_label
        )
        return PreprocessedDocument(source_path=src, kind="image", images=[img])
    if ext == ".pdf":
        return preprocess_pdf(
            src,
            out,
            max_pages=max_pdf_pages,
            max_dimension=max_dimension,
            source_name=display_label,
        )
    if ext == ".docx":
        return preprocess_docx(
            src, out, max_dimension=max_dimension, source_name=display_label
        )
    if ext in HTML_EXTENSIONS:
        return preprocess_text_file(src, is_html=True)
    if ext in TEXT_EXTENSIONS:
        return preprocess_text_file(src, is_html=False)
    if ext == ".zip":
        report = inspect_and_extract_zip(src, out)
        warnings = [f"Đã loại bỏ mục ZIP không an toàn: {item}" for item in report.rejected_entries]
        return PreprocessedDocument(
            source_path=src,
            kind="zip",
            extracted_files=report.extracted_files,
            warnings=warnings,
        )
    return PreprocessedDocument(
        source_path=src,
        kind="unsupported",
        warnings=[f"Định dạng chưa được hỗ trợ tự động: '{ext or display_label}'."],
    )
