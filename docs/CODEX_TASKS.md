# Codex & Antigravity Parallel Task Board (`T01`–`T20`)

> Quy tắc: Xem quy trình chạy song song 4 agent (2 máy · 2 AG · 2 Codex) tại [MULTI_AGENT_PLAN.md](./MULTI_AGENT_PLAN.md). Trong chế độ đa agent, nhận việc bằng nhánh claim `feat/<agent_id>/tXX-<slug>` trên GitHub; **KHÔNG sửa trực tiếp bảng trạng thái trong file này ở các PR song song** (chỉ Integrator `ag-m1` cập nhật sau khi merge xong mỗi Wave). **Chỉ sửa các file trong `Owned Paths`**.

Trạng thái hợp lệ: `TODO` | `IN_PROGRESS` | `DONE` | `BLOCKED`

---

## Tổng quan phối hợp song song

* **Đợt khởi động (Song song ngay lập tức):**
  * **Codex #1:** `T01` (Backend FastAPI + SQLite scaffold)
  * **Codex #2 / Antigravity:** `T02` (Frontend React + Vite + TS scaffold)
  * **Codex #3:** `T03` (Dual AI Engine — Gemini primary + OpenAI fallback) — độc lập sau khi tạo stub `backend/app/schemas.py` hoặc làm nối tiếp ngay sau `T01`.
* Sau khi `T01` xong, có thể chạy song song `T03`, `T04`, `T05`, `T10`, `T17` vì mỗi task sở hữu thư mục/file hoàn toàn tách biệt!

---

## Sprint 1 — Foundation & Core Connectors

### `T01` — Backend FastAPI + SQLite + `uv` Project Scaffold
* **Status:** `DONE` (`codex-m1`, merged into `main`)
* **Suggested Owner:** Codex
* **Depends On:** None
* **Owned Paths:**
  * `backend/pyproject.toml`
  * `backend/app/__init__.py`
  * `backend/app/main.py`
  * `backend/app/config.py`
  * `backend/app/db.py`
  * `backend/app/models.py`
  * `backend/app/schemas.py`
  * `backend/app/security.py`
  * `backend/app/routers/__init__.py`
  * `backend/app/routers/health.py`
  * `backend/tests/test_health.py`
* **Acceptance Criteria:**
  * Dự án dùng `uv`, `requires-python = ">=3.12,<3.14"` (tạo `.venv` bằng Python `3.13` nếu có).
  * Khai báo sẵn **toàn bộ dependency backend dự kiến** trong `backend/pyproject.toml` (`fastapi`, `uvicorn`, `sqlalchemy`, `pydantic`, `pydantic-settings`, `httpx`, `beautifulsoup4`, `google-genai`, `openai`, `pillow`, `pymupdf`, `python-docx`, `openpyxl`, `qrcode`, `cryptography`, `python-multipart`, `pytest`, `respx`, `ruff`) để các agent song song không sửa lockfile.
  * `backend/app/main.py` cài đặt **auto-discovery router loader** (tự quét `backend/app/routers/*.py` export `router: APIRouter`) để các task sau không phải sửa `main.py`.
  * Khai báo đủ 11 bảng SQLite trong `models.py` khớp 100% `docs/API_CONTRACT.md`.
  * Pydantic v2 schemas cho envelope (`ApiResponse`, `ApiError`), `RubricCriterion`, `AIGradeResultPayload`.
  * `security.py` hỗ trợ mã hóa/giải mã Fernet với key sinh tự động lưu trong `backend/data/.secret.key` (hoặc env `APP_SECRET_KEY`).
  * Endpoints `GET /api/v1/health`, `GET /api/v1/settings/ai`, `PUT /api/v1/settings/ai` hoạt động và không bao giờ trả raw API key.
  * Không đụng vào file ngoài `backend/`.
* **Verification Command:**
  * `Set-Location backend; uv sync; uv run pytest tests/test_health.py`

### `T02` — Frontend React + Vite + TypeScript + Tailwind Scaffold
* **Status:** `DONE` (`ag-m1`, merged into `main`)
* **Suggested Owner:** Antigravity
* **Depends On:** None
* **Owned Paths:**
  * `frontend/**` (khởi tạo toàn bộ cấu trúc Vite, Tailwind, router, layout, API client, types)
