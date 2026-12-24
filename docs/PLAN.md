# Kế hoạch Phát triển Web App `UTB-LMS Assistant`

> Phiên bản: `1.0` | Ngày lập: `2026-12-24` | Repository: `https://github.com/kienutb/utb-lms.git` | Mục tiêu: Phát triển song song giữa **Antigravity** và **OpenAI Codex** (làm Web App trước).

---

## 1. Bối cảnh & Hiện trạng Workspace

Kết quả quét thư mục `d:\coding\utb-lms` trước khi bắt đầu phát triển Web App:

* **Mã nguồn hiện tại:** [moodle_grader.py](../moodle_grader.py) (213 dòng, Python CLI offline) chỉ đọc file `*participants*.xlsx` + quét `_assignsubmission_file` trong `.zip`/thư mục để đánh dấu `0`/`1` và xuất Excel.
* **Dữ liệu học phần thực tế hiện có (phải giữ nguyên, không chỉnh sửa):**
  * `NLHDH-2252/` (`courseid_6798`, `252_ICT0093`): 9 bài tập `.zip`, `courseid_6798_participants.xlsx`, `Ket_qua_nop_bai_NLHDH-2252.xlsx`.
  * `Vixuly-252/` (`courseid_7056`, `252_ICT0095_01`): 12 bài tập `.zip`, thư mục bài nộp, `courseid_7056_participants.xlsx`, `Ket_qua_nop_bai_Vixuly-252.xlsx`.
  * `XLTHS-2522/` (`courseid_6789`, `252_ICT0078_02`): 9 bài tập `.zip` (có bài `Kiểm tra`, `Nộp vở bài tập`), `courseid_6789_participants.xlsx`, `Ket_qua_nop_bai_XLTHS-2522.xlsx`.
  * Ngoài ra ở root có `252_ICT0095_02-Bài tập lớn-19701.zip`.
* **Thống kê định dạng bài nộp thực tế (toàn bộ file `.zip`):**
  * **1.132** bài nộp tệp (`assignsubmission_file`) và **60** bài nộp văn bản trực tuyến (`assignsubmission_onlinetext`).
  * **722 ảnh chụp/ảnh màn hình** (`.png`: 533, `.jpg`: 162, `.jpeg`: 27), **207 `.docx`**, **88 `.pdf`**, **85 `.zip`/`.rar`** (50 `.zip`, 35 `.rar`), **41 `.html`**, **13 `.asm`**, **8 `.pptx`**, **3 `.txt`**.
* **Định dạng bảng điểm UTB hiện dùng:** 3 sheet (`DTP`, `DD`, `All`), trong đó mẫu chính thức ĐH Tây Bắc (`Vixuly-252`, `XLTHS-2522`) có header `BỘ GIÁO DỤC VÀ ĐÀO TẠO` / `TRƯỜNG ĐẠI HỌC TÂY BẮC` / `BẢNG ĐIỂM KIỂM TRA GIỮA KỲ VÀ BÀI TẬP` và các cột `STT`, `MÃ SV`, `HỌ VÀ TÊN`, `LỚP`, `CHUYÊN CẦN`, `BÀI TẬP`, `BÀI TẬP NHÓM`, `GIỮA KỲ 1`, `TBĐQT`, `GHI CHÚ`.
* **Môi trường phát triển Windows:** Python `3.15.2` (và `3.14`), `uv 0.14.0`, Node.js `v26.1.0`, `npm.cmd 11.13.0` (dùng `npm.cmd` vì PowerShell chặn `npm.ps1`), Windows PowerShell 5.1.

---

## 2. Kiến trúc tổng thể (Web App Local-First)

