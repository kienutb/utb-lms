# UTB-LMS Assistant

Ứng dụng Web chạy cục bộ (**local-first**) hỗ trợ giảng viên Trường Đại học Tây Bắc giao tiếp trực tiếp với **Tây Bắc LMS (`https://lms.utb.edu.vn`, nền tảng Moodle)**:

* Đồng bộ khóa học, danh sách sinh viên (chuẩn `userid`/MSSV) và bài nộp (`file` + `onlinetext`), kèm chế độ **Import offline** nâng cấp từ `moodle_grader.py`.
* Ra bài tập, chỉnh sửa và nhân bản bài tập trực tiếp lên nhiều lớp học phần trên LMS.
* Chấm bài tập LMS và bài tự luận giấy qua **ảnh chụp/scan** (upload máy tính hoặc **quét mã QR từ điện thoại** qua Wi-Fi LAN), tự OCR họ tên/MSSV để khớp sinh viên.
* **Dual AI Grading Engine**: ưu tiên **Google Gemini** (`gemini-2.5-flash` / `gemini-2.5-pro`), tự động fallback sang **OpenAI** (`gpt-4o-mini` / `gpt-4o`) khi lỗi mạng/rate-limit/quota.
* **Human-in-the-loop**: điểm AI luôn ở trạng thái nháp (`ai_draft`); chỉ đẩy điểm & nhận xét lên LMS sau khi giảng viên phê duyệt và xem trước `dry_run`.
* Xuất bảng điểm Excel 3 sheet (`DTP`, `DD`, `All`) chuẩn Trường Đại học Tây Bắc (`Author` / `lastModifiedBy`: `"Phan Trung Kiên"`).

---

## Tài liệu dự án (Single Source of Truth)

* [docs/PLAN.md](docs/PLAN.md) — Kiến trúc tổng thể & lộ trình 5 Sprint.
* [docs/API_CONTRACT.md](docs/API_CONTRACT.md) — Hợp đồng REST `/api/v1/*`, 11 bảng SQLite & schema `AIGradeResultPayload`.
* [docs/CODEX_TASKS.md](docs/CODEX_TASKS.md) — Bảng phân công 20 task (`T01`–`T20`) & quyền sở hữu file.
* [docs/MULTI_AGENT_PLAN.md](docs/MULTI_AGENT_PLAN.md) — Quy trình phối hợp **2 máy (1 máy 24/24, 1 máy thỉnh thoảng bật) · 2 Antigravity · 2 Codex**.
* [AGENTS.md](AGENTS.md) — Quy tắc an toàn dữ liệu, toolchain Windows PowerShell 5.1 và workflow.

---

## Yêu cầu môi trường (Windows PowerShell 5.1)

* **Python `3.13`** (nhắm `>=3.12,<3.14`) quản lý qua **`uv`** (`0.14+`).
* **Node.js `20+`** (trên PowerShell luôn dùng **`npm.cmd`** vì ExecutionPolicy chặn `npm.ps1`).
* Lưu ý PowerShell 5.1: dùng `;` thay cho `&&` / `||`.

---

## Cài đặt & chạy nhanh (Đơn máy / Máy 1 chính 24/24)

```powershell
# 1. Cài đặt môi trường & dependencies (tự tạo .env nếu chưa có)
.\scripts\setup.ps1

# 2. Mở file .env và điền GEMINI_API_KEY (ưu tiên) và/hoặc OPENAI_API_KEY

# 3. Khởi chạy Backend (:8000) và Frontend (:5173) — MẶC ĐỊNH CHỈ NGHE LOOPBACK 127.0.0.1 (an toàn)
.\scripts\dev.ps1

# Khi cần quét QR chụp bài tự luận từ điện thoại cùng Wi-Fi LAN:
# (Backend vẫn chỉ nghe 127.0.0.1; Vite chỉ mở /api/v1/mobile/* cho thiết bị LAN, chặn mọi API giảng viên)
.\scripts\dev.ps1 -EnableLanMobile

# Hoặc mở Backend và Frontend ở 2 cửa sổ PowerShell riêng (tùy chọn đổi port tự động đồng bộ proxy Vite):
.\scripts\dev.ps1 -BackendPort 8001 -SeparateWindows
```