* **Acceptance Criteria:**
  * Dùng React + Vite + TypeScript + Tailwind CSS + `@tanstack/react-query` + `react-router-dom` + `lucide-react` + `zod` (khai báo sẵn toàn bộ deps dự kiến để tránh conflict `package-lock.json`).
  * Proxy dev `/api` -> `http://localhost:8000` trong `vite.config.ts`.
  * `src/types/api.ts` khớp 1-1 với `docs/API_CONTRACT.md` (envelope, course, student, assignment, rubric, submission, `AIGradeResultPayload`, photo batch).
  * `src/api/client.ts` tự unwrap envelope `{ ok, data, error }` và throw error có `code`, `message`.
  * Layout sidebar tiếng Việt gọn gàng và **dựng sẵn lazy route stubs** cho cả 9 trang (`DashboardPage`, `SettingsPage`, `CoursesPage`, `CourseDetailPage`, `AssignmentsPage`, `GradingWorkbenchPage`, `PhotoEssaysPage`, `MobileUploadPage`, `GradebookPage`) để các task UI sau không cần sửa `App.tsx`.
  * Không sửa bất kỳ file nào ngoài `frontend/`.
* **Verification Command:**
  * `Set-Location frontend; npm.cmd install; npm.cmd run build`

### `T03` — Dual AI Grading Engine (Gemini Primary + OpenAI Fallback)
* **Status:** `DONE` (`codex-m1`, merged into `main` at `995da91`)
* **Suggested Owner:** Codex
* **Depends On:** `T01`
* **Owned Paths:**
  * `backend/app/services/ai_providers/__init__.py`
  * `backend/app/services/ai_providers/base.py`
  * `backend/app/services/ai_providers/gemini.py`
  * `backend/app/services/ai_providers/openai_client.py`
  * `backend/app/services/ai_grader.py`
  * `backend/tests/test_ai_grader.py`
* **Acceptance Criteria:**
  * `GeminiProvider` dùng `google-genai` SDK (`gemini-2.5-flash` cho `fast`, `gemini-2.5-pro` cho `accurate`), structured JSON output khớp `AIGradeResultPayload`.
  * `OpenAIProvider` dùng `openai` SDK (`gpt-4o-mini` cho `fast`, `gpt-4o` cho `accurate`), structured JSON output khớp `AIGradeResultPayload`.
  * `AIGraderService` mặc định `provider="auto"`: luôn gọi Gemini trước; chỉ fallback sang OpenAI khi Gemini lỗi mạng/HTTP 429/5xx/quota và set `fallback_triggered=True`.
  * Prompt 2 giai đoạn (OCR nội dung + chữ mờ + MSSV/tên, sau đó đối chiếu Rubric tính điểm từng ý & nhận xét tiếng Việt).
  * Hỗ trợ hàm làm tròn điểm (`0`, `0.25`, `0.5`) và giới hạn concurrency + retry backoff.
  * Tích hợp endpoint test `POST /api/v1/settings/ai/test` (nếu cần nối router, tạo `backend/app/routers/ai_settings.py`).
  * Unit test dùng mock SDK (không gọi API thật, không tốn quota).
* **Verification Command:**
  * `Set-Location backend; uv run pytest tests/test_ai_grader.py`

### `T04` — Hybrid Moodle Connector (`lms.utb.edu.vn`)
* **Status:** `DONE` (`codex-m1`, merged into `main`)
* **Suggested Owner:** Codex
* **Depends On:** `T01`
* **Owned Paths:**
  * `backend/app/services/moodle_rest.py`
  * `backend/app/services/moodle_session.py`
  * `backend/app/services/moodle_hybrid.py`
  * `backend/tests/test_moodle_connector.py`
* **Acceptance Criteria:**
  * `MoodleRestClient`: `get_site_info`, `get_courses`, `get_enrolled_users`, `get_assignments`, `get_submissions`, `download_file`, `save_grade`, `save_grades`.
  * `MoodleSessionClient`: xác thực bằng `MoodleSession` cookie hoặc username/password form login, trích `sesskey`, parse danh sách section/course, tạo/sửa `mod_assign` qua `/course/modedit.php?add=assign`, đọc dự phòng submissions khi REST bị tắt.
  * `HybridMoodleConnector`: tự kiểm tra khả năng của cả 2 lớp, cung cấp interface thống nhất.
  * Unit tests với `httpx.MockTransport` / `respx` (kiểm thử payload REST, parse HTML `sesskey`, error mapping `LMS_AUTH_FAILED`).
