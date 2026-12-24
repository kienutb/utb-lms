# API & Database Contract — UTB-LMS Assistant

> **Single Source of Truth** cho Backend (`FastAPI` + `SQLite`), Frontend (`React + TS`), và Dual AI Engine (`Gemini` primary + `OpenAI` fallback). Mọi thay đổi schema phải được cập nhật tại file này trước khi implement.

* Base URL (dev): `http://localhost:8000/api/v1`
* Encoding: `UTF-8`, JSON snake_case
* Datetime: ISO 8601 UTC (`2026-12-24T03:10:00Z`)

---

## 1. Response & Error Envelope

### Thành công
```json
{
  "ok": true,
  "data": {}
}
```

### Lỗi
```json
{
  "ok": false,
  "error": {
    "code": "LMS_AUTH_FAILED",
    "message": "Không thể xác thực với Tây Bắc LMS. Vui lòng kiểm tra token hoặc cookie phiên.",
    "details": {}
  }
}
```

### Mã lỗi chuẩn (`error.code`)
| Code | HTTP | Ý nghĩa |
| :--- | :--- | :--- |
| `VALIDATION_ERROR` | 422 | Tham số hoặc payload không hợp lệ |
| `NOT_FOUND` | 404 | Không tìm thấy tài nguyên |
| `CONFLICT` | 409 | Dữ liệu trùng lặp hoặc xung đột trạng thái |
| `LMS_NOT_CONNECTED` | 400 | Chưa cấu hình kết nối LMS |
| `LMS_AUTH_FAILED` | 401 | Sai token / cookie `MoodleSession` hết hạn |
| `LMS_REQUEST_FAILED` | 502 | Lỗi gọi Moodle API / HTML form |
| `AI_PROVIDER_ERROR` | 502 | Cả provider chính và fallback đều lỗi |
| `AI_KEY_MISSING` | 400 | Chưa cấu hình Gemini/OpenAI API key |
| `INVALID_MOBILE_TOKEN` | 401 | Token QR mobile không hợp lệ hoặc đã hết hạn |
| `PUSH_NOT_APPROVED` | 400 | Có bản ghi chưa duyệt (`approved`) khi yêu cầu đẩy điểm |
| `INTERNAL_ERROR` | 500 | Lỗi nội bộ không mong muốn |

---

## 2. SQLite Schema (11 bảng)

Tất cả khóa chính `id` là `INTEGER PRIMARY KEY AUTOINCREMENT` (trừ khi ghi rõ). Khóa ngoại bật `PRAGMA foreign_keys = ON`.

### 2.1. `lms_connections`
| Cột | Kiểu | Ghi chú |
| :--- | :--- | :--- |
| `id` | INTEGER PK | |
| `base_url` | TEXT NOT NULL | Mặc định `https://lms.utb.edu.vn` |
| `auth_mode` | TEXT NOT NULL | `rest_token` \| `web_session` \| `hybrid` |
| `username` | TEXT | Tên đăng nhập Moodle (nếu có) |
| `display_name` | TEXT | Tên giảng viên trên LMS |
| `moodle_user_id` | INTEGER | `userid` trên Moodle |
| `encrypted_ws_token` | TEXT | Mã hóa bằng Fernet |
| `encrypted_session_cookie` | TEXT | Cookie `MoodleSession`, mã hóa Fernet |
| `sesskey` | TEXT | Moodle CSRF `sesskey` |
| `rest_enabled` | INTEGER DEFAULT 0 | `0`/`1` |
| `session_enabled` | INTEGER DEFAULT 0 | `0`/`1` |
| `is_active` | INTEGER DEFAULT 1 | Chỉ 1 kết nối active |
| `last_verified_at` | TEXT | ISO timestamp |
| `created_at`, `updated_at` | TEXT NOT NULL | |