Sau khi chạy:
* **Giao diện giảng viên (máy cục bộ):** `http://127.0.0.1:5173`
* **API Docs (Swagger — chỉ máy cục bộ):** `http://127.0.0.1:8000/docs`
* **Chụp bài tự luận bằng điện thoại (cùng Wi-Fi LAN, khi bật `-EnableLanMobile`):** vào mục **Chấm tự luận ảnh** → bấm mở **QR** và quét bằng điện thoại (`http://<LAN_IP>:5173/mobile-upload/<token>`).

### Lưu ý về biến môi trường `.env`
* Tất cả biến trong `.env.example` đã được ánh xạ trực tiếp vào `backend/app/config.py` (`GEMINI_API_KEY`, `OPENAI_API_KEY`, `AI_DEFAULT_PROVIDER`, `GEMINI_MODEL_*`, `OPENAI_MODEL_*`, `AI_DEFAULT_ROUNDING_STEP` [`0` / `0.25` / `0.5`], `AI_MAX_CONCURRENCY` [`1..10`], `LMS_BASE_URL`, `APP_SECRET_KEY`) và `scripts/dev.ps1` / Vite proxy (`BACKEND_PORT`, `FRONTEND_PORT`).
* Cấu hình lưu qua trang **Cấu hình LMS & AI** (`PUT /api/v1/settings/ai`, mã hóa Fernet tại `backend/data/ai.enc`) sẽ ghi đè giá trị mặc định trong `.env`.

### Môi trường ảo `uv` dùng chung trên Máy 1
`scripts/setup.ps1` và `scripts/dev.ps1` **bắt buộc dùng venv ngoài repo** (tự nhận diện khi tồn tại `D:\.venvs`, không tự tạo `.venv` trong mã nguồn và không sửa biến môi trường toàn cục):
* `UV_CACHE_DIR = D:\.uv-cache`
* `UV_LINK_MODE = hardlink`
* `UV_PYTHON_INSTALL_DIR = D:\.venvs\python`
* `UV_PROJECT_ENVIRONMENT = D:\.venvs\utb-lms`

Không đặt `UV_PROJECT_ENVIRONMENT = D:\.venvs` (gốc) toàn cục. Trên máy khác không có `D:\.venvs`, hãy đặt `$env:UV_PROJECT_ENVIRONMENT` trỏ tới thư mục venv ngoài repo trước khi chạy `.\scripts\setup.ps1`.

---

## Phối hợp phát triển đa máy (Máy 1 online 24/24 · Máy 2 thỉnh thoảng bật)

| Vai trò | Thư mục worktree | Dữ liệu | Nhiệm vụ chính |
| :--- | :--- | :--- | :--- |
| **Máy 1 (`m1`, 24/24)** | `d:\coding\utb-lms` (`main`), `d:\coding\utb-lms-ag1` (`ag-m1`), `d:\coding\utb-lms-codex1` (`codex-m1`) | Chứa dữ liệu gốc & `.env` thật (đã `.gitignore`) | Giữ đường găng (critical path), kết nối LMS thật, merge PR & đóng Wave |
| **Máy 2 (`m2`, thỉnh thoảng bật)** | `D:\coding\utb-lms` (`main`), `D:\coding\utb-lms-ag2` (`ag-m2`), `D:\coding\utb-lms-codex2` (`codex-m2`) | **CHỈ dùng mock data**, không copy dữ liệu sinh viên hay `.env` thật | Tăng tốc các task độc lập/nhánh lá (`T03`, `T10`, `T17`, `T14`, `T15`, `T13`, `T20`) |

### Quy tắc nhanh cho Máy 2
* Khi **bật máy**: `git fetch origin; git ls-remote --heads origin` → chỉ nhận task chưa có nhánh claim.
* Khi **tắt máy**: push commit WIP + mở Draft PR nếu làm dở, hoặc xóa nhánh claim nếu hủy task để Máy 1 không bị kẹt.

---

## Quy tắc an toàn dữ liệu

* **Không bao giờ** chỉnh sửa, xóa hoặc commit `moodle_grader.py`, `NLHDH-2252/`, `Vixuly-252/`, `XLTHS-2522/` hay bất kỳ file `.zip`/`.xlsx` dữ liệu sinh viên thật nào.
* **Không bao giờ** commit `.env`, API key, mật khẩu Moodle, `wstoken` hoặc cookie `MoodleSession`.
* Trong kiểm thử tự động, luôn dùng mock data giả lập (`2023a0001`, `"Nguyễn Văn A"`).
