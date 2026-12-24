"""Unit & regression tests for T10 file & image preprocessor (mock data only)."""

from __future__ import annotations

import hashlib
import zipfile
from io import BytesIO
from pathlib import Path

import pymupdf
import pytest
from docx import Document as DocxDocument
from docx.shared import Inches
from PIL import Image, ImageDraw

from app.services.file_preprocessor import (
    inspect_and_extract_zip,
    preprocess_docx,
    preprocess_image,
    preprocess_pdf,
    preprocess_submission_file,
    preprocess_text_file,
    strip_html_safely,
)


def _make_sample_image_bytes(size: tuple[int, int] = (400, 200), fmt: str = "PNG") -> bytes:
    img = Image.new("RGB", size, (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, size[0] - 20, size[1] - 20], outline=(30, 30, 30), width=4)
    buf = BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def test_preprocess_image_exif_rotate_resize_and_rgba(tmp_path: Path) -> None:
    # Oversized portrait image saved sideways with EXIF Orientation=6 (rotate 90 CW)
    src = tmp_path / "handwriting.jpg"
    img = Image.new("RGB", (3000, 1500), (240, 240, 240))
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: Rotate 90 CW -> displayed 1500 x 3000
    img.save(src, format="JPEG", exif=exif)

    out_dir = tmp_path / "out"
    result = preprocess_image(src, out_dir, max_dimension=1024)

    assert result.path.is_file()
    assert result.mime_type == "image/jpeg"
    assert max(result.width, result.height) == 1024
    # After EXIF transpose, height must exceed width
    assert result.height > result.width

    # RGBA PNG flattened onto white background without error
    rgba_src = tmp_path / "transparent.png"
    rgba = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
    rgba.save(rgba_src, format="PNG")
    rgba_res = preprocess_image(rgba_src, out_dir)
    assert rgba_res.mime_type == "image/png"
    with Image.open(rgba_res.path) as checked:
        assert checked.mode == "RGB"
        assert checked.getpixel((0, 0)) == (255, 255, 255)


def test_preprocess_pdf_renders_pages_and_truncates(tmp_path: Path) -> None:
    pdf_path = tmp_path / "essay.pdf"
    doc = pymupdf.open()
    for i in range(4):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 72), f"Trang thu {i + 1} - 2023a0001")
    doc.save(str(pdf_path))
    doc.close()

    res = preprocess_pdf(pdf_path, tmp_path / "pdf_out", max_pages=2, max_dimension=1024)
    assert res.kind == "pdf"
    assert len(res.images) == 2
    assert res.truncated_pages == 2
    assert any("2 trang đầu" in w for w in res.warnings)
    assert "Trang thu 1" in res.text_content
    assert "Trang thu 3" not in res.text_content
    for img in res.images:
        assert img.path.is_file()
        assert max(img.width, img.height) <= 1024


def test_preprocess_docx_paragraphs_tables_and_media(tmp_path: Path) -> None:
    docx_path = tmp_path / "baocao.docx"
    doc = DocxDocument()
    doc.add_paragraph("Câu 1: Trình bày phép biến đổi Z")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "n"
    table.cell(0, 1).text = "x[n]"
    table.cell(1, 0).text = "0"
    table.cell(1, 1).text = "1"
    img_buf = BytesIO(_make_sample_image_bytes((320, 180), "PNG"))
    doc.add_picture(img_buf, width=Inches(2))
    doc.save(str(docx_path))

    res = preprocess_docx(docx_path, tmp_path / "docx_out")
    assert res.kind == "docx"
    assert "Câu 1: Trình bày phép biến đổi Z" in res.text_content
    assert "| n | x[n] |" in res.text_content
    assert "| 0 | 1 |" in res.text_content
    assert res.text_content.index("Câu 1") < res.text_content.index("| n | x[n] |")
    assert len(res.images) == 1
    assert res.images[0].path.is_file()


def test_strip_html_and_text_encoding_fallback(tmp_path: Path) -> None:
    html = (
        "<!-- secret comment --><script>alert(1)</script><style>.x{color:red}</style>"
        "<p>Bài làm của <b>Nguyễn Văn A</b></p><p>Dòng 2<br>Dòng 3</p>"
    )
    cleaned = strip_html_safely(html)
    assert "alert(1)" not in cleaned
    assert "secret comment" not in cleaned
    assert "color:red" not in cleaned
    assert "Nguyễn Văn A" in cleaned
    assert "Dòng 2\nDòng 3" in cleaned

    # cp1258 encoded Vietnamese text file
    cp_file = tmp_path / "code.asm"
    cp_file.write_bytes("; Ghi chú\nMOV AX, 1\n".encode("cp1258"))
    res = preprocess_text_file(cp_file)
    assert res.kind == "text"
    assert "MOV AX, 1" in res.text_content
    assert "Ghi chú" in res.text_content

    html_file = tmp_path / "onlinetext.html"
    html_file.write_text(html, encoding="utf-8")
    html_res = preprocess_text_file(html_file, is_html=True)
    assert html_res.kind == "html"
    assert "alert(1)" not in html_res.text_content


def test_inspect_and_extract_zip_safety_and_duplicates(tmp_path: Path) -> None:
    zip_path = tmp_path / "student.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("report.pdf", b"first")
        zf.writestr("report.pdf", b"last")
        zf.writestr("../../escape.txt", b"bad")
        zf.writestr("/etc/passwd", b"bad")
        zf.writestr("C:/Windows/win.ini", b"bad")
        zf.writestr("safe.txt:hidden_stream", b"bad")

        symlink_info = zipfile.ZipInfo("link_to_secret")
        symlink_info.external_attr = (0o120777) << 16
        zf.writestr(symlink_info, b"/etc/shadow")

    out_dir = tmp_path / "zip_out"
    report = inspect_and_extract_zip(zip_path, out_dir)
    assert len(report.extracted_files) == 2
    assert [f.local_path.read_bytes() for f in report.extracted_files] == [b"first", b"last"]
    for item in report.extracted_files:
        assert hashlib.sha256(item.local_path.read_bytes()).hexdigest() == item.sha256
    assert len(report.rejected_entries) == 5
    assert not (tmp_path / "escape.txt").exists()

    # Limits enforced cleanly
    with pytest.raises(ValueError, match="số entry"):
        inspect_and_extract_zip(zip_path, tmp_path / "lim1", max_entries=2)
    with pytest.raises(ValueError, match="vượt giới hạn"):
        inspect_and_extract_zip(zip_path, tmp_path / "lim2", max_file_bytes=3)


def test_dispatch_and_containment_guards(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")

    with pytest.raises(ValueError, match="ngoài thư mục"):
        preprocess_submission_file(outside, tmp_path / "out", allowed_root=allowed)

    unsupported = allowed / "archive.rar"
    unsupported.write_bytes(b"Rar!")
    res = preprocess_submission_file(unsupported, tmp_path / "out", allowed_root=allowed)
    assert res.kind == "unsupported"
    assert res.warnings