* **Verification Command:**
  * `Set-Location backend; uv run pytest tests/test_moodle_connector.py`

---

## Sprint 2 — Course Sync, Submissions & Offline Import

### `T05` — Offline Moodle `.zip`/Excel Importer (Nâng cấp từ `moodle_grader.py`)
* **Status:** `DONE` (`ag-m1`, merged into `main`)
* **Suggested Owner:** Codex
* **Depends On:** `T01`
* **Owned Paths:**
  * `backend/app/services/offline_importer.py`
  * `backend/tests/test_offline_importer.py`
* **Acceptance Criteria:**
  * Không import trực tiếp hay sửa `moodle_grader.py`.
  * Đọc file `*participants*.xlsx` và quét cả `.zip` lẫn thư mục giải nén.
  * Hỗ trợ đầy đủ cả `_assignsubmission_file` **lẫn** `_assignsubmission_onlinetext` (lưu `onlinetext.html`).
  * Chuẩn hóa Unicode NFC, xử lý tên sinh viên Việt & Lào (đảo First/Last name, bỏ khoảng trắng thừa), trả danh sách `unmatched_warnings` rõ ràng.
  * Giải nén/cache file vào `backend/data/submissions/` và ghi vào SQLite (`courses`, `students`, `assignments`, `submissions`, `submission_files`).
  * Unit tests tạo mock Excel + mock zip trong `tmp_path` (KHÔNG đọc dữ liệu sinh viên thật trong test).
* **Verification Command:**
  * `Set-Location backend; uv run pytest tests/test_offline_importer.py`

### `T06` — LMS Auth, Course, Roster & Submission Sync API
* **Status:** `DONE` (`codex-m1`, merged into `main` at `2a1395b`)
* **Suggested Owner:** Codex
* **Depends On:** `T01`, `T04`, `T05`
* **Owned Paths:**
  * `backend/app/routers/lms.py`
  * `backend/app/services/course_sync.py`
  * `backend/tests/test_lms_router.py`
* **Acceptance Criteria:**
  * Đầy đủ endpoints mục 4.2 của `docs/API_CONTRACT.md`: `POST /lms/connect`, `GET /lms/status`, `GET /lms/courses`, `POST /lms/courses/{id}/sync`, `POST /lms/import-offline`.
  * Tải & cache file bài nộp chống trùng lặp bằng `sha256`.
  * Chỉ tạo/sửa file router `backend/app/routers/lms.py` (auto-discovery trong `main.py` tự nạp, **không sửa `main.py`**).
* **Verification Command:**
  * `Set-Location backend; uv run pytest tests/test_lms_router.py`

### `T07` — Frontend LMS Login, AI Settings, Courses & Submissions UI
* **Status:** `DONE` (`ag-m1`, merged into `main`; backend `T06` & `T03` ping merged)
* **Suggested Owner:** Antigravity
* **Depends On:** `T02`, `T06`
* **Owned Paths:**
  * `frontend/src/pages/SettingsPage.tsx`
  * `frontend/src/pages/DashboardPage.tsx`
  * `frontend/src/pages/CoursesPage.tsx`
  * `frontend/src/pages/CourseDetailPage.tsx`
  * `frontend/src/components/OfflineImportModal.tsx`
* **Acceptance Criteria:**
  * Trang Settings cấu hình Gemini/OpenAI API key (hiển thị masked, nút test kết nối) + chọn ưu tiên Gemini/OpenAI + kết nối LMS (Token / Cookie `MoodleSession` / Login).
  * Dashboard tổng quan số lớp, bài tập, bài chờ chấm, bài đã duyệt.
  * Trang học phần hiển thị danh sách sinh viên chuẩn MSSV, danh sách bài tập kèm tỷ lệ nộp (`file` + `onlinetext`), nút đồng bộ LMS và modal Import Offline.
* **Verification Command:**
  * `Set-Location frontend; npm.cmd run build`

---

## Sprint 3 — Assignment Creation & Rubric Management