### 2.2. `courses`
| Cột | Kiểu | Ghi chú |
| :--- | :--- | :--- |
| `id` | INTEGER PK | ID nội bộ |
| `moodle_course_id` | INTEGER UNIQUE | `NULL` nếu import offline |
| `shortname` | TEXT NOT NULL | VD: `252_ICT0095_01` |
| `fullname` | TEXT NOT NULL | VD: `Vi xử lý - K64 CNTT A` |
| `semester` | TEXT | VD: `Học kỳ 2 năm học 2025-2026` |
| `source` | TEXT NOT NULL | `lms` \| `offline` |
| `local_dir` | TEXT | Đường dẫn thư mục offline (nếu có) |
| `last_synced_at` | TEXT | |
| `created_at`, `updated_at` | TEXT NOT NULL | |

### 2.3. `students`
| Cột | Kiểu | Ghi chú |
| :--- | :--- | :--- |
| `id` | INTEGER PK | |
| `course_id` | INTEGER FK -> `courses.id` | ON DELETE CASCADE |
| `moodle_user_id` | INTEGER | Nullable cho offline |
| `mssv` | TEXT NOT NULL | `Username` từ Moodle (VD: `2023a0832`) |
| `first_name` | TEXT | |
| `last_name` | TEXT | |
| `full_name` | TEXT NOT NULL | `Last name + First name` |
| `normalized_name` | TEXT NOT NULL | Chữ thường, chuẩn hóa NFC để fuzzy match |
| `email` | TEXT | |
| `class_group` | TEXT | Lớp hành chính / nhóm |
| `created_at` | TEXT NOT NULL | |
| UNIQUE | `(course_id, mssv)` | |

### 2.4. `assignments`
| Cột | Kiểu | Ghi chú |
| :--- | :--- | :--- |
| `id` | INTEGER PK | |
| `course_id` | INTEGER FK -> `courses.id` | ON DELETE CASCADE |
| `moodle_assign_id` | INTEGER | Instance ID (`assignmentid` dùng cho `mod_assign_save_grade`) |
| `moodle_cmid` | INTEGER | Course module ID (`cmid` dùng cho URL `/mod/assign/view.php?id=...`) |
| `section_number` | INTEGER | Tuần / chương trên LMS |
| `title` | TEXT NOT NULL | |
| `description_html` | TEXT | Đề bài / hướng dẫn |
| `max_grade` | REAL DEFAULT 10.0 | Thang điểm |
| `category` | TEXT DEFAULT `'homework'` | `attendance` \| `homework` \| `group` \| `midterm` \| `essay_photo` |
| `allow_file` | INTEGER DEFAULT 1 | `0`/`1` |
| `allow_onlinetext` | INTEGER DEFAULT 0 | `0`/`1` |
| `open_at`, `due_at`, `cutoff_at` | TEXT | ISO timestamp |
| `source` | TEXT NOT NULL | `lms` \| `offline` \| `photo_local` |
| `active_rubric_id` | INTEGER | Nullable FK logic tới `rubrics.id` |
| `last_synced_at` | TEXT | |
| `created_at`, `updated_at` | TEXT NOT NULL | |

### 2.5. `rubrics`
| Cột | Kiểu | Ghi chú |
| :--- | :--- | :--- |
| `id` | INTEGER PK | |
| `assignment_id` | INTEGER FK -> `assignments.id` | ON DELETE CASCADE |
| `name` | TEXT NOT NULL | |
| `version` | INTEGER DEFAULT 1 | |
| `rounding_step` | REAL DEFAULT 0.25 | `0` (không làm tròn) \| `0.25` \| `0.5` |
| `prompt_instructions` | TEXT | Hướng dẫn bổ sung cho AI khi chấm |
| `sample_answer` | TEXT | Đáp án mẫu toàn bài |
| `criteria_json` | TEXT NOT NULL | JSON array của `RubricCriterion` |
| `created_at`, `updated_at` | TEXT NOT NULL | |