```mermaid
flowchart LR
    U["Giảng viên (Desktop Browser)"] --> FE["Frontend: React + Vite + TS + Tailwind"]
    M["Điện thoại GV (Quét QR LAN)"] --> FE
    FE -->|"REST JSON / Multipart"| BE["Backend: FastAPI + Uvicorn"]
    BE --> DB[("SQLite + Local File Cache")]
    BE --> LMS["Hybrid Moodle Connector"]
    LMS -->|"REST API / Web Session"| UTB["Tây Bắc LMS (lms.utb.edu.vn)"]
    BE --> PREP["File & Image Preprocessor (Pillow / PyMuPDF / docx)"]
    PREP --> AI["Dual AI Grading Engine"]
    AI -->|"1. Primary"| GEM["Google Gemini API (2.5 Flash / Pro)"]
    AI -->|"2. Fallback"| OAI["OpenAI API (GPT-4o-mini / GPT-4o)"]
    BE --> XLS["UTB Excel Exporter (openpyxl: DTP / DD / All)"]
```

### Stack công nghệ lựa chọn
* **Backend (`backend/`):** Python `3.13` (quản lý bằng `uv`), `FastAPI`, `SQLAlchemy 2.x` + `SQLite`, `Pydantic v2`, `httpx`, `beautifulsoup4`, `google-genai`, `openai`, `Pillow`, `PyMuPDF (fitz)`, `python-docx`, `openpyxl`, `qrcode`, `cryptography` (mã hóa token/cookie lưu cục bộ).
* **Frontend (`frontend/`):** `React 19`, `Vite`, `TypeScript`, `Tailwind CSS`, `@tanstack/react-query`, `react-router-dom`, `lucide-react`, `zod`.
* **Chiến lược bảo mật cục bộ:** Ứng dụng chạy trên `localhost:8000` / `localhost:5173` (mở LAN có kiểm soát chỉ cho endpoint mobile upload `/api/v1/mobile/{token}/*` có token ngắn hạn hết hạn tự động). Không đưa API key xuống Frontend.

---

## 3. Cấu trúc thư mục mục tiêu

```text
d:\coding\utb-lms\
├── AGENTS.md                       # Quy tắc chung cho Codex & Antigravity
├── .gitignore                      # Chặn dữ liệu sinh viên, .env, SQLite, build artifacts
├── .env.example                    # Mẫu biến môi trường (Gemini/OpenAI/LMS)
├── README.md                       # Hướng dẫn cài đặt & chạy Web App
├── moodle_grader.py                # [GIỮ NGUYÊN] CLI legacy offline
├── NLHDH-2252/ Vixuly-252/ XLTHS-2522/  # [GIỮ NGUYÊN] Dữ liệu học phần gốc
├── docs/
│   ├── PLAN.md                     # Tài liệu này
│   ├── API_CONTRACT.md             # Chuẩn DB schema, REST endpoints & AI JSON schema
│   └── CODEX_TASKS.md              # Bảng task song song T01-T20 + prompt giao Codex
├── scripts/
│   ├── setup.ps1                   # Cài đặt backend (uv) + frontend (npm.cmd)
│   └── dev.ps1                     # Khởi chạy 1-click backend + frontend trên Windows
├── backend/
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py                 # FastAPI app, CORS, router registration, error envelope
│   │   ├── config.py               # Settings (.env, paths, encryption key)
│   │   ├── db.py                   # SQLAlchemy engine, session, init_db
│   │   ├── models.py               # 11 bảng SQLite theo API_CONTRACT.md
│   │   ├── schemas.py              # Pydantic v2 request/response & AI output schemas
│   │   ├── security.py             # Fernet encrypt/decrypt cho LMS credentials & tokens
│   │   ├── services/
│   │   │   ├── moodle_rest.py      # Moodle REST API client
│   │   │   ├── moodle_session.py   # Moodle Web Session client (sesskey + modedit)
│   │   │   ├── offline_importer.py # Nâng cấp moodle_grader.py (file + onlinetext)
│   │   │   ├── file_preprocessor.py# Pillow/PyMuPDF/docx/html/asm preprocessing
│   │   │   ├── ai_providers/
│   │   │   │   ├── base.py         # AIProvider abstract interface
│   │   │   │   ├── gemini.py       # Primary: google-genai (2.5 Flash / Pro)
│   │   │   │   └── openai_client.py# Secondary/Fallback: openai (gpt-4o-mini / gpt-4o)
│   │   │   ├── ai_grader.py        # Orchestrator 2 bước (OCR + Rubric) & fallback logic
│   │   │   ├── photo_batch.py      # Gom trang ảnh, OCR tự khớp MSSV/họ tên
│   │   │   ├── grade_sync.py       # Đẩy điểm an toàn (dry-run + batch + audit log)
│   │   │   └── excel_exporter.py   # Xuất Excel 3 sheet UTB (Author: Phan Trung Kiên)
│   │   └── routers/                # Các route module theo API_CONTRACT.md
│   └── tests/                      # Unit & integration tests (dùng mock PII)
└── frontend/
    ├── package.json
    ├── vite.config.ts
    └── src/
        ├── api/                    # Typed API client + React Query hooks
        ├── types/                  # TypeScript types khớp 1-1 với API_CONTRACT.md
        ├── components/             # Layout, modals, image/PDF viewer, rubric editor
        └── pages/                  # Dashboard, Settings, Courses, Assignments,
                                    # GradingWorkbench, PhotoEssays, MobileUpload, Gradebook
```

