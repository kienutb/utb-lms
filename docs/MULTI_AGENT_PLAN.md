# Kế hoạch phối hợp Đa máy & Đa Agent (2 Máy · 2 Antigravity · 2 Codex)

> Phiên bản: `1.2` | Ngày cập nhật: `2026-12-24` | Repository: `https://github.com/kienutb/utb-lms.git`  
> Mô hình vận hành: **1 máy online 24/24 (`m1` — Backbone, Integrator & Failover)** + **1 máy thỉnh thoảng bật (`m2` — Burst Worker)**, mỗi máy chạy 1 Antigravity + 1 Codex (tối đa 4 agent song song). Khi `m2` tắt, `m1` tự động bật **M2-Offline Failover Mode** (§2.2).

---

## 1. Kiến trúc tổ chức 2 máy × 2 agent

```mermaid
flowchart TB
    GH["GitHub Origin: kienutb/utb-lms.git (main + feat/* PRs)"]

    subgraph M1["Máy 1 (Online 24/24 - Dữ liệu học phần gốc, key thật & Integrator)"]
        R1["Repo chính: d:/coding/utb-lms (branch: main, Merge/Test thật)"]
        AG1["Worktree: d:/coding/utb-lms-ag1 (ag-m1: Frontend Shell & Integrator)"]
        CX1["Worktree: d:/coding/utb-lms-codex1 (codex-m1: Backend Core & LMS)"]
    end

    subgraph M2["Máy 2 (Thỉnh thoảng bật - Burst Worker, CHỈ mock data)"]
        R2["Repo chính: D:/coding/utb-lms (branch: main)"]
        AG2["Worktree: D:/coding/utb-lms-ag2 (ag-m2: Grading/Photo/Mobile UI)"]
        CX2["Worktree: D:/coding/utb-lms-codex2 (codex-m2: AI/Media/Export Backend)"]
    end

    AG1 -->|"PR: feat/ag1/tXX-..."| GH
    CX1 -->|"PR: feat/codex1/tXX-..."| GH
    AG2 -->|"PR: feat/ag2/tXX-..."| GH
    CX2 -->|"PR: feat/codex2/tXX-..."| GH
    GH -->|"Merge Wave & Rebase"| R1
    GH -->|"git fetch & rebase"| R2
```

### Quy tắc vàng: 1 Agent = 1 Git Worktree riêng
**TUYỆT ĐỐI KHÔNG** mở cả Antigravity và Codex cùng trỏ vào một thư mục làm việc trên cùng một máy. Dùng `git worktree` để:
* Mỗi agent có nhánh riêng, working directory riêng, `git index` riêng.
* Không bao giờ xảy ra lỗi agent này đổi branch làm hỏng build/code của agent kia.
* Dùng chung object store `.git` nên tạo/fetch nhánh rất nhanh.

---

## 2. Phân vai 4 Agent (Lane Ownership)

| Agent ID | Máy | Công cụ | Branch prefix | Vai trò chuyên trách | Phạm vi file chính |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`codex-m1`** | Máy 1 | OpenAI Codex | `feat/codex1/` | **Backend Core & LMS Integration** | `backend/app/main.py`, `models.py`, `services/moodle_*`, `course_sync.py`, `grade_sync.py`, `routers/lms.py`, `routers/assignments.py`, `routers/rubrics.py`, `routers/sync.py` |
| **`codex-m2`** | Máy 2 | OpenAI Codex | `feat/codex2/` | **Backend AI, Media & Export** | `backend/app/services/ai_*`, `file_preprocessor.py`, `offline_importer.py`, `photo_batch.py`, `job_manager.py`, `excel_exporter.py`, `routers/grading.py`, `routers/photo_essays.py`, `routers/export.py`, `scripts/`, `README.md` |
| **`ag-m1`** | Máy 1 | Antigravity | `feat/ag1/` | **Frontend Shell, LMS UI & Integrator** | `frontend/src/api/`, `types/`, `App.tsx`, `Settings`, `Dashboard`, `Courses`, `Assignments`, `Gradebook`, **duyệt & merge PR**, cập nhật `docs/CODEX_TASKS.md` sau mỗi wave |
| **`ag-m2`** | Máy 2 | Antigravity | `feat/ag2/` | **Frontend Grading, Photo Essay & Mobile QR** | `frontend/src/pages/GradingWorkbenchPage.tsx`, `PhotoEssaysPage.tsx`, `MobileUploadPage.tsx`, `components/SubmissionViewer.tsx`, `AICriteriaPanel.tsx`, `QrUploadModal.tsx`, `StudentMatchTable.tsx`, `backend/app/routers/mobile_upload.py` |

