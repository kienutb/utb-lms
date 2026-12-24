# Phiếu rà soát chéo cho `codex-m1` (`fix/codex1/t01-t04-review` @ `32d25c9`)

**Người rà soát:** `ag-m1` (Máy 1 — chế độ `M2-Offline Failover`)  
**Nhánh / Commit rà soát:** `origin/fix/codex1/t01-t04-review` (`32d25c9`)  
**Phạm vi:** `T01` (`config.py`, `main.py`, `models.py`, `schemas.py`, `security.py`, `routers/health.py`, `tests/test_health.py`) và `T04` (`services/moodle_rest.py`, `services/moodle_session.py`, `services/moodle_hybrid.py`, `tests/test_moodle_connector.py`).  
**Kiểm chứng xung đột:** `0` file trùng với `fix/ag1/review-codex-m2-b9e62dd` (`32d5508`).

---

## 1. Kết quả kiểm thử tự động

| Môi trường | Lệnh | Kết quả |
| :--- | :--- | :--- |
| **NTFS cục bộ (`%TEMP%`)** | `uv run pytest tests/test_health.py tests/test_moodle_connector.py -q` | **45/45 PASSED** (`2.25s`) |
| **Ruff** | `uv run ruff check ...` (12 file `T01`+`T04`) | **All checks passed!** |
| **Ổ ảo / Non-NTFS (`Z:\My Drive\...`)** | `uv run pytest tests/test_health.py tests/test_moodle_connector.py -v` | **6 FAILED, 39 PASSED** (`WinError 1` tại `security.py:55`) |

---

## 2. Trạng thái các góp ý vòng trước (từ `8e3f9b0` → `32d25c9`)

| ID | Mức độ | Vị trí | Trạng thái | Ghi chú |
| :--- | :--- | :--- | :--- | :--- |
| **R01** | HIGH | `backend/app/config.py:19-31`, `backend/app/routers/health.py:29` | **ĐÃ ĐÓNG** | `ai_default_rounding_step` đã siết `Literal[0, 0.25, 0.5]` kèm `field_validator`; `_read()` bắt đủ `(InvalidToken, UnicodeError, ValidationError, json.JSONDecodeError)` và fallback an toàn không crash 500, không lộ nội dung. |
| **R02** | HIGH | `backend/app/services/moodle_session.py:117-125` | **ĐÃ ĐÓNG** | `download_file()` đã chặn thêm `body.notloggedin` (`LMS_AUTH_FAILED`) và `.errorbox,#page-error,.alert-danger` (`LMS_REQUEST_FAILED`) khi thiếu `content-disposition`. |
| **R03** | HIGH | `backend/app/services/moodle_session.py:286-295`, `339-344` | **ĐÃ ĐÓNG** | `get_submissions()` chỉ trả `[]` khi có marker empty-state ở trang 1; mất bảng ở trang 2+ hoặc HTML bất thường đều `raise MoodleError`. |
| **R04** | MEDIUM | `backend/app/services/moodle_rest.py:147-153` | **ĐÃ ĐÓNG** | Đã log cảnh báo an toàn (không in message chứa tên/URL) khi read endpoints trả `warnings` không rỗng; write endpoints vẫn chặn cứng. |
| **R05** | MEDIUM | `backend/app/services/moodle_rest.py:107` | **ĐÃ ĐÓNG** | `_grade()` đã chặn `bool` (`True`/`False`) cùng số âm, `NaN`, `Inf`. |
| **R06** | MEDIUM | `backend/app/security.py:17-27` | **ĐÃ ĐÓNG** | Đã cache SID Windows bằng `@cache` (`test_cached_sid` xác nhận chỉ gọi `whoami.exe` 1 lần). |
| **R08** | LOW | `backend/app/services/moodle_rest.py:54-56`, `moodle_session.py:62` | **ĐÃ ĐÓNG** | Đọc `settings.lms_base_url` lúc khởi tạo khi `base_url is None`. |

---

## 3. Các mục CÒN MỞ cần `codex-m1` sửa