### `T08` — Assignment Creator, Multi-class Cloner & Rubric API
* **Status:** `DONE` (`codex-m1`, merged into `main` at `0772c6d`)
* **Suggested Owner:** Codex
* **Depends On:** `T03`, `T04`, `T06`
* **Owned Paths:**
  * `backend/app/routers/assignments.py`
  * `backend/app/routers/rubrics.py`
  * `backend/tests/test_assignments_rubrics.py`
* **Acceptance Criteria:**
  * Đầy đủ endpoints mục 4.3 của `docs/API_CONTRACT.md`: list/create assignments trên LMS, clone sang `target_course_ids[]`, GET/PUT rubric, `POST /rubrics/generate-ai`.
  * Validation tổng `max_score` của các tiêu chí rubric khớp `assignment.max_grade` (cảnh báo hoặc trả 422 rõ ràng).
* **Verification Command:**
  * `Set-Location backend; uv run pytest tests/test_assignments_rubrics.py`

### `T09` — Frontend Assignment Creator & Rubric Editor UI
* **Status:** `TODO`
* **Suggested Owner:** Antigravity
* **Depends On:** `T02`, `T08`
* **Owned Paths:**
  * `frontend/src/pages/AssignmentsPage.tsx`
  * `frontend/src/components/AssignmentFormModal.tsx`
  * `frontend/src/components/CloneAssignmentModal.tsx`
  * `frontend/src/components/RubricEditor.tsx`
* **Acceptance Criteria:**
  * Form tạo/nhân bản bài tập trực tiếp lên LMS (chọn section, hạn nộp, hình thức nộp `file`/`onlinetext`, thang điểm).
  * Trình sửa Rubric thêm/xóa/sửa tiêu chí, tự cộng tổng điểm, nút **"AI tạo nháp Rubric"** từ đề bài.
* **Verification Command:**
  * `Set-Location frontend; npm.cmd run build`

---

## Sprint 4 — Document/Image Pipeline, Photo Essay AI Grader & Mobile QR

### `T10` — File & Image Preprocessor Pipeline
* **Status:** `DONE` (`ag-m1`, merged into `main` at `69d7b94` / `2a1395b`)
* **Suggested Owner:** Codex
* **Depends On:** `T01`
* **Owned Paths:**
  * `backend/app/services/file_preprocessor.py`
  * `backend/tests/test_file_preprocessor.py`
* **Acceptance Criteria:**
  * Ảnh (`.png`, `.jpg`, `.jpeg`, `.webp`): sửa xoay EXIF (`ImageOps.exif_transpose`), resize giữ cạnh dài tối đa `2048px`, tăng nhẹ tương phản cho ảnh chữ viết tay, xuất PNG/JPEG tối ưu token.
  * PDF (`.pdf`): render từng trang sang PNG (`PyMuPDF`, giới hạn mặc định tối đa 15 trang/bài để tránh tràn token).
  * Word (`.docx`): trích văn bản giữ cấu trúc đoạn/bảng + trích ảnh nhúng (nếu có).
  * Văn bản/code (`.html`, `.asm`, `.txt`, `.py`, `.c`): đọc UTF-8 (fallback `cp1258`/`latin-1`), strip HTML an toàn cho `onlinetext.html`.
  * Hỗ trợ kiểm tra an toàn `.zip` (chống zip slip path traversal) khi sinh viên nộp file nén.
* **Verification Command:**
  * `Set-Location backend; uv run pytest tests/test_file_preprocessor.py`

### `T11` — LMS Submission AI Grading API & Batch Jobs
* **Status:** `TODO`
* **Suggested Owner:** Codex
* **Depends On:** `T03`, `T06`, `T08`, `T10`
* **Owned Paths:**
  * `backend/app/services/job_manager.py`
  * `backend/app/routers/grading.py`
  * `backend/tests/test_grading_router.py`
* **Acceptance Criteria:**
  * Đầy đủ endpoints: `GET /assignments/{id}/submissions`, `GET /submissions/{id}/files/{file_id}` (chặn path traversal), `POST /submissions/{id}/grade-ai`, `POST /assignments/{id}/grade-ai-batch`, `GET /jobs/{job_id}`, `PATCH /grades/{result_id}`.
  * Chạy batch job bất đồng bộ trong background task, cập nhật tiến độ thực tế và lưu mọi kết quả ở trạng thái `ai_draft` (không bao giờ tự đẩy LMS).