> **Phân tách dữ liệu & bảo mật giữa 2 máy:**
> * **Máy 1 (`m1`, Online 24/24)** là máy **DUY NHẤT** chứa thư mục dữ liệu thật (`NLHDH-2252/`, `Vixuly-252/`, `XLTHS-2522/`, `*.zip`, `*.xlsx`, `moodle_grader.py`), `.env` thật (Gemini/OpenAI key) và cookie/token `lms.utb.edu.vn`.
> * **Máy 2 (`m2`, Thỉnh thoảng bật)** chỉ clone từ GitHub, **KHÔNG copy dữ liệu sinh viên thật**, chỉ dùng mock data giả lập (`2023a0001`, `"Nguyễn Văn A"`) để code và chạy test.

### 2.1. Chế độ vận hành bất đối xứng (1 máy 24/24 + 1 máy thỉnh thoảng bật)

| Quy tắc | Máy 1 (`m1` — Online 24/24) | Máy 2 (`m2` — Thỉnh thoảng bật) |
| :--- | :--- | :--- |
| **Vai trò tiến độ** | Giữ **đường găng (critical path)** và merge PR liên tục; **không bao giờ chờ `m2`** để đóng Wave. | **Tăng tốc theo đợt (burst worker)**: ưu tiên nhận các task độc lập/nhánh lá (`T19`, `T03`, `T10`, `T17`, `T14`, `T15`, `T13`, `T20`). |
| **Khi `m2` tắt máy** | `ag-m1` & `codex-m1` vẫn tự lấy tiếp mọi task đã đủ `Depends On` chưa có nhánh claim. | **Trước khi tắt máy**, bắt buộc: (1) đẩy commit WIP & mở Draft PR nếu làm dở, hoặc (2) xóa nhánh claim nếu hủy task (`git push origin --delete feat/<agent>/tXX-...`). |
| **Khi `m2` bật lại** | — | Chạy `git fetch origin; git ls-remote --heads origin` trước tiên để đồng bộ `origin/main` và chỉ nhận task còn trống (không dựa vào trí nhớ phiên trước). |
| **Nhả khóa claim quá hạn (Stale Claim)** | Nếu nhánh claim của `m2` **không có commit mới quá 24 giờ** (hoặc người dùng xác nhận `m2` đang nghỉ), `ag-m1` được phép thu hồi và giao lại cho `m1` làm tiếp (checkout từ nhánh WIP nếu có code dở). | Tránh giữ khóa các task chặn đường găng (`T01`, `T02`, `T04`, `T06`, `T08`, `T16`). |
| **Giữ PR gọn nhẹ** | Review & merge ngay khi PR từ `m2` pass CI/verification, không gom chờ cuối tuần. | Ưu tiên chia commit nhỏ, hoàn thành trọn 1 task `TXX` trong 1 phiên bật máy. |

### 2.2. Chế độ Failover trên Máy 1 khi Máy 2 tắt (`M2-Offline Failover Mode`)

