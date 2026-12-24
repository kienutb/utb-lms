"""Unit & regression tests for T10 file & image preprocessor (mock data only).

Covers codex-m1 review findings: B01, H01, H02, M01, M02, L01.
"""

from __future__ import annotations

import codecs
import hashlib
import zipfile
from io import BytesIO
from pathlib import Path

import pymupdf
import pytest
from docx import Document as DocxDocument
from docx.shared import Inches
from PIL import Image, ImageDraw

import app.services.file_preprocessor as fp
from app.services.file_preprocessor import (
    inspect_and_extract_zip,
    preprocess_docx,
    preprocess_image,
    preprocess_pdf,
    preprocess_submission_file,
    preprocess_text_file,
    strip_html_safely,
)

AUTHOR_NAME = "Phan Trung Kiên"


def _make_sample_image_bytes(size: tuple[int, int] = (400, 200), fmt: str = "PNG") -> bytes:
    img = Image.new("RGB", size, (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, size[0] - 20, size[1] - 20], outline=(30, 30, 30), width=4)
    buf = BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _create_sample_pdf(path: Path, page_count: int = 4) -> None:
    doc = pymupdf.open()
    doc.set_metadata({"author": AUTHOR_NAME, "creator": AUTHOR_NAME})
    for i in range(page_count):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 72), f"Trang thu {i + 1} - 2023a0001")
    doc.save(str(path))
    doc.close()


def _create_sample_docx(path: Path) -> None:
    doc = DocxDocument()
    doc.core_properties.author = AUTHOR_NAME
    doc.core_properties.last_modified_by = AUTHOR_NAME
    doc.add_paragraph("Câu 1: Trình bày phép biến đổi Z")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "n"
    table.cell(0, 1).text = "x[n]"
    table.cell(1, 0).text = "0"
    table.cell(1, 1).text = "1"
    img_buf = BytesIO(_make_sample_image_bytes((320, 180), "PNG"))
    doc.add_picture(img_buf, width=Inches(2))
    doc.save(str(path))


def _store_like_t06_cache(cache_root: Path, source: Path) -> tuple[Path, bytes]:
    raw = source.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    cached = cache_root / digest[:2] / digest
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_bytes(raw)
    return cached, raw


def test_preprocess_image_exif_rotate_resize_and_rgba(tmp_path: Path) -> None:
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
    assert result.height > result.width

    rgba_src = tmp_path / "transparent.png"
    rgba = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
    rgba.save(rgba_src, format="PNG")
    rgba_res = preprocess_image(rgba_src, out_dir)
    assert rgba_res.mime_type == "image/png"
    with Image.open(rgba_res.path) as checked:
        assert checked.mode == "RGB"
        assert checked.getpixel((0, 0)) == (255, 255, 255)


def test_preprocess_pdf_renders_pages_truncates_and_author_metadata(tmp_path: Path) -> None:
    pdf_path = tmp_path / "essay.pdf"
    _create_sample_pdf(pdf_path, page_count=4)

    # L01: verify PDF author/creator metadata
    with pymupdf.open(pdf_path) as check_doc:
        assert check_doc.metadata["author"] == AUTHOR_NAME
        assert check_doc.metadata["creator"] == AUTHOR_NAME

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


def test_preprocess_docx_paragraphs_tables_media_and_author_metadata(tmp_path: Path) -> None:
    docx_path = tmp_path / "baocao.docx"
    _create_sample_docx(docx_path)

    # L01: verify DOCX author/last_modified_by metadata
    check_doc = DocxDocument(str(docx_path))
    assert check_doc.core_properties.author == AUTHOR_NAME
    assert check_doc.core_properties.last_modified_by == AUTHOR_NAME

    res = preprocess_docx(docx_path, tmp_path / "docx_out")
    assert res.kind == "docx"
    assert "Câu 1: Trình bày phép biến đổi Z" in res.text_content
    assert "| n | x[n] |" in res.text_content
    assert "| 0 | 1 |" in res.text_content
    assert res.text_content.index("Câu 1") < res.text_content.index("| n | x[n] |")
    assert len(res.images) == 1
    assert res.images[0].path.is_file()