**Cấu trúc `RubricCriterion`:**
```json
{
  "criterion_id": "c1",
  "title": "Xác định phương trình sai phân",
  "description": "Viết đúng phương trình và điều kiện ban đầu",
  "max_score": 3.0,
  "sample_answer": "y[n] - 0.5y[n-1] = x[n]"
}
```

### 2.6. `submissions`
| Cột | Kiểu | Ghi chú |
| :--- | :--- | :--- |
| `id` | INTEGER PK | |
| `assignment_id` | INTEGER FK -> `assignments.id` | ON DELETE CASCADE |
| `student_id` | INTEGER FK -> `students.id` | Nullable chỉ với bài ảnh chưa khớp SV |
| `moodle_submission_id` | INTEGER | |
| `attempt_number` | INTEGER DEFAULT 0 | |
| `submission_type` | TEXT NOT NULL | `file` \| `onlinetext` \| `mixed` \| `photo_essay` \| `none` |
| `status` | TEXT NOT NULL | `submitted` \| `draft` \| `missing` \| `late` |
| `onlinetext_html` | TEXT | Nội dung nộp trực tuyến (nếu có) |
| `submitted_at` | TEXT | |
| `lms_current_grade` | REAL | Điểm hiện có trên Moodle (để đối soát) |
| `lms_feedback` | TEXT | Nhận xét hiện có trên Moodle |
| `final_grade` | REAL | Điểm cuối cùng giảng viên chốt |
| `final_feedback` | TEXT | Nhận xét cuối cùng |
| `grade_status` | TEXT DEFAULT `'ungraded'` | `ungraded` \| `ai_draft` \| `approved` \| `synced` |
| `photo_batch_id` | INTEGER | Nullable FK -> `photo_batches.id` |
| `match_confidence` | TEXT | `high` \| `medium` \| `low` \| `manual` |
| `created_at`, `updated_at` | TEXT NOT NULL | |

### 2.7. `submission_files`
| Cột | Kiểu | Ghi chú |
| :--- | :--- | :--- |
| `id` | INTEGER PK | |
| `submission_id` | INTEGER FK -> `submissions.id` | ON DELETE CASCADE |
| `original_filename` | TEXT NOT NULL | |
| `local_path` | TEXT NOT NULL | Đường dẫn file gốc đã cache |
| `preprocessed_path` | TEXT | Đường dẫn ảnh đã xoay/nén (nếu là ảnh/PDF page) |
| `mime_type` | TEXT | |
| `file_size` | INTEGER | bytes |
| `page_order` | INTEGER DEFAULT 0 | Thứ tự trang (dùng cho bài tự luận nhiều ảnh) |
| `source_url` | TEXT | URL gốc trên Moodle (nếu có) |
| `sha256` | TEXT | Tránh tải trùng |
| `created_at` | TEXT NOT NULL | |

### 2.8. `photo_batches`
| Cột | Kiểu | Ghi chú |
| :--- | :--- | :--- |
| `id` | INTEGER PK | |
| `course_id` | INTEGER FK -> `courses.id` | ON DELETE CASCADE |
| `assignment_id` | INTEGER FK -> `assignments.id` | ON DELETE SET NULL |
| `title` | TEXT NOT NULL | VD: `Kiểm tra giữa kỳ - Ca 1` |
| `status` | TEXT DEFAULT `'uploading'` | `uploading` \| `matching` \| `ready` \| `grading` \| `completed` |
| `total_images` | INTEGER DEFAULT 0 | |
| `created_at`, `updated_at` | TEXT NOT NULL | |