---

## 4. Thiết kế chi tiết 5 phân hệ cốt lõi

### 4.1. Hybrid Moodle Connector (`lms.utb.edu.vn`)
Moodle core Web Services API hỗ trợ rất tốt đọc dữ liệu và ghi điểm, nhưng **không có hàm core chuẩn để tạo mới `mod_assign`**. Do đó app dùng cơ chế 2 lớp + chế độ offline:
1. **Lớp REST API (`/webservice/rest/server.php`):**
   * Lấy khóa học: `core_enrol_get_users_courses`.
   * Lấy danh sách sinh viên chuẩn `userid` + MSSV (`username`): `core_enrol_get_enrolled_users`.
   * Lấy bài tập: `mod_assign_get_assignments`.
   * Lấy bài nộp & file đính kèm: `mod_assign_get_submissions` (tải qua `pluginfile.php?token=...`).
   * Đẩy điểm + nhận xét: `mod_assign_save_grade` / `mod_assign_save_grades`.
2. **Lớp Web Session (`MoodleSession` + `sesskey`):**
   * Đăng nhập trực tiếp hoặc nhập cookie phiên từ trình duyệt (hỗ trợ cả trường hợp trường bật SSO Google `@utb.edu.vn`).
   * Tạo/sửa/nhân bản bài tập qua form `/course/modedit.php?add=assign&course={id}&section={n}`.
   * Dự phòng đọc bài nộp / lưu điểm nếu admin trường tắt Web Services API.
3. **Offline Importer (nâng cấp từ `moodle_grader.py`):**
   * Đọc file `*participants*.xlsx` + các `.zip`/thư mục bài nộp.
   * Hỗ trợ đầy đủ cả `_assignsubmission_file` **lẫn** `_assignsubmission_onlinetext` (60 bài bị bản cũ bỏ sót).
   * Chuẩn hóa Unicode NFC/NFD khi so khớp tên tiếng Việt & tên sinh viên Lào, kèm danh sách cảnh báo để giảng viên khớp thủ công những trường hợp mơ hồ.

### 4.2. Ra bài tập & Nhân bản đa lớp + Quản lý Rubric
* Form tạo bài tập trực tiếp lên LMS: chọn học phần, tuần/section, tiêu đề, đề bài (hỗ trợ AI gợi ý/chuẩn hóa), file đính kèm, hạn mở/hạn nộp/cutoff, thang điểm, loại nộp (`file` / `onlinetext`), dung lượng & định dạng cho phép.
* **Nhân bản (Clone) bài tập:** 1 lần tạo → đẩy sang nhiều lớp song song (ví dụ `ICT0095_01` và `ICT0095_02`).
* **Rubric Manager:** Mỗi bài tập gắn 1 hoặc nhiều phiên bản Rubric gồm danh sách tiêu chí (`criterion_id`, `title`, `description`, `max_score`, `sample_answer`). Hỗ trợ AI sinh bản nháp Rubric từ đề bài & đáp án mẫu.