* **Verification Command:**
  * `Set-Location backend; uv run pytest tests/test_grading_router.py`

### `T12` — Photo Essay Batch API & OCR Student Auto-Matcher
* **Status:** `TODO`
* **Suggested Owner:** Codex
* **Depends On:** `T03`, `T10`, `T11`
* **Owned Paths:**
  * `backend/app/services/photo_batch.py`
  * `backend/app/routers/photo_essays.py`
  * `backend/tests/test_photo_essays.py`
* **Acceptance Criteria:**
  * Upload nhiều ảnh/PDF scan, gom nhóm nhiều trang vào 1 bài thi (`POST /photo-batches/{id}/group`).
  * Chạy AI OCR trang đầu (ưu tiên Gemini Flash) để đọc `detected_student_name` & `detected_mssv`, fuzzy match với bảng `students` của lớp (ưu tiên khớp MSSV, tiếp đến chuẩn hóa tên không dấu), gắn `match_confidence`.
  * Hỗ trợ xác nhận/chỉnh sửa thủ công khớp sinh viên và chấm AI cả batch.
* **Verification Command:**
  * `Set-Location backend; uv run pytest tests/test_photo_essays.py`

### `T13` — Mobile LAN QR Upload Backend & Mobile Camera Page
* **Status:** `TODO`
* **Suggested Owner:** Antigravity
* **Depends On:** `T12`, `T02`
* **Owned Paths:**
  * `backend/app/routers/mobile_upload.py`
  * `frontend/src/pages/MobileUploadPage.tsx`
  * `backend/tests/test_mobile_upload.py`
* **Acceptance Criteria:**
  * Sinh token ngắn hạn (TTL mặc định 2 giờ), tự phát hiện LAN IP máy tính, tạo QR SVG/PNG base64 trỏ tới `http://<LAN_IP>:5173/mobile-upload/<token>`.
  * Trang `MobileUploadPage.tsx` tối ưu cho màn hình điện thoại: mở camera (`capture="environment"`), chụp nhiều trang liên tiếp, xem thumbnail, upload thẳng vào batch mà không cần đăng nhập LMS.
  * Token hết hạn hoặc bị khóa trả `401 INVALID_MOBILE_TOKEN`.
* **Verification Command:**
  * `Set-Location backend; uv run pytest tests/test_mobile_upload.py; Set-Location ../frontend; npm.cmd run build`

### `T14` — Frontend Split-View Grading Workbench
* **Status:** `TODO`
* **Suggested Owner:** Antigravity
* **Depends On:** `T02`, `T11`
* **Owned Paths:**
  * `frontend/src/pages/GradingWorkbenchPage.tsx`
  * `frontend/src/components/SubmissionViewer.tsx`
  * `frontend/src/components/AICriteriaPanel.tsx`
* **Acceptance Criteria:**
  * Bố cục Split-view: trái xem ảnh/PDF (zoom, xoay 90°, chuyển trang), `.docx` text, `onlinetext` HTML an toàn hoặc code `.asm`; phải hiển thị OCR text, cảnh báo chữ mờ (`illegible_warnings`), bảng điểm từng tiêu chí AI, badge provider/model (`Gemini` / `OpenAI` / `Fallback`).
  * Cho phép sửa điểm từng tiêu chí, nhận xét, chọn `Chấm lại bằng Gemini Pro` / `OpenAI`, và bấm `Duyệt điểm (Approve)` (kèm phím tắt chuyển SV trước/sau).
* **Verification Command:**
  * `Set-Location frontend; npm.cmd run build`

### `T15` — Frontend Photo Essay Manager & QR Modal
* **Status:** `TODO`
* **Suggested Owner:** Antigravity
* **Depends On:** `T02`, `T12`, `T13`
* **Owned Paths:**
  * `frontend/src/pages/PhotoEssaysPage.tsx`
  * `frontend/src/components/QrUploadModal.tsx`
  * `frontend/src/components/StudentMatchTable.tsx`