### 2.9. `ai_grade_results`
| Cột | Kiểu | Ghi chú |
| :--- | :--- | :--- |
| `id` | INTEGER PK | |
| `submission_id` | INTEGER FK -> `submissions.id` | ON DELETE CASCADE |
| `rubric_id` | INTEGER FK -> `rubrics.id` | ON DELETE SET NULL |
| `provider_used` | TEXT NOT NULL | `gemini` \| `openai` |
| `model_used` | TEXT NOT NULL | VD: `gemini-2.5-flash`, `gpt-4o-mini` |
| `fallback_triggered` | INTEGER DEFAULT 0 | `1` nếu phải fallback từ Gemini sang OpenAI |
| `ocr_text` | TEXT | |
| `detected_student_name` | TEXT | |
| `detected_mssv` | TEXT | |
| `illegible_warnings_json` | TEXT | JSON array string |
| `criteria_scores_json` | TEXT NOT NULL | JSON array của `CriterionScore` |
| `raw_total` | REAL NOT NULL | |
| `rounded_total` | REAL NOT NULL | |
| `confidence` | REAL | `0.0` - `1.0` |
| `feedback_vi` | TEXT | |
| `improvement_suggestions_json` | TEXT | JSON array string |
| `input_tokens` | INTEGER DEFAULT 0 | |
| `output_tokens` | INTEGER DEFAULT 0 | |
| `latency_ms` | INTEGER DEFAULT 0 | |
| `is_override` | INTEGER DEFAULT 0 | `1` nếu giảng viên đã sửa điểm |
| `override_note` | TEXT | |
| `created_at`, `updated_at` | TEXT NOT NULL | |

### 2.10. `grade_sync_logs`
| Cột | Kiểu | Ghi chú |
| :--- | :--- | :--- |
| `id` | INTEGER PK | |
| `assignment_id` | INTEGER FK -> `assignments.id` | ON DELETE CASCADE |
| `submission_id` | INTEGER FK -> `submissions.id` | ON DELETE CASCADE |
| `student_id` | INTEGER FK -> `students.id` | ON DELETE CASCADE |
| `previous_lms_grade` | REAL | Snapshot trước khi ghi đè |
| `pushed_grade` | REAL NOT NULL | |
| `pushed_feedback` | TEXT | |
| `method` | TEXT NOT NULL | `rest_api` \| `web_session` |
| `status` | TEXT NOT NULL | `success` \| `failed` \| `skipped` |
| `error_message` | TEXT | |
| `pushed_at` | TEXT NOT NULL | |

### 2.11. `mobile_upload_sessions`
| Cột | Kiểu | Ghi chú |
| :--- | :--- | :--- |
| `id` | INTEGER PK | |
| `photo_batch_id` | INTEGER FK -> `photo_batches.id` | ON DELETE CASCADE |
| `token` | TEXT UNIQUE NOT NULL | Random URL-safe token |
| `lan_url` | TEXT NOT NULL | VD: `http://192.168.1.10:5173/mobile-upload/<token>` |
| `is_active` | INTEGER DEFAULT 1 | |
| `expires_at` | TEXT NOT NULL | Mặc định +2 giờ |
| `upload_count` | INTEGER DEFAULT 0 | |
| `created_at` | TEXT NOT NULL | |

---

## 3. Dual AI Output Schema (`AIGradeResultPayload`)

Schema này dùng chung cho **Gemini Structured Output** (`response_schema`) và **OpenAI Structured Output** (`json_schema` / `response_format`), đồng thời ánh xạ 1-1 sang TypeScript interface ở Frontend:

```json
{
  "provider_used": "gemini",
  "model_used": "gemini-2.5-flash",
  "fallback_triggered": false,
  "ocr_text": "Nội dung bài làm trích xuất (công thức viết dạng LaTeX nếu có)",
  "detected_student_name": "Nguyễn Văn A",
  "detected_mssv": "2023a0001",
  "illegible_warnings": ["Dòng 4 trang 1 bị mờ ở dấu hệ số"],
  "criteria_scores": [
    {
      "criterion_id": "c1",
      "title": "Xác định phương trình sai phân",
      "score": 2.5,
      "max_score": 3.0,
      "reasoning": "Thiết lập đúng dạng phương trình nhưng nhầm dấu hệ số a1."
    }
  ],
  "raw_total": 7.75,
  "rounded_total": 7.75,
  "confidence": 0.88,
  "feedback_vi": "Bài làm rõ ràng, nắm chắc phương pháp biến đổi Z; cần kiểm tra lại dấu ở bước 2.",
  "improvement_suggestions": ["Kiểm tra lại dấu khi chuyển vế phương trình sai phân."],
  "token_usage": {
    "input_tokens": 1820,
    "output_tokens": 410,
    "latency_ms": 2340
  }
}
```

