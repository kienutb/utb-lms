# AGENTS.md — UTB-LMS Assistant

> Hướng dẫn chung dành cho OpenAI Codex, Antigravity và mọi AI agent cùng phát triển dự án **UTB-LMS Assistant**.
> Repository: `https://github.com/kienutb/utb-lms.git` (nhánh chính: `main`).

## 1. Project Mission

Xây dựng ứng dụng **Web App chạy cục bộ (local-first)** gồm Backend (`FastAPI` + `SQLite`) và Frontend (`React + Vite + TypeScript + Tailwind CSS`) tích hợp trực tiếp với **Tây Bắc LMS (`https://lms.utb.edu.vn`, nền tảng Moodle)** để:

1. Đồng bộ khóa học, danh sách sinh viên (chuẩn `userid`/MSSV) và bài nộp (`file` + `onlinetext`).
2. Ra bài tập, chỉnh sửa và nhân bản bài tập trực tiếp lên nhiều lớp học phần trên LMS.
3. Chấm điểm bài tập LMS (nhanh theo trạng thái nộp hoặc chấm nội dung bằng AI Vision/LLM).
4. Chấm bài tự luận giấy qua **ảnh chụp/scan** (upload máy tính hoặc chụp từ điện thoại qua QR LAN), tự OCR họ tên/MSSV để khớp sinh viên, chấm theo Rubric.
5. Duyệt điểm thủ công (**Human-in-the-loop**) trước khi đẩy điểm & nhận xét lên Moodle, đồng thời xuất bảng điểm Excel 3 sheet (`DTP`, `DD`, `All`) chuẩn Trường Đại học Tây Bắc.

## 2. Hard Safety & Data Rules

- **KHÔNG BAO GIỜ** chỉnh sửa, di chuyển, xóa hoặc commit các tệp/thư mục dữ liệu gốc sau:
  - `moodle_grader.py`
  - `NLHDH-2252/`
  - `Vixuly-252/`
  - `XLTHS-2522/`
  - Mọi file `.zip`, `.rar`, `.xlsx`, `.xls` chứa dữ liệu sinh viên thật (bao gồm `252_ICT0095_02-Bài tập lớn-19701.zip`).
- **KHÔNG BAO GIỜ** commit `.env`, API key (Gemini/OpenAI), mật khẩu Moodle, token `wstoken`, hoặc cookie `MoodleSession`.
- **Metadata tác giả tài liệu**: Khi tạo, xuất hoặc sửa tệp có metadata tác giả (`.xlsx`, `.docx`, `.pdf`, `.pptx`, `.odt`, `.odp`, `.ods`), **luôn đặt `creator` / `Author` và `lastModifiedBy` là `"Phan Trung Kiên"`** (trừ khi người dùng chỉ định tên khác).
- **Nguyên tắc Human-in-the-loop**: AI grading **KHÔNG ĐƯỢC** tự động đẩy điểm lên LMS. Điểm AI chỉ được lưu dưới dạng bản nháp (`draft`); chỉ đẩy lên Moodle khi giảng viên phê duyệt và gọi endpoint `POST /api/v1/assignments/{id}/push-grades` (với `dry_run: false`).
- **Bảo vệ PII khi test**: Trong unit/integration tests, dùng mock data giả lập (`2023a0001`, `"Nguyễn Văn A"`), không copy dữ liệu sinh viên thật vào source code hoặc snapshot test.

## 3. Windows Environment & Toolchain Rules

- **Shell**: Windows PowerShell 5.1 (không dùng `&&`, `||` hay lệnh POSIX như `rm -rf`, `grep`, `cat <<EOF`, `head`). Dùng `;` và PowerShell cmdlets (`Get-ChildItem`, `Select-String`, `New-Item`, `Test-Path`).
- **Python (Backend)**:
  - Quản lý môi trường bằng **`uv`** (`uv sync`, `uv run pytest`, `uv run uvicorn ...`).
  - Máy hiện có `uv 0.14.0`, Python hệ thống `3.15.2` và `3.14`. Khi khởi tạo project Python trong `backend/`, **nhắm mục tiêu `>=3.12,<3.14` (ưu tiên Python `3.13` qua `uv python install 3.13` hoặc `uv venv --python 3.13`)** để các gói binary (`pymupdf`, `Pillow`, `pydantic`, `openpyxl`, `cryptography`) có sẵn prebuilt wheel ổn định, tránh lỗi compile C/C++.
- **Node.js / Frontend**:
  - Máy hiện có Node `v26.1.0` và npm `11.13.0`.
  - PowerShell ExecutionPolicy chặn `npm.ps1`, vì vậy **luôn gọi `npm.cmd`** (ví dụ: `npm.cmd install`, `npm.cmd run dev`, `npm.cmd run build`, `npm.cmd run lint`).

## 4. Architecture & Contract Boundaries