def test_b01_extensionless_t06_cache_paths_supported(tmp_path: Path) -> None:
    png_src = tmp_path / "Scan.PNG"
    png_src.write_bytes(_make_sample_image_bytes((300, 150), "PNG"))
    pdf_src = tmp_path / "Essay.PDF"
    _create_sample_pdf(pdf_src, page_count=1)
    docx_src = tmp_path / "Report.DOCX"
    _create_sample_docx(docx_src)
    txt_src = tmp_path / "Code.TXT"
    txt_src.write_text("MOV AX, BX\n", encoding="utf-8")
    html_src = tmp_path / "OnlineText.HTML"
    html_src.write_text("<p>Xin chào UTB</p>", encoding="utf-8")
    zip_src = tmp_path / "Pack.ZIP"
    with zipfile.ZipFile(zip_src, "w") as zf:
        zf.writestr("hello.txt", b"zip body")

    cache_root = tmp_path / "cache"
    out_dir = tmp_path / "out"
    cases = [
        (png_src, "image"),
        (pdf_src, "pdf"),
        (docx_src, "docx"),
        (txt_src, "text"),
        (html_src, "html"),
        (zip_src, "zip"),
    ]
    for original, expected_kind in cases:
        cached, raw = _store_like_t06_cache(cache_root, original)
        result = preprocess_submission_file(
            cached,
            out_dir,
            allowed_root=cache_root,
            original_filename=original.name,
        )
        assert result.kind == expected_kind
        assert cached.read_bytes() == raw
        if expected_kind == "image":
            assert len(result.images) == 1
        elif expected_kind == "pdf":
            assert len(result.images) == 1 and "Trang thu 1" in result.text_content
        elif expected_kind == "docx":
            assert "Câu 1" in result.text_content and len(result.images) == 1
        elif expected_kind == "text":
            assert "MOV AX, BX" in result.text_content
        elif expected_kind == "html":
            assert "Xin chào UTB" in result.text_content
        elif expected_kind == "zip":
            assert [f.local_path.read_bytes() for f in result.extracted_files] == [b"zip body"]

    # Legacy call with extension still works without original_filename
    legacy = preprocess_submission_file(txt_src, out_dir, allowed_root=tmp_path)
    assert legacy.kind == "text"

    # Reject path outside allowed_root even when original_filename is safe
    with pytest.raises(ValueError, match="ngoài thư mục"):
        preprocess_submission_file(
            txt_src, out_dir, allowed_root=cache_root, original_filename="safe.txt"
        )


def test_h01_distinct_configs_do_not_overwrite_cache(tmp_path: Path) -> None:
    out_dir = tmp_path / "shared_out"
    img_src = tmp_path / "sample.png"
    img_src.write_bytes(_make_sample_image_bytes((600, 300), "PNG"))

    res_large = preprocess_image(img_src, out_dir, max_dimension=512)
    hash_large = hashlib.sha256(res_large.path.read_bytes()).hexdigest()
    res_small = preprocess_image(img_src, out_dir, max_dimension=128)
    assert res_large.path != res_small.path
    assert hashlib.sha256(res_large.path.read_bytes()).hexdigest() == hash_large
    with Image.open(res_large.path) as im1, Image.open(res_small.path) as im2:
        assert im1.size[0] == 512 and im1.size[0] == res_large.width
        assert im2.size[0] == 128 and im2.size[0] == res_small.width

    # Calling with identical config returns stable path
    res_large_again = preprocess_image(img_src, out_dir, max_dimension=512)
    assert res_large_again.path == res_large.path

    # PDF with two different max_dimension values
    pdf_src = tmp_path / "doc.pdf"
    _create_sample_pdf(pdf_src, page_count=1)
    pdf_big = preprocess_pdf(pdf_src, out_dir, max_dimension=1024)
    pdf_small = preprocess_pdf(pdf_src, out_dir, max_dimension=256)
    assert pdf_big.images[0].path != pdf_small.images[0].path
    with Image.open(pdf_big.images[0].path) as p1, Image.open(pdf_small.images[0].path) as p2:
        assert p1.size == (pdf_big.images[0].width, pdf_big.images[0].height)
        assert p2.size == (pdf_small.images[0].width, pdf_small.images[0].height)
        assert p1.height > p2.height

    # DOCX embedded images with two different max_dimension values
    docx_src = tmp_path / "media.docx"
    _create_sample_docx(docx_src)
    docx_big = preprocess_docx(docx_src, out_dir, max_dimension=300)
    docx_small = preprocess_docx(docx_src, out_dir, max_dimension=120)
    assert docx_big.images[0].path != docx_small.images[0].path
    with Image.open(docx_big.images[0].path) as d1, Image.open(docx_small.images[0].path) as d2:
        assert d1.size[0] == 300 and d2.size[0] == 120