### Quy ước lựa chọn Provider & Model
* Request parameter `provider`: `"auto"` (mặc định) | `"gemini"` | `"openai"`.
* Request parameter `quality`: `"fast"` (mặc định) | `"accurate"`.
* Ánh xạ mặc định:
  * `gemini` + `fast` -> `gemini-2.5-flash`
  * `gemini` + `accurate` -> `gemini-2.5-pro`
  * `openai` + `fast` -> `gpt-4o-mini`
  * `openai` + `accurate` -> `gpt-4o`
* Khi `provider = "auto"`, hệ thống **bắt buộc gọi Gemini trước**; chỉ fallback sang OpenAI nếu Gemini phát sinh lỗi kết nối, HTTP `429`/`5xx`, timeout hoặc lỗi quota/model, và set `fallback_triggered = true`.

---

## 4. Danh sách REST Endpoints (`/api/v1`)

### 4.1. Health & AI Settings
| Method | Path | Mô tả |
| :--- | :--- | :--- |
| `GET` | `/health` | Trả `{ "status": "ok", "db": "ok", "version": "0.1.0", "ai": { "has_gemini_api_key": bool, "has_openai_api_key": bool } }` |
| `GET` | `/settings/ai` | Trả `{ "provider", "quality", "rounding_step", "concurrency", "gemini_model", "openai_model", "gemini_api_key_masked", "openai_api_key_masked" }` |
| `PUT` | `/settings/ai` | Body (`extra="forbid"`): `{ "provider"?, "quality"?, "rounding_step"?, "concurrency"?, "gemini_api_key"?, "openai_api_key"? }` — lưu mã hóa Fernet, trả public object giống `GET` |
| `POST` | `/settings/ai/test` | Gửi prompt ping kiểm tra kết nối `{ "provider": "gemini" \| "openai" \| "auto" }` |

### 4.2. LMS Connection, Sync & Offline Import
| Method | Path | Mô tả |
| :--- | :--- | :--- |
| `POST` | `/lms/connect` | Kết nối `lms.utb.edu.vn` bằng `rest_token`, `username/password` hoặc `MoodleSession` cookie |
| `GET` | `/lms/status` | Trạng thái kết nối (`rest_enabled`, `session_enabled`, `display_name`, `last_verified_at`) |
| `GET` | `/lms/courses` | Danh sách khóa học đã đồng bộ (param `?refresh=true` để kéo mới từ LMS) |
| `POST` | `/lms/courses/{course_id}/sync` | Đồng bộ danh sách SV + bài tập + bài nộp (`download_files: boolean`) |
| `POST` | `/lms/import-offline` | Import thư mục học phần offline (`.xlsx` participants + `.zip`/folder chứa `file` & `onlinetext`) |

### 4.3. Assignments & Rubrics
| Method | Path | Mô tả |
| :--- | :--- | :--- |
| `GET` | `/courses/{course_id}/assignments` | Danh sách bài tập của học phần kèm thống kê nộp/chấm/duyệt/sync |
| `POST` | `/courses/{course_id}/assignments` | Tạo bài tập mới trực tiếp lên LMS (qua `MoodleSessionClient`) & lưu DB |
| `POST` | `/assignments/{assignment_id}/clone` | Nhân bản bài tập sang danh sách `target_course_ids[]` trên LMS |
| `GET` | `/assignments/{assignment_id}/rubric` | Lấy rubric active (hoặc list phiên bản) |
| `PUT` | `/assignments/{assignment_id}/rubric` | Tạo/cập nhật rubric cho bài tập |
| `POST` | `/rubrics/generate-ai` | AI sinh bản nháp rubric JSON từ `{ title, description, max_grade, sample_answer, provider }` |