| ID | Mức độ | Vị trí | Mô tả & Cách tái hiện | Tiêu chí đóng |
| :--- | :--- | :--- | :--- | :--- |
| **C01** | **HIGH** | `backend/app/security.py:45-58` | `private_write(..., exclusive=True)` gọi `os.link(temp, path)` không có fallback khi hệ thống tệp không hỗ trợ hardlink (Google Drive `Z:\My Drive`, exFAT, FAT32, ổ mạng). Khi chạy `pytest` trên `Z:\My Drive`, **6/17 test `test_health.py` crash** với `OSError: [WinError 1] Incorrect function`. | Khi `os.link(temp, path)` gặp `OSError` thuộc nhóm không hỗ trợ hardlink (`winerror == 1` hoặc `errno in (errno.EOPNOTSUPP, errno.EINVAL, errno.EXDEV)`), fallback an toàn sang tạo độc quyền `with path.open("xb") as handle: handle.write(content)` + gọi `_restrict(path)` (vẫn bắt `FileExistsError` để không ghi đè key của process khác). Bổ sung regression test mock `os.link` raise `OSError(winerror=1)` xác nhận không crash và không ghi đè key hiện có. |
| **C02** | **MEDIUM** | `backend/app/security.py:31-42` | Khi `_restrict(path)` thất bại (ví dụ trên ổ ảo không hỗ trợ `icacls.exe`), chỉ log warning nhưng vẫn tiếp tục ghi file khóa/cấu hình bình thường. | Trên Windows NTFS thật nên giữ chặt quyền truy cập; nếu không thể hạn chế ACL, log rõ tên file (không lộ nội dung) hoặc chỉ cảnh báo 1 lần/tránh spam log khi chạy trên ổ không hỗ trợ ACL. Xác nhận test thực tế trên NTFS kiểm tra ACL vẫn đạt. |
| **C03** | **LOW** | `backend/app/services/moodle_session.py:151` | Trong `login()`, sau khi POST `login/index.php` chưa kiểm tra ngay banner lỗi sai mật khẩu (`#loginerrormessage`, `.alert-danger`) trước khi gọi thêm `GET my/`. | Không ảnh hưởng bảo mật (vì `my/` vẫn ném `LMS_AUTH_FAILED`), nhưng kiểm tra sớm giúp tiết kiệm 1 request và trả lỗi chính xác hơn. |

---

## 4. Ghi chú phối hợp tích hợp (không yêu cầu `codex-m1` sửa trong nhánh này)

* **`L04` (đồng bộ tài liệu sau merge):** `fix/codex1/t01-t04-review` đã nối thật `AI_DEFAULT_PROVIDER`, `GEMINI_MODEL_*`, `OPENAI_MODEL_*`, `AI_DEFAULT_ROUNDING_STEP`, `AI_MAX_CONCURRENCY`, `LMS_BASE_URL` vào `backend/app/config.py`. Sau khi merge cả 2 nhánh `fix/*`, `ag-m1` sẽ cập nhật lại ghi chú `[DỰ KIẾN]` trong `.env.example` và `README.md`.
* **`M05` (mở rộng API ở `T06`):** Tab **Sinh viên** trong `CourseDetailPage.tsx` (`fix/ag1/review-codex-m2-b9e62dd`) gọi `GET /api/v1/courses/{course_id}/students` — `codex-m1` nhớ cung cấp endpoint này khi triển khai `T06`.

---

## 5. Cách bàn giao lại sau khi sửa

```powershell
$env:UV_CACHE_DIR = 'D:\.uv-cache'
$env:UV_LINK_MODE = 'hardlink'
$env:UV_PYTHON_INSTALL_DIR = 'D:\.venvs\python'
$env:UV_PROJECT_ENVIRONMENT = 'D:\.venvs\utb-lms'
Set-Location backend
uv run pytest tests/test_health.py tests/test_moodle_connector.py -v
uv run ruff check .
```

Commit & push lên nhánh `fix/codex1/t01-t04-review` và báo lại các ID `C01`–`C03` đã xử lý để `ag-m1` merge sạch cả 2 nhánh `fix/*` vào `main`.