Khi Máy 2 tắt (hoặc đang ngoại tuyến không phản hồi), **Máy 1 (`ag-m1` + `codex-m1`) tự động đảm nhận cả nhiệm vụ code lẫn kiểm tra chéo của Máy 2** ngay trên 2 worktree hiện có — **không tạo thêm worktree phụ** để tránh chồng chéo thư mục và lock:

* **Kế thừa lane tự động:**
  * **`codex-m1`** (`d:\coding\utb-lms-codex1`, branch `feat/codex1/tXX-<slug>`) kế thừa thêm lane **`codex-m2`**: **`T03`**, **`T11`**, **`T12`**, **`T17`**, **`T20`** (bên cạnh lane gốc `T06`, `T08`, `T16`).
  * **`ag-m1`** (`d:\coding\utb-lms-ag1`, branch `feat/ag1/tXX-<slug>`) kế thừa thêm lane **`ag-m2`**: **`T10`**, **`T14`**, **`T15`**, **`T13`** (bên cạnh lane gốc `T09`, `T18`, Integrator).
* **Kiểm tra chéo khác họ model ngay trên Máy 1 (thay cho `ag-m2` / `codex-m2`):**
  * **`ag-m1`** thay `ag-m2` review **read-only** toàn bộ nhánh/PR của `codex-m1` (`feat/codex1/*`, `fix/codex1/*`).
  * **`codex-m1`** thay `codex-m2` review **read-only** toàn bộ nhánh/PR của `ag-m1` (`feat/ag1/*`, `fix/ag1/*`).
  * **Quy tắc cách ly khi review:** chỉ đọc qua `git diff origin/main...origin/<branch>`, `git show <ref>:<path>` hoặc chạy test/build trong **chính worktree của mình** — **tuyệt đối không sửa trực tiếp file trong worktree của agent kia**.
* **Chống xung đột khi Máy 2 bật lại:**
  * Trước khi nhận bất kỳ task nào vốn thuộc `m2`, luôn chạy `git fetch origin --prune; git ls-remote --heads origin "*tXX*"`.
  * Nếu `m2` **chưa claim** → đẩy ngay empty claim commit trên `feat/codex1/tXX-<slug>` hoặc `feat/ag1/tXX-<slug>` để khóa task trên GitHub.
  * Nếu `m2` **đã có nhánh WIP** và quá **24 giờ** không có commit mới (hoặc người dùng xác nhận `m2` đang tắt) → tách nhánh mới trên `m1` từ **tip nhánh WIP đó** để kế thừa toàn bộ công sức của `m2`; sau khi merge `main`, xóa nhánh WIP cũ của `m2` trên `origin`.
* **Bảo vệ PII trên Máy 1:** Kể cả khi `m1` chạy các task vốn của `m2` (`T03`, `T10`, `T11`, `T12`, `T13`, `T17`, `T20`), mọi unit/integration test tự động vẫn **CHỈ dùng mock data giả lập** (`2023a0001`, `"Nguyễn Văn A"`).
* **Công cụ kiểm tra trạng thái Failover (read-only):** Chạy từ `d:\coding\utb-lms`:
  ```powershell
  .\scripts\m1-failover-status.ps1
  # Tuỳ chỉnh ngưỡng stale (mặc định 24 giờ):
  .\scripts\m1-failover-status.ps1 -StaleHours 12
  ```
  Script liệt kê nhánh chưa merge chờ review chéo (`ag-m1` ↔ `codex-m1`), nhánh `m2` quá hạn `[STALE]`, và các task `TODO` đủ `Depends On` được xếp sẵn vào 2 lane kế thừa `codex-m1` / `ag-m1`.

#### Prompt mẫu khi Máy 2 tắt