def test_h02_zip_cache_replaces_corrupted_file_and_verifies_sha256(tmp_path: Path) -> None:
    zip_path = tmp_path / "mock.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("mock.txt", b"first")

    out_dir = tmp_path / "zip_cache"
    first = inspect_and_extract_zip(zip_path, out_dir)
    target = first.extracted_files[0].local_path
    expected_sha = first.extracted_files[0].sha256
    assert hashlib.sha256(target.read_bytes()).hexdigest() == expected_sha

    # Corrupt with DIFFERENT size
    target.write_bytes(b"corrupted")
    repaired_diff = inspect_and_extract_zip(zip_path, out_dir)
    assert repaired_diff.extracted_files[0].local_path.read_bytes() == b"first"
    assert (
        hashlib.sha256(repaired_diff.extracted_files[0].local_path.read_bytes()).hexdigest()
        == expected_sha
    )

    # Corrupt with SAME size (5 bytes)
    target.write_bytes(b"XXXXX")
    repaired_same = inspect_and_extract_zip(zip_path, out_dir)
    assert repaired_same.extracted_files[0].local_path.read_bytes() == b"first"
    assert (
        hashlib.sha256(repaired_same.extracted_files[0].local_path.read_bytes()).hexdigest()
        == expected_sha
    )

    # Error midway keeps previously valid file intact
    bad_zip = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("a.txt", b"ok")
        zf.writestr("b.txt", b"too large")
    with pytest.raises(ValueError, match="vượt giới hạn"):
        inspect_and_extract_zip(bad_zip, out_dir, max_file_bytes=4)
    assert target.read_bytes() == b"first"


def test_m01_docx_limits_checked_before_opening_parser(tmp_path: Path, monkeypatch) -> None:
    docx_path = tmp_path / "limited.docx"
    _create_sample_docx(docx_path)

    called = {"count": 0}

    def fail_if_called(*args, **kwargs):
        called["count"] += 1
        raise AssertionError("DocxDocument should not be called when package exceeds limits")

    monkeypatch.setattr(fp, "DocxDocument", fail_if_called)

    with pytest.raises(ValueError, match="số entry"):
        preprocess_docx(docx_path, tmp_path / "out1", max_entries=1)
    assert called["count"] == 0

    with pytest.raises(ValueError, match="vượt giới hạn"):
        preprocess_docx(docx_path, tmp_path / "out2", max_file_bytes=16)
    assert called["count"] == 0

    with pytest.raises(ValueError, match="Tổng dung lượng"):
        preprocess_docx(docx_path, tmp_path / "out3", max_total_bytes=64)
    assert called["count"] == 0


def test_strip_html_and_m02_utf8_truncation_and_bom(tmp_path: Path) -> None:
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

    # M02: cutting inside a 3-byte UTF-8 sequence keeps complete prefix "Ti"
    utf8_file = tmp_path / "vn.txt"
    utf8_file.write_bytes("Tiếng Việt".encode())
    cut = preprocess_text_file(utf8_file, max_bytes=4)
    assert cut.text_content == "Ti"
    assert cut.warnings

    # Exact UTF-8 boundary keeps complete characters
    exact = preprocess_text_file(utf8_file, max_bytes=2)
    assert exact.text_content == "Ti"

    # UTF-8 with BOM truncated mid-character
    bom_file = tmp_path / "vn_bom.txt"
    bom_file.write_bytes(codecs.BOM_UTF8 + "Tiếng Việt".encode())
    bom_cut = preprocess_text_file(bom_file, max_bytes=len(codecs.BOM_UTF8) + 4)
    assert bom_cut.text_content == "Ti"
    assert bom_cut.warnings

    # cp1258 fallback
    cp_file = tmp_path / "code.asm"
    cp_file.write_bytes("; Ghi chú\nMOV AX, 1\n".encode("cp1258"))
    res = preprocess_text_file(cp_file)
    assert res.kind == "text"
    assert "MOV AX, 1" in res.text_content and "Ghi chú" in res.text_content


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