- **Nguồn chân lý duy nhất (Single Source of Truth)**:
  - Lộ trình & kiến trúc: `docs/PLAN.md`
  - Hợp đồng API, DB schema & AI output JSON: `docs/API_CONTRACT.md`
  - Bảng phân công & quyền sở hữu file song song: `docs/CODEX_TASKS.md`
  - Quy trình phối hợp đa máy (2 máy, 2 AG, 2 Codex): `docs/MULTI_AGENT_PLAN.md`
- **Ưu tiên AI Provider (bắt buộc)**:
  - **Primary**: **Google Gemini** (`google-genai` SDK; mặc định `gemini-2.5-flash` cho OCR/chấm nhanh, `gemini-2.5-pro` cho bài tự luận phức tạp/công thức toán).
  - **Secondary / Fallback**: **OpenAI** (`openai` SDK; `gpt-4o-mini` / `gpt-4o`).
  - Khi `provider = "auto"` (mặc định), luôn gọi Gemini trước; chỉ fallback sang OpenAI khi Gemini lỗi mạng/rate-limit/quota hoặc người dùng chọn tường minh `provider = "openai"`.
- **Chiến lược Hybrid Moodle Connector**:
  - **Lớp 1 — Moodle REST API** (`/webservice/rest/server.php`): dùng để đọc khóa học, sinh viên, bài tập, bài nộp, tải file qua `pluginfile.php`, và đẩy điểm (`mod_assign_save_grade` / `mod_assign_save_grades`).
  - **Lớp 2 — Moodle Web Session** (cookie `MoodleSession` + `sesskey`, kèm hỗ trợ Playwright SSO khi cần): bắt buộc dùng để **tạo/sửa/nhân bản bài tập (`mod_assign`)** qua `/course/modedit.php?add=assign` và làm dự phòng khi admin trường tắt Web Services.
- **Chuẩn phản hồi API**: Mọi endpoint `/api/v1/*` phải tuân thủ envelope `{ "ok": true, "data": ... }` / `{ "ok": false, "error": { "code", "message", "details" } }` quy định trong `docs/API_CONTRACT.md`.

## 5. Co-Development Workflow (Multi-Machine: 2 AG + 2 Codex)

1. Đọc `docs/PLAN.md`, `docs/API_CONTRACT.md`, `docs/CODEX_TASKS.md`, và `docs/MULTI_AGENT_PLAN.md` trước khi viết code.
2. **Cách ly worktree bắt buộc**: mỗi agent (`ag-m1`, `codex-m1`, `ag-m2`, `codex-m2`) chạy trên một `git worktree` riêng biệt — không chạy AG và Codex cùng trỏ vào 1 thư mục làm việc. Máy 1 (`m1`) chạy 24/24 giữ đường găng & dữ liệu gốc; Máy 2 (`m2`) thỉnh thoảng bật (chỉ nhận task độc lập/nhánh lá, **KHÔNG** chứa dữ liệu sinh viên thật hoặc `.env` thật, trước khi tắt phải push WIP hoặc nhả claim). Khi Máy 2 tắt, Máy 1 (`codex-m1` + `ag-m1`) tự động kế thừa các task chưa claim/quá hạn của `m2` và review chéo khác họ model (`ag-m1` ↔ `codex-m1`) theo `docs/MULTI_AGENT_PLAN.md` §2.2 (kiểm tra bằng `.\scripts\m1-failover-status.ps1`).
3. **Nhận việc (Claim) bằng Git branch**: kiểm tra `git ls-remote --heads origin "*tXX*"`, tách nhánh `feat/<agent_id>/tXX-<slug>` từ `origin/main` mới nhất và đẩy ngay empty claim commit (`claim(TXX): <agent_id> start`). **KHÔNG sửa `docs/CODEX_TASKS.md` trong feature PR** (chỉ Integrator `ag-m1` cập nhật khi đóng Wave) để tránh merge conflict.
4. **Chỉ chỉnh sửa các file/thư mục nằm trong mục `Owned Paths` của task đó**. Không tự ý sửa `backend/app/main.py` (dùng auto-discovery router), `frontend/src/App.tsx` (dùng route stubs dựng sẵn), hoặc lockfile nếu chưa báo Integrator. Nếu cần sửa `docs/API_CONTRACT.md`, mở PR riêng `[CONTRACT]` trước.
5. Không tạo file tạm ngoài repo; dữ liệu runtime (SQLite, cache bài nộp, ảnh upload) lưu trong `backend/data/` hoặc `data/` (đã có trong `.gitignore`).
6. Chạy đầy đủ `Verification Command` của task, sửa hết lỗi trước khi mở PR vào `main` với tiêu đề `[TXX] <tên ngắn>` và báo cáo ngắn gọn những file đã tạo/sửa + kết quả kiểm thử.
7. Khi commit, không dùng `git add -A` nếu chưa kiểm tra `git status` đảm bảo không dính file dữ liệu sinh viên hay `.env`.