* **Cho `codex-m1` (`d:\coding\utb-lms-codex1`) — Review chéo `ag-m1` hoặc kế thừa task `codex-m2`:**
  ```text
  Chế độ M2-Offline Failover trên Máy 1 (đọc docs/MULTI_AGENT_PLAN.md §2.2 và chạy .\scripts\m1-failover-status.ps1).
  1) Kiểm tra nhánh chưa merge của ag-m1 (feat/ag1/* hoặc fix/ag1/*): review READ-ONLY qua git diff origin/main...origin/<branch> và báo cáo BLOCKER/HIGH/MEDIUM/LOW (không chạm worktree d:\coding\utb-lms-ag1).
  2) Nếu được giao kế thừa task của codex-m2 (T03, T11, T12, T17, T20): kiểm tra `git ls-remote --heads origin "*tXX*"`, claim trên feat/codex1/tXX-<slug> (hoặc tách từ nhánh WIP quá 24h), dùng venv D:\.venvs\utb-lms, test hoàn toàn bằng mock data (2023a0001, "Nguyễn Văn A").
  ```
* **Cho `ag-m1` (`d:\coding\utb-lms-ag1` hoặc repo chính `d:\coding\utb-lms`) — Review chéo `codex-m1` hoặc kế thừa task `ag-m2`:**
  ```text
  Chế độ M2-Offline Failover trên Máy 1 (đọc docs/MULTI_AGENT_PLAN.md §2.2 và chạy .\scripts\m1-failover-status.ps1).
  1) Kiểm tra nhánh chưa merge của codex-m1 (feat/codex1/* hoặc fix/codex1/*): review READ-ONLY qua git diff origin/main...origin/<branch> (không chạm worktree d:\coding\utb-lms-codex1).
  2) Nếu kế thừa task của ag-m2 (T10, T14, T15, T13): kiểm tra `git ls-remote --heads origin "*tXX*"`, claim trên feat/ag1/tXX-<slug> (hoặc tách từ nhánh WIP quá 24h), dùng venv D:\.venvs\utb-lms (backend) / npm.cmd (frontend), chỉ dùng mock data.
  ```

---

## 3. Thiết lập 4 điểm chống xung đột (Zero-Conflict Architecture)

Khi 4 agent cùng chạy song song, nếu không tách 4 file nóng (hotspot) này thì gần như chắc chắn sẽ xung đột merge:

| File nóng thường bị conflict | Giải pháp bắt buộc ngay từ Wave 0 |
| :--- | :--- |
| **`backend/app/main.py`** | Trong `T01`, cài đặt **auto-discovery router loader** (dùng `pkgutil.iter_modules` quét `backend/app/routers/*.py` có export `router: APIRouter`). Các task `T06`, `T08`, `T11`, `T12`, `T13`, `T16`, `T17` chỉ cần tạo file router mới — **không ai cần sửa `main.py`**. |
| **`frontend/src/App.tsx`** | Trong `T02`, khai báo sẵn **lazy route stubs** cho toàn bộ 9 màn hình (`DashboardPage`, `SettingsPage`, `CoursesPage`, `CourseDetailPage`, `AssignmentsPage`, `GradingWorkbenchPage`, `PhotoEssaysPage`, `MobileUploadPage`, `GradebookPage`). Các task UI sau chỉ ghi đè đúng file page/component mình sở hữu — **không sửa `App.tsx`**. |
| **`pyproject.toml` / `package.json` & lockfile** | Trong `T01` và `T02`, khai báo sẵn **toàn bộ dependency dự kiến** (`google-genai`, `openai`, `pillow`, `pymupdf`, `python-docx`, `openpyxl`, `qrcode`, `cryptography`, `respx`, `httpx`, `beautifulsoup4`; Frontend: `@tanstack/react-query`, `react-router-dom`, `lucide-react`, `zod`). Các agent song song không tự ý thêm/đổi phiên bản thư viện nếu chưa báo `ag-m1`. |
| **`docs/CODEX_TASKS.md`** | **KHÔNG sửa `docs/CODEX_TASKS.md` trong PR code song song.** Nhận việc bằng **nhánh claim trên GitHub** (`feat/<agent_id>/tXX-<slug>`). Chỉ **Integrator (`ag-m1`)** cập nhật trạng thái trong `docs/CODEX_TASKS.md` 1 lần khi đóng mỗi Wave. |