* **Acceptance Criteria:**
  * Kéo-thả upload nhiều ảnh/PDF scan, mở modal QR cho điện thoại quét chụp trực tiếp (auto-refresh số ảnh mới nhận).
  * Giao diện gom/tách trang ảnh thành từng bài thi, bảng xác nhận khớp sinh viên (highlight đỏ/vàng cho `low`/`unmatched`), nút chấm AI hàng loạt và mở thẳng sang Grading Workbench.
* **Verification Command:**
  * `Set-Location frontend; npm.cmd run build`

---

## Sprint 5 — LMS Grade Sync, UTB Excel Export & Polish

### `T16` — Safe Batch Grade Push to Moodle & Audit Log
* **Status:** `TODO`
* **Suggested Owner:** Codex
* **Depends On:** `T04`, `T11`
* **Owned Paths:**
  * `backend/app/services/grade_sync.py`
  * `backend/app/routers/sync.py`
  * `backend/tests/test_grade_sync.py`
* **Acceptance Criteria:**
  * Thêm routes `POST /assignments/{id}/push-grades` & `GET /assignments/{id}/sync-logs` trong `backend/app/routers/sync.py` (tự nạp qua auto-discovery, **không sửa `main.py`**).
  * Mặc định `dry_run=True` để trả bảng preview (`previous_lms_grade` vs `new_grade`).
  * Chỉ cho phép đẩy bản ghi `grade_status == "approved"`; nếu gọi thật với bản ghi chưa duyệt thì trả `PUSH_NOT_APPROVED`.
  * Hỗ trợ đẩy qua `rest_api` (`mod_assign_save_grades`) và fallback `web_session`, ghi đầy đủ vào `grade_sync_logs`.
* **Verification Command:**
  * `Set-Location backend; uv run pytest tests/test_grade_sync.py`

### `T17` — UTB 3-Sheet Excel Exporter (`DTP`, `DD`, `All`)
* **Status:** `DONE` (`ag-m1`, merged into `main` at `beb0c14`)
* **Suggested Owner:** Codex
* **Depends On:** `T01`
* **Owned Paths:**
  * `backend/app/services/excel_exporter.py`
  * `backend/app/routers/export.py`
  * `backend/tests/test_excel_exporter.py`
* **Acceptance Criteria:**
  * Xuất file `.xlsx` 3 sheet đúng thứ tự `DTP`, `DD`, `All`, định dạng chuẩn ĐH Tây Bắc (`BỘ GIÁO DỤC VÀ ĐÀO TẠO`, `TRƯỜNG ĐẠI HỌC TÂY BẮC`, `BẢNG ĐIỂM KIỂM TRA GIỮA KỲ VÀ BÀI TẬP`, công thức `TBĐQT`).
  * **Bắt buộc** đặt metadata workbook `wb.properties.creator = "Phan Trung Kiên"` và `wb.properties.lastModifiedBy = "Phan Trung Kiên"`.
  * Cung cấp `GET /api/v1/courses/{id}/gradebook` và `GET /api/v1/courses/{id}/export-utb-excel`.
  * Unit test kiểm chứng đọc lại bằng `openpyxl` đúng tên 3 sheet, giá trị và author metadata.
* **Verification Command:**
  * `Set-Location backend; uv run pytest tests/test_excel_exporter.py`

### `T18` — Frontend Gradebook, Sync Preview Modal & Excel Export UI
* **Status:** `TODO`
* **Suggested Owner:** Antigravity
* **Depends On:** `T02`, `T16`, `T17`
* **Owned Paths:**
  * `frontend/src/pages/GradebookPage.tsx`
  * `frontend/src/components/GradeSyncPreviewModal.tsx`
* **Acceptance Criteria:**
  * Bảng điểm tổng hợp sinh viên × bài tập, tô màu trạng thái (`ungraded` / `ai_draft` / `approved` / `synced`).
  * Modal đối chiếu `dry_run` trước khi đẩy điểm thật lên LMS, hiển thị log thành công/lỗi.
  * Nút tải file Excel 3 sheet chuẩn ĐH Tây Bắc.
* **Verification Command:**
  * `Set-Location frontend; npm.cmd run build`

### `T19` — Windows Startup Scripts, `.env.example` & `README.md`
* **Status:** `DONE` (`ag-m1`, merged into `main`)
* **Suggested Owner:** Antigravity
* **Depends On:** `T01`, `T02`
* **Owned Paths:**
  * `.env.example`
  * `README.md`
  * `scripts/setup.ps1`
  * `scripts/dev.ps1`