### 4.4. Submissions, AI Grading & Grade Sync
| Method | Path | Mô tả |
| :--- | :--- | :--- |
| `GET` | `/assignments/{assignment_id}/submissions` | Danh sách bài nộp kèm SV, files, `ai_grade_result` mới nhất, trạng thái duyệt |
| `GET` | `/submissions/{submission_id}/files/{file_id}` | Stream file gốc hoặc `?variant=preprocessed` (chỉ phục vụ trong thư mục cache hợp lệ) |
| `POST` | `/submissions/{submission_id}/grade-ai` | Chấm 1 bài nộp bằng AI (`{ rubric_id?, provider, quality, rounding_step? }`) |
| `POST` | `/assignments/{assignment_id}/grade-ai-batch` | Tạo job chấm hàng loạt (`submission_ids[]`, `only_ungraded`, `provider`, `quality`) -> trả `job_id` |
| `GET` | `/jobs/{job_id}` | Poll tiến độ batch job (`status`, `total`, `done`, `failed`, `errors[]`) |
| `PATCH` | `/grades/{result_id}` | Giảng viên chỉnh sửa điểm tiêu chí/tổng/nhận xét, đánh dấu `approve: true/false` |
| `POST` | `/assignments/{assignment_id}/push-grades` | Đẩy điểm đã `approved` lên Moodle (`{ dry_run: true/false, submission_ids?, method?: "auto"\|"rest_api"\|"web_session" }`) |
| `GET` | `/assignments/{assignment_id}/sync-logs` | Lịch sử đẩy điểm & lỗi đối soát |

### 4.5. Photo Essay & Mobile QR Upload
| Method | Path | Mô tả |
| :--- | :--- | :--- |
| `POST` | `/photo-batches` | Tạo batch bài tự luận ảnh mới (`{ course_id, assignment_id?, title }`) |
| `GET` | `/photo-batches` | Danh sách photo batches (lọc theo `?course_id=`) |
| `GET` | `/photo-batches/{batch_id}` | Chi tiết batch, danh sách ảnh, nhóm trang, kết quả khớp SV |
| `POST` | `/photo-batches/{batch_id}/upload` | Upload multipart nhiều ảnh/PDF scan từ máy tính |
| `POST` | `/photo-batches/{batch_id}/qr-session` | Tạo token QR LAN (trả `token`, `lan_url`, `expires_at`, ảnh QR base64 SVG/PNG) |
| `GET` | `/mobile/{token}/info` | Kiểm tra token hợp lệ, trả tên batch & số ảnh đã nhận (không lộ dữ liệu nhạy cảm) |
| `POST` | `/mobile/{token}/upload` | Upload ảnh trực tiếp từ camera điện thoại (multipart) |
| `POST` | `/photo-batches/{batch_id}/group` | Gom/sắp xếp `file_ids[]` vào cùng 1 bài thi (`submission_id`) |
| `POST` | `/photo-batches/{batch_id}/ocr-match` | Chạy AI OCR trang đầu (ưu tiên Gemini) để đọc MSSV/họ tên & tự khớp danh sách lớp |
| `PATCH` | `/photo-batches/{batch_id}/matches/{submission_id}` | Giảng viên xác nhận/sửa khớp sinh viên |
| `POST` | `/photo-batches/{batch_id}/grade-ai` | Chấm AI toàn bộ bài đã khớp sinh viên trong batch |

### 4.6. Export & Gradebook
| Method | Path | Mô tả |
| :--- | :--- | :--- |
| `GET` | `/courses/{course_id}/gradebook` | Ma trận điểm tổng hợp sinh viên × bài tập + điểm chuyên cần/TBĐQT |
| `GET` | `/courses/{course_id}/export-utb-excel` | Tải xuống `.xlsx` 3 sheet (`DTP`, `DD`, `All`), metadata author = `"Phan Trung Kiên"` |