### Phân bổ cổng chạy local (tránh đụng port trên cùng 1 máy)
* `ag-m1` (hoặc repo chính Máy 1): Backend `:8000`, Frontend `:5173`
* `codex-m1`: ưu tiên chỉ chạy `uv run pytest` (nếu cần server thử: Backend `:8001`)
* `ag-m2` (Máy 2): Backend `:8000`, Frontend `:5173`
* `codex-m2`: ưu tiên chỉ chạy `uv run pytest` (nếu cần server thử: Backend `:8001`)
* Mỗi worktree có `backend/data/utb_lms.db` riêng nên chạy `pytest` đồng thời không khóa SQLite của nhau.

---

## 4. Lịch chạy theo Wave (Giữ cả 4 agent luôn chạy song song)

Mọi task `T01`–`T20` trong [CODEX_TASKS.md](./CODEX_TASKS.md) được xếp thành **6 Wave** không trùng `Owned Paths`. Frontend các Wave 2–4 code **contract-first** bám sát [API_CONTRACT.md](./API_CONTRACT.md) để không phải chờ Backend hoàn thành mới viết UI.

| Wave | `codex-m1` (Máy 1) | `codex-m2` (Máy 2) | `ag-m1` (Máy 1 - Integrator) | `ag-m2` (Máy 2) | Điều kiện đóng Wave |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Wave 0** *(Nền móng)* | **`T01`** Backend scaffold + router auto-discovery + deps | **`T19`** `.env.example`, `scripts/setup.ps1`, `scripts/dev.ps1`, `README.md` | **`T02`** Frontend scaffold + route stubs + deps | Kiểm tra `API_CONTRACT.md`, tạo bộ mock fixtures giả lập (`frontend/src/mocks/` hoặc test spec) nếu cần — hoặc chuẩn bị `T10` ngay sau `T01` | Merge `T01`, `T02`, `T19` vào `main`; cả 4 worktree `rebase origin/main` |
| **Wave 1** *(Core Engines)* | **`T04`** Hybrid Moodle Connector (`moodle_rest` + `moodle_session`) | **`T03`** Dual AI Engine (`Gemini` primary → `OpenAI` fallback) | **`T05`** Offline Importer (nâng cấp `moodle_grader.py`: `file` + `onlinetext`) | **`T10`** File & Image Preprocessor (`Pillow`, `PyMuPDF`, `docx`, `.html`, `.asm`) | 4 PR Backend Core pass `pytest`, merge vào `main` |
| **Wave 2** *(Sync, Export & Core UI)* | **`T06`** LMS Auth/Course/Sync API (`routers/lms.py`) | **`T17`** UTB 3-Sheet Excel Exporter (`DTP`/`DD`/`All`, Author: `Phan Trung Kiên`) | **`T07`** UI Settings, Dashboard, Courses, Offline Import Modal | **`T14`** UI Split-View Grading Workbench (`SubmissionViewer`, `AICriteriaPanel`) | Merge Backend (`T06`, `T17`) trước, sau đó Frontend (`T07`, `T14`) & test API thật |
| **Wave 3** *(Assignments, AI Jobs & Photo UI)* | **`T08`** Assignment Creator, Clone & Rubric API | **`T11`** LMS Submission AI Grading API & Batch Jobs | **`T09`** UI Assignment Creator, Clone Modal & Rubric Editor | **`T15`** UI Photo Essay Manager, Student Match Table & QR Modal | Merge Backend (`T08`, `T11`) trước, sau đó Frontend (`T09`, `T15`) |
| **Wave 4** *(Photo API, Mobile QR & LMS Sync)* | **`T16`** Safe Batch Grade Push & Audit Log (`routers/sync.py`) | **`T12`** Photo Essay Batch API & OCR Student Auto-Matcher | **`T18`** UI Gradebook, Sync Preview Modal & Excel Export | **`T13`** Mobile LAN QR Upload API (`routers/mobile_upload.py`) & `MobileUploadPage.tsx` | Merge cả 4 PR, đóng toàn bộ feature `T01`–`T19` |
| **Wave 5** *(Tích hợp & Kiểm thử thật)* | Smoke test kết nối thật `lms.utb.edu.vn` + đẩy thử `dry_run` trên Máy 1 | **`T20`** End-to-End Integration Tests (`test_e2e_flow.py` — mock LMS/AI) | Review tổng, merge `T20`, test QR điện thoại Wi-Fi & Excel UTB, cập nhật `CODEX_TASKS.md`, tag `v0.1.0` | Hỗ trợ fix bug UI phát sinh từ smoke test / kiểm tra responsive mobile | Toàn bộ `pytest` + `npm.cmd run build` xanh, tag `v0.1.0` |