* **Acceptance Criteria:**
  * `.env.example` liệt kê đủ `GEMINI_API_KEY`, `OPENAI_API_KEY`, `AI_DEFAULT_PROVIDER=auto`, `GEMINI_MODEL_FAST=gemini-2.5-flash`, `GEMINI_MODEL_ACCURATE=gemini-2.5-pro`, `OPENAI_MODEL_FAST=gpt-4o-mini`, `OPENAI_MODEL_ACCURATE=gpt-4o`, `LMS_BASE_URL=https://lms.utb.edu.vn`.
  * `scripts/setup.ps1` chạy `uv sync` + `npm.cmd install`.
  * `scripts/dev.ps1` mở song song backend (`uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000`) và frontend (`npm.cmd run dev -- --host`).
  * `README.md` tiếng Việt hướng dẫn nhanh từ cài đặt tới chấm ảnh tự luận bằng điện thoại.
* **Verification Command:**
  * Kiểm tra cú pháp PowerShell bằng `[System.Management.Automation.Language.Parser]::ParseFile(...)` cho `scripts/setup.ps1` và `scripts/dev.ps1`.

### `T20` — End-to-End Integration & Smoke Verification
* **Status:** `TODO`
* **Suggested Owner:** Codex / Antigravity
* **Depends On:** `T01`–`T19`
* **Owned Paths:**
  * `backend/tests/test_e2e_flow.py`
* **Acceptance Criteria:**
  * Test trọn luồng với mock LMS + mock AI: import offline -> tạo rubric -> chấm AI (fallback Gemini -> OpenAI) -> duyệt điểm -> `dry_run` push -> push thật -> audit log -> xuất Excel 3 sheet kiểm tra metadata `"Phan Trung Kiên"`.
  * Toàn bộ test backend pass và `frontend` build sạch không lỗi TypeScript.
* **Verification Command:**
  * `Set-Location backend; uv run pytest; Set-Location ../frontend; npm.cmd run build`

---

## Ready-to-use Codex Prompts (Copy-paste để giao việc)

### Kickoff `T01` (Backend Scaffold)
```text
Đọc AGENTS.md, docs/PLAN.md, docs/API_CONTRACT.md và docs/CODEX_TASKS.md.
Nhận task T01 (đổi status sang IN_PROGRESS trước khi sửa).
Tạo backend FastAPI + SQLAlchemy + SQLite dùng uv (nhắm Python >=3.12,<3.14) với đầy đủ 11 bảng, Pydantic v2 schemas, Fernet security, và endpoints health + settings/ai.
Chỉ sửa các file trong Owned Paths của T01. Không đụng moodle_grader.py hay các thư mục dữ liệu học phần.
Chạy Verification Command của T01, sau đó cập nhật status sang DONE trong docs/CODEX_TASKS.md.
```

### Kickoff `T03` (Dual AI Engine — sau khi T01 xong)
```text
Đọc AGENTS.md, docs/API_CONTRACT.md và task T03 trong docs/CODEX_TASKS.md.
Nhận task T03 và triển khai Dual AI Grading Engine: Gemini (google-genai: gemini-2.5-flash / gemini-2.5-pro) làm primary, OpenAI (openai: gpt-4o-mini / gpt-4o) làm fallback khi provider="auto".
Dùng Structured Output khớp AIGradeResultPayload, prompt 2 giai đoạn (OCR + Rubric), làm tròn điểm, retry/concurrency, và unit tests dùng mock (không gọi API thật).
Chỉ sửa các file trong Owned Paths của T03. Chạy pytest và cập nhật status trong docs/CODEX_TASKS.md.
```

### Kickoff `T04` (Hybrid Moodle Connector — song song với T03)
```text
Đọc AGENTS.md, docs/API_CONTRACT.md và task T04 trong docs/CODEX_TASKS.md.
Nhận task T04 và triển khai MoodleRestClient + MoodleSessionClient + HybridMoodleConnector cho https://lms.utb.edu.vn kèm unit tests dùng httpx MockTransport.
Chỉ sửa các file trong Owned Paths của T04. Chạy pytest và cập nhật status trong docs/CODEX_TASKS.md.
```