### 4.3. Dual AI Grading Engine (Ưu tiên Gemini, Fallback OpenAI)
* **Thứ tự ưu tiên bắt buộc:**
  1. **Google Gemini (`google-genai`):** Mặc định `gemini-2.5-flash` (nhanh, chi phí thấp cho ảnh bài tập/bài viết rõ); tùy chọn `gemini-2.5-pro` (cho bài tự luận dài, nhiều công thức toán XLTHS, sơ đồ/lịch CPU, code Assembly).
  2. **OpenAI (`openai`):** `gpt-4o-mini` / `gpt-4o` làm provider thứ cấp hoặc tự động fallback khi Gemini lỗi mạng/HTTP 429/5xx/quota.
* **Quy trình chấm AI 2 bước (hoặc 1 call structured JSON với prompt 2 giai đoạn):**
  * *Bước 1 — Trích xuất (OCR & Hiểu nội dung):* Chuyển chữ viết tay tiếng Việt, công thức (LaTeX), bảng tính, code (`.asm`) thành văn bản có cấu trúc; tách `detected_student_name`, `detected_mssv`; liệt kê `illegible_warnings` cho đoạn chữ mờ/nghi ngờ.
  * *Bước 2 — Đối chiếu Rubric & Chấm điểm:* Chấm điểm từng tiêu chí, giải thích lý do dựa trên bằng chứng bài làm, tính `raw_total`, áp dụng làm tròn cấu hình (`none` / `0.25` / `0.5`), sinh `feedback_vi` ngắn gọn và `improvement_suggestions`.
* **Theo dõi chi phí & an toàn:** Lưu `provider_used`, `model_used`, `token_usage` (`input_tokens`, `output_tokens`) cho từng lượt chấm. Hỗ trợ giới hạn concurrency (`Semaphore`) và retry exponential backoff.

### 4.4. Chấm bài tự luận qua ảnh chụp & QR Điện thoại (LAN)
* **Nạp ảnh linh hoạt:** Kéo-thả hàng loạt ảnh/PDF scan trên máy tính, hoặc bấm **"Chụp bằng điện thoại"** → hiển thị mã QR trỏ đến `http://<LAN_IP>:<PORT>/mobile-upload/<token>` (token dùng cho 1 batch, có hạn TTL mặc định 2 giờ).
* **Tiền xử lý ảnh (`file_preprocessor.py`):** Tự xoay theo EXIF, resize hợp lý (giữ độ nét chữ viết tay ~1600–2048px cạnh dài), tăng nhẹ tương phản, chuyển trang PDF sang PNG (`PyMuPDF`), trích text `.docx`/`.html`/`.asm` và render ảnh nhúng trong `.docx` nếu có.
* **Gom trang & tự khớp sinh viên:** Hỗ trợ gộp nhiều trang ảnh vào 1 bài thi (`group_key` / `page_order`). AI OCR đọc tên/MSSV trang đầu → fuzzy match với danh sách `students` của lớp (chuẩn hóa dấu, xử lý tên Lào & tên trùng) → gắn `match_confidence` (`high` / `medium` / `low` / `unmatched`) để giảng viên xác nhận trước khi chấm.

### 4.5. Duyệt điểm Split-View, Đẩy điểm an toàn & Xuất Excel UTB
* **Grading Workbench (Split-View):** Cột trái xem ảnh/PDF (zoom, xoay 90°, chuyển trang, xem `onlinetext`/code); cột phải hiển thị OCR text, cảnh báo chữ mờ, bảng điểm từng tiêu chí AI chấm (sửa trực tiếp điểm + nhận xét), nút `Chấm lại bằng Gemini Pro` / `Chấm lại bằng OpenAI`, nút `Duyệt điểm`.
* **Safe Batch Grade Push:** Luôn hỗ trợ `dry_run: true` để xem bảng đối chiếu điểm cũ trên LMS vs điểm mới trước khi xác nhận đẩy thật; ghi toàn bộ lịch sử vào bảng `grade_sync_logs`.
* **UTB Excel Exporter:** Xuất file `.xlsx` 3 sheet (`DTP`, `DD`, `All`) giữ đúng cấu trúc tiêu đề ĐH Tây Bắc, công thức `TBĐQT` chuẩn và metadata tác giả `creator = lastModifiedBy = "Phan Trung Kiên"`.