> **Lưu ý khi Máy 2 (`m2`) không online:** Bảng Wave trên là **phân công tối đa** khi cả 2 máy cùng bật. Nếu `m2` tắt, `m1` (`codex-m1` và `ag-m1`) **không cần chờ** — cứ đóng Wave theo các PR đã xong trên `m1`, rồi nhận dần các task còn lại (`T03`, `T10`, `T17`, `T19`...) hoặc để dành lại cho lần `m2` bật máy kế tiếp.
>
> **Lưu ý về thứ tự phụ thuộc:** Không agent nào tự nhảy sang task chưa đủ `Depends On` (trừ UI Frontend làm contract-first theo `API_CONTRACT.md`).

---

## 5. Quy trình Git Claim · PR · Merge · Rebase (Windows PowerShell 5.1)

### Bước A — Thiết lập lần đầu trên Máy 1 (`m1`)
Chạy tại PowerShell (mở trong `d:\coding\utb-lms`):
```powershell
git fetch origin
git checkout main
git pull --ff-only origin main
git worktree add d:\coding\utb-lms-ag1 -b feat/ag1/workspace main
git worktree add d:\coding\utb-lms-codex1 -b feat/codex1/workspace main
git worktree list
```

### Bước B — Thiết lập lần đầu trên Máy 2 (`m2`)
> Nhắc lại: **KHÔNG** copy thư mục dữ liệu học phần hay file `.env` thật sang Máy 2.
```powershell
New-Item -ItemType Directory -Force -Path D:\coding | Out-Null
Set-Location D:\coding
git clone https://github.com/kienutb/utb-lms.git utb-lms
Set-Location D:\coding\utb-lms
git worktree add D:\coding\utb-lms-ag2 -b feat/ag2/workspace main
git worktree add D:\coding\utb-lms-codex2 -b feat/codex2/workspace main
git worktree list
```

### Bước C — Nhận việc (Claim) trước khi sửa bất kỳ file nào
Ví dụ `codex-m1` nhận task `T04`:
```powershell
git fetch origin
# Kiểm tra xem có ai đã claim T04 trên GitHub chưa:
git ls-remote --heads origin "*t04*"
# Nếu trống, tách nhánh từ origin/main mới nhất:
git checkout -B feat/codex1/t04-moodle-connector origin/main
# Đẩy claim commit rỗng ngay để khóa task trên toàn team:
git commit --allow-empty -m "claim(T04): codex-m1 start"
git push -u origin feat/codex1/t04-moodle-connector
```

### Bước D — Hoàn thành, kiểm thử và tạo PR
1. Chỉ sửa các file nằm trong `Owned Paths` của task.
2. Chạy đầy đủ `Verification Command` (dùng `uv run pytest` cho backend, `npm.cmd run build` cho frontend).
3. Kiểm tra `git status --short` đảm bảo **không dính** `.env`, `*.sqlite`, `*.zip`, `*.xlsx`, dữ liệu sinh viên.
4. Stage tường minh file mình sửa, commit theo convention `feat(TXX): ...` (hoặc `fix(TXX): ...`), push lên branch cá nhân.
5. Tạo Pull Request vào `main` với tiêu đề `[TXX] <Tên ngắn>` và ghi rõ kết quả test trong mô tả PR.