---

## 5. Lộ trình 5 Sprint & Phối hợp song song (Antigravity ↔ Codex)

| Sprint | Mục tiêu | Track Backend / Core | Track Frontend / Integration |
| :--- | :--- | :--- | :--- |
| **Sprint 1** | Nền tảng & Kết nối lõi | `T01` (Backend scaffold + DB), `T03` (Dual AI Engine), `T04` (Hybrid Moodle Connector) | `T02` (Frontend scaffold + typed API client) |
| **Sprint 2** | Đồng bộ LMS & Offline Import | `T05` (Offline importer nâng cấp), `T06` (Course/Roster/Submission sync API) | `T07` (Login/Settings, Course Dashboard, Roster & Submissions UI) |
| **Sprint 3** | Ra bài tập & Rubric | `T08` (Assignment Creator/Clone + Rubric CRUD + AI Rubric) | `T09` (Assignment Creator & Rubric Editor UI) |
| **Sprint 4** | Xử lý tài liệu, AI Grader & Ảnh tự luận | `T10` (Preprocessor), `T11` (Batch AI grading), `T12` (Photo Batch + OCR match), `T13` (QR LAN API + mobile page) | `T14` (Split-view Workbench), `T15` (Photo Essay Manager) |
| **Sprint 5** | Đẩy điểm LMS, Excel UTB & Hoàn thiện | `T16` (Batch grade sync + audit log), `T17` (Excel 3 sheet), `T20` (Integration tests) | `T18` (Gradebook & Sync Preview UI), `T19` (Scripts Windows + README) |

> Chi tiết `Owned Paths`, `Acceptance Criteria`, `Verification Command` và prompt giao việc cho Codex xem tại [CODEX_TASKS.md](./CODEX_TASKS.md).

---

## 6. Rủi ro kỹ thuật & Phương án xử lý

| Rủi ro | Mức độ | Phương án giảm thiểu |
| :--- | :--- | :--- |
| LMS trường tắt Web Services hoặc không cấp token `moodle_mobile_app` | Cao | Thiết kế sẵn `MoodleSessionClient` nhập cookie `MoodleSession` + giữ chế độ Import Offline `.zip`/Excel. |
| Sinh viên đăng nhập qua SSO Google `@utb.edu.vn` | Trung bình | Cho phép dán cookie/sesskey hoặc bổ sung Playwright browser login helper cục bộ ở Sprint sau nếu cần. |
| Chữ viết tay mờ, ảnh chụp nghiêng/ngược sáng | Cao | `Pillow` tự xoay EXIF + tăng tương phản; AI bắt buộc trả `illegible_warnings` và `confidence`; giảng viên duyệt thủ công. |
| Tên sinh viên Lào / trùng tên khi nhập ảnh giấy hoặc `.zip` offline | Trung bình | Ưu tiên khớp theo `userid`/`MSSV`; nếu không có MSSV dùng fuzzy match có cảnh báo bắt buộc xác nhận thủ công. |
| Lỗi build wheel Python 3.15 trên Windows | Cao | Cố định môi trường ảo backend bằng Python `3.13` qua `uv`. |
| Vượt hạn ngạch/lỗi API Gemini khi chấm hàng loạt | Trung bình | Giới hạn concurrency, retry backoff và tự fallback sang OpenAI (`provider="auto"`). |
| Ghi nhầm/ghi đè điểm sinh viên lên LMS | Rất cao | Khóa `dry_run` preview trước khi đẩy, chỉ đẩy bản ghi có `status="approved"`, lưu snapshot điểm cũ trong `grade_sync_logs`. |