### Bước E — Đóng Wave & đồng bộ (Integrator `ag-m1`)
1. Review từng PR trong Wave theo thứ tự: **Backend Core → Backend API → Frontend UI**.
2. Đảm bảo mỗi PR chỉ chạm `Owned Paths` và không chạm `main.py` / `App.tsx` / `docs/CODEX_TASKS.md` trái quy ước.
3. Sau khi merge xong cả Wave, `ag-m1` tạo 1 commit ngắn cập nhật trạng thái các task trong `docs/CODEX_TASKS.md` trên `main`.
4. Tất cả 4 worktree chạy:
   ```powershell
   git fetch origin
   git checkout main  # (trên repo chính)
   git pull --ff-only origin main
   ```
   rồi tạo nhánh claim cho Wave kế tiếp từ `origin/main`!

### Quy tắc thay đổi hợp đồng (`docs/API_CONTRACT.md`)
* Không agent nào tự ý đổi tên trường JSON/endpoint trong lúc code song song.
* Nếu phát hiện thiếu trường trong `docs/API_CONTRACT.md`: dừng phần phụ thuộc, mở **PR riêng `[CONTRACT] ...`** → `ag-m1` duyệt & merge vào `main` → thông báo cả 4 agent `git fetch origin` + `git rebase origin/main` rồi mới tiếp tục.

---

## 6. Bộ 4 Prompt Khởi động **Wave 0** (Copy-paste chạy song song ngay)

### 1. Dán cho **`codex-m1`** (thư mục `d:\coding\utb-lms-codex1`)
```text
Bạn là agent codex-m1 (Máy 1 - Backend Core & LMS).
Đọc AGENTS.md, docs/MULTI_AGENT_PLAN.md, docs/API_CONTRACT.md và task T01 trong docs/CODEX_TASKS.md.
Chạy claim protocol trên branch feat/codex1/t01-backend-scaffold từ origin/main (push claim commit rỗng trước khi code).
Thực hiện T01: tạo backend FastAPI + SQLite + uv (nhắm Python >=3.12,<3.14), 11 bảng models, Pydantic schemas, Fernet security, endpoints health + settings/ai.
YÊU CẦU CHỐNG CONFLICT ĐA AGENT:
1) Trong backend/app/main.py, viết auto-discovery router loader (quét backend/app/routers/*.py export `router`) để các task sau không phải sửa main.py.
2) Khai báo sẵn toàn bộ dependencies dự kiến trong backend/pyproject.toml (google-genai, openai, pillow, pymupdf, python-docx, openpyxl, qrcode, cryptography, beautifulsoup4, httpx, python-multipart, pytest, respx, ruff).
KHÔNG sửa docs/CODEX_TASKS.md hay bất kỳ file nào ngoài Owned Paths của T01.
Chạy verification command (uv sync; uv run pytest tests/test_health.py), commit và push branch.
```

### 2. Dán cho **`ag-m1`** (thư mục `d:\coding\utb-lms-ag1`)
```text
Bạn là agent ag-m1 (Máy 1 - Frontend Shell & Integrator).
Đọc AGENTS.md, docs/MULTI_AGENT_PLAN.md, docs/API_CONTRACT.md và task T02 trong docs/CODEX_TASKS.md.
Chạy claim protocol trên branch feat/ag1/t02-frontend-scaffold từ origin/main (push claim commit rỗng trước khi code).
Thực hiện T02: khởi tạo React + Vite + TypeScript + Tailwind + TanStack Query + react-router-dom + lucide-react + zod (dùng npm.cmd).
YÊU CẦU CHỐNG CONFLICT ĐA AGENT:
1) Khai báo sẵn toàn bộ route lazy stubs trong frontend/src/App.tsx cho cả 9 trang: DashboardPage, SettingsPage, CoursesPage, CourseDetailPage, AssignmentsPage, GradingWorkbenchPage, PhotoEssaysPage, MobileUploadPage, GradebookPage.
2) src/types/api.ts và src/api/client.ts bám sát docs/API_CONTRACT.md (unwrap { ok, data, error }).
KHÔNG sửa docs/CODEX_TASKS.md hay bất kỳ file nào ngoài frontend/.
Chạy verification command (npm.cmd install; npm.cmd run build), commit và push branch.
```

### 3. Dán cho **`codex-m2`** (thư mục `D:\coding\utb-lms-codex2`)
```text
Bạn là agent codex-m2 (Máy 2 - Backend AI/Media/Export). Máy này KHÔNG có dữ liệu sinh viên thật; tuyệt đối chỉ dùng mock data giả lập.
Đọc AGENTS.md, docs/MULTI_AGENT_PLAN.md, docs/API_CONTRACT.md và task T19 trong docs/CODEX_TASKS.md.
Chạy claim protocol trên branch feat/codex2/t19-scripts-readme từ origin/main (push claim commit rỗng trước khi code).
Thực hiện T19: tạo .env.example, scripts/setup.ps1, scripts/dev.ps1 (PowerShell 5.1, dùng uv và npm.cmd, không dùng &&), và README.md hướng dẫn chạy đơn máy + đa máy.
KHÔNG sửa docs/CODEX_TASKS.md hay bất kỳ file nào ngoài Owned Paths của T19.
Kiểm tra cú pháp PowerShell bằng [System.Management.Automation.Language.Parser]::ParseFile(...), commit và push branch.
```

### 4. Dán cho **`ag-m2`** (thư mục `D:\coding\utb-lms-ag2`)
```text
Bạn là agent ag-m2 (Máy 2 - Frontend Grading/Photo/Mobile QR). Máy này KHÔNG có dữ liệu sinh viên thật; tuyệt đối chỉ dùng mock data giả lập (2023a0001, "Nguyễn Văn A").
Đọc AGENTS.md, docs/MULTI_AGENT_PLAN.md, docs/API_CONTRACT.md và các task T10, T13, T14, T15 trong docs/CODEX_TASKS.md.
Trong khi chờ T01/T02 merge (Wave 0), hãy rà soát tính đầy đủ của docs/API_CONTRACT.md cho các luồng: Grading Workbench, Photo Essay OCR match, Mobile QR Upload và File Preprocessor. Báo cáo nếu thiếu trường/endpoint (đề xuất [CONTRACT] PR, KHÔNG tự sửa code ngoài phạm vi).
Sau khi Wave 0 merge xong, nhận ngay T10 trên branch feat/ag2/t10-file-preprocessor từ origin/main.
```

---

## 7. Checklist an toàn trước mỗi PR merge

- [ ] Chỉ chứa các file trong `Owned Paths` của đúng task `TXX`.
- [ ] Không sửa `docs/CODEX_TASKS.md` (trừ commit đóng Wave của `ag-m1`).
- [ ] Không sửa `moodle_grader.py`, không chứa `.env`, API key, token LMS, cookie `MoodleSession`, `*.sqlite`, `*.zip`, `*.xlsx` dữ liệu thật.
- [ ] Tests dùng dữ liệu giả lập (`2023a0001`, `"Nguyễn Văn A"`).
- [ ] Các file xuất `.xlsx`/`.docx`/`.pdf` (nếu có) đặt metadata tác giả `creator` = `lastModifiedBy` = `"Phan Trung Kiên"`.
- [ ] Pass `uv run pytest` (backend) hoặc `npm.cmd run build` (frontend).
