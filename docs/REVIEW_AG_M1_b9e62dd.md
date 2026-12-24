# Phiếu bàn giao sửa lỗi cho ag-m1

**Người rà soát** codex-m2 · **Mốc đối chiếu** `b9e62dd` · **Phạm vi** T05, T02, T07, T19

**Đề nghị tạm dừng nhập bài thật và mở dịch vụ cho LAN đến khi xử lý xong P0.** Hai lỗi có thể gán bài sai sinh viên hoặc làm mất nội dung file trong cache. Cấu hình dev còn mở cả API giảng viên trên các giao diện mạng.

Giữ nguyên mã phát hiện của lần kiểm tra chéo ag-m1 để đối chiếu khi mở PR. Tổng cộng 23 mục gồm 2 BLOCKER, 6 HIGH, 11 MEDIUM và 4 LOW. Mức độ mô tả tác động. P0–P2 là thứ tự xử lý đề xuất. Số dòng tính theo commit trên.

## P0 — Bảo toàn bài nộp và giới hạn quyền truy cập

Các dòng T05 dưới đây thuộc `backend/app/services/offline_importer.py`. Bổ sung test vào `backend/tests/test_offline_importer.py` với dữ liệu giả.

| ID | Vị trí | Tình huống cần kiểm tra | Tiêu chí đóng |
|---|---|---|---|
| B01 · BLOCKER | T05 dòng 181–214 | Hai MSSV 2023a0001 và 2023a0002 cùng tên Nguyễn Văn A. Tra cứu hiện trả người đầu tiên với độ tin cậy cao. | Lưu mọi ứng viên. Nếu chỉ có tên trùng, cảnh báo và chờ xác nhận. Đảo thứ tự Excel vẫn không tự gán. |
| B02 · BLOCKER | T05 dòng 86–90, 313–324, 596–612 | Cùng bài có a/report.pdf và b/report.pdf khác nội dung. Cả hai bị rút thành report.pdf. | Dùng đường dẫn cache riêng theo nội dung hoặc định danh. Giữ tên gốc. Kiểm tra SHA256 từng file trên đĩa khớp DB trước và sau khi nhập lại, kể cả tên chỉ khác hoa thường. |
| H01 · HIGH | T05 dòng 541–615 | Nhập bài mixed đã approved, sau đó thay file và bỏ HTML. Bản hiện hành có thể giữ điểm và nội dung cũ. | Đầu vào không đổi giữ kết quả duyệt. Khi nội dung đổi, loại dữ liệu cũ khỏi bản hiện hành, giữ lịch sử và yêu cầu duyệt lại. Không tự đẩy điểm. |
| H02 · HIGH | T05 dòng 238–259, 313–321, 586–589 | Thư mục nguồn hoặc thư mục cache có junction trỏ ra ngoài vùng cho phép. | Kiểm tra đường dẫn thực so với root tin cậy trước khi đọc và ghi. Test bằng hai thư mục giả, xác nhận không đọc hoặc ghi ngoài root. |
| H03 · HIGH | T05 dòng 399–425 | Hai thư mục khác học kỳ có cùng shortname. Fallback có thể đổi local_dir của lớp cũ. | Không tự hợp nhất khi thiếu căn cứ. Nhập lớp thứ hai không thay đổi lớp thứ nhất. Nhập lại cùng nguồn vẫn dùng đúng lớp. |
| H06 · HIGH | scripts/dev.ps1:94–99,108–119 và frontend/vite.config.ts:13–21 | Uvicorn và Vite cùng mở LAN. Proxy chuyển toàn bộ /api, gồm cả PUT cấu hình AI. | Mặc định chỉ nghe loopback. Khi bật QR, chỉ cho phép luồng mobile có token hợp lệ. Kiểm tra cả cổng backend và proxy từ thiết bị thử nghiệm, bảo đảm API giảng viên không truy cập được qua LAN. |

## P1 — Sửa trước khi nghiệm thu tích hợp

Đường dẫn frontend rút gọn từ `frontend/src/`, trừ khi ghi rõ. Tách PR theo phạm vi sở hữu. Phối hợp với T06 nếu cần thay đổi hợp đồng API.

| ID | Vị trí | Tình huống cần kiểm tra | Tiêu chí đóng |
|---|---|---|---|
| H04 · HIGH | pages/SettingsPage.tsx:169–180,313–329 | Nhập cookie và mật khẩu ở Hybrid, chuyển sang REST Token rồi gửi. Trường ẩn vẫn có thể đi theo request. | Chỉ gửi trường được phép theo chế độ. Xóa bí mật không còn dùng. Kiểm tra request giả khi chuyển theo cả hai chiều. |
| H05 · HIGH | frontend/package.json:18 | npm audit báo [GHSA-mrhx-c7xc-m3w5](https://github.com/advisories/GHSA-mrhx-c7xc-m3w5). Chưa thấy src import Zod. | Gỡ nếu không dùng hoặc nâng bản đã vá tương thích. Rà lại lockfile, chạy audit và build. Không tự động ép nâng major. |
| M01 · MEDIUM | T05 dòng 264–301,586 | Đọc trọn member ZIP vào RAM, chưa giới hạn dung lượng. | Giới hạn số entry, dung lượng mỗi file và tổng byte thực đọc. Test vượt ngưỡng nhỏ bằng fixture giả. |
| M02 · MEDIUM | T05 dòng 86–90,313–321 | Tên thiết bị Windows, tên dài hoặc ký tự bị thay thế có thể gây lỗi hoặc trùng tên. | Dùng tên cache nội bộ an toàn. Test CON.txt, AUX.pdf, tên dài, dấu chấm cuối và hai tên chuẩn hóa giống nhau. |
| M03 · MEDIUM | T05 dòng 345–354,519–620 | ZIP mở được nhưng member sau lỗi CRC hoặc được mã hóa. File trước có thể đã ghi vào cache. | Báo lỗi rõ, rollback DB và dọn file tạm của lần nhập lỗi. Bản nhập tốt trước đó vẫn đọc được và đúng hash. |
| M04 · MEDIUM | pages/DashboardPage.tsx:31–36,87–124 | Dashboard thiếu tổng bài chờ chấm và đã duyệt theo T07. | Có hai chỉ số với định nghĩa thống nhất cùng backend. Phân biệt đang tải, lỗi và giá trị 0. |
| M05 · MEDIUM | pages/CourseDetailPage.tsx:44–57,130,212–246 | Chi tiết lớp có số lượng nhưng chưa có danh sách sinh viên theo MSSV. | Thống nhất nguồn dữ liệu với T06. Hiển thị đúng MSSV và họ tên, có trạng thái tải, lỗi và lớp trống. |
| M06 · MEDIUM | types/api.ts:80–90, components/Layout.tsx:41, pages/SettingsPage.tsx:225–235 | Contract mục 4.2 chưa cam kết connected. Response chỉ có rest_enabled hoặc session_enabled bật có thể vẫn báo mất kết nối. | Chốt schema với T06 hoặc suy ra trạng thái từ hai cờ. Kiểm tra REST, session, hybrid, mất kết nối và lỗi API. |
| M07 · MEDIUM | frontend/package.json:9, frontend/tsconfig.json:2–6 | tsc --noEmit --listFilesOnly cho 0 file vì config gốc chỉ chứa references. | Chạy kiểm tra theo project references hoặc từng config app và node. Chứng minh lỗi kiểu trong project con làm typecheck thất bại. |
| M08 · MEDIUM | pages/SettingsPage.tsx:79–84,99–106,186–194,437,628 | Khi GET cấu hình AI chậm hoặc lỗi, nút lưu vẫn có thể gửi các giá trị mặc định. | Khóa lưu đến khi tải thành công hoặc chỉ gửi trường người dùng sửa. Test GET chậm, lỗi và thử lại. |
| M09 · MEDIUM | scripts/setup.ps1:17–29,53 và scripts/dev.ps1:18–28,94 | Thiếu thư mục venv ngoài repo có thể tạo .venv nội bộ. SeparateWindows ghi đè lựa chọn môi trường. | Hai chế độ dùng cùng venv ngoài repo đã kiểm tra đúng dự án. Tuân thủ cache và hardlink theo AGENTS.md, không sửa biến toàn cục. Thiếu đường dẫn hợp lệ thì báo rõ trước khi chạy uv. |
| M10 · MEDIUM | scripts/dev.ps1:108–145 | finally chỉ dừng PID cha của uv và npm.cmd. Chưa xác nhận worker reload và Node thoát theo. | Quản lý cây tiến trình do script tạo. Sau Ctrl+C ở chế độ chung, kiểm tra cả hai port đã nhả, không còn worker và không dừng tiến trình ngoài dự án. |
| M11 · MEDIUM | scripts/dev.ps1:39–40,109 và frontend/vite.config.ts:18 | Chọn BackendPort 8001 nhưng proxy vẫn tới 8000. | Truyền port thực cho Vite. Kiểm tra /api/v1/health qua proxy với port mặc định, .env và tham số dòng lệnh. |

## P2 — Hoàn thiện kiểm thử và tài liệu

| ID | Vị trí | Tiêu chí đóng |
|---|---|---|
| L01 · LOW | backend/tests/test_offline_importer.py:28,39–41,61–69 | Bổ sung tên giả viết bằng chữ Lào. Fixture hiện dùng chữ Latin. Kiểm tra tên, khoảng trắng và MSSV sau import. |
| L02 · LOW | frontend/src/types/api.ts:210 và backend/app/schemas.py:48 | Cho phép ocr_text nhận null và kiểm tra UI khi không có OCR. |
| L03 · LOW | frontend/src/App.tsx:28–48 | Khi tải lazy chunk lỗi, hiển thị thông báo và cách tải lại qua Error Boundary. |
| L04 · LOW | .env.example:9–17, backend/app/config.py:9–16 và README.md | Đánh dấu biến AI chưa được hỗ trợ hoặc triển khai mapping. Đổi giá trị mẫu phải có hiệu lực đúng như tài liệu. |

## Bằng chứng và phạm vi kiểm chứng

- Trên b9e62dd, pytest riêng T05 đạt 4/4 và Ruff đạt. Đã xác nhận bằng mock việc chọn nhầm MSSV và hai tên file bị rút gọn giống nhau. Hệ quả ghi đè được suy ra từ write_bytes. Bộ test hiện có chỉ đếm bản ghi khi nhập lại dữ liệu không đổi.
- npm.cmd install và build thành công. Vite tạo chunk riêng cho các trang. Typecheck trả mã thành công nhưng danh sách file rỗng. npm audit báo một cảnh báo HIGH.
- Windows PowerShell 5.1.26100.10248 parse cả hai script bằng Parser::ParseFile, mỗi script có 0 lỗi cú pháp. Chưa chạy Ctrl+C, kiểm tra LAN hoặc kết nối Moodle thật.
- Giữ các hành vi đã đạt gồm chặn ZIP traversal thông thường, NFC tiếng Việt, mixed file và onlinetext, dữ liệu giả, khớp /health và /settings/ai của T01, mask key và render cảnh báo bằng JSX.
- T06 chưa tích hợp trên commit này. Dùng mock cho phần chưa có router. Không lấy việc thiếu router làm bằng chứng frontend gửi sai JSON.

## Bàn giao lại cho codex-m2

Trong mỗi PR, ghi mã phát hiện đã xử lý, commit, test hồi quy và kết quả. Nếu thay đổi API, tách PR hợp đồng theo AGENTS.md. Chỉ dùng dữ liệu giả, không đưa khóa, cookie, log chứa PII hoặc bài nộp thật vào PR.

Chạy từ thư mục gốc trong PowerShell với uv và npm.cmd đã có trong PATH.

```powershell
$env:UV_CACHE_DIR = 'D:\.uv-cache'
$env:UV_LINK_MODE = 'hardlink'
$env:UV_PROJECT_ENVIRONMENT = 'D:\.venvs\utb-lms'
Push-Location backend
try {
    uv run pytest -v
    uv run ruff check .
} finally { Pop-Location }
Push-Location frontend
try {
    npm.cmd install
    npm.cmd run typecheck
    npm.cmd run build
    npm.cmd audit
} finally { Pop-Location }
```

Đính kèm thêm kết quả parse bằng Windows PowerShell 5.1 và kiểm thử runtime M09–M11, H06. Ghi rõ mục nào chưa chạy được để reviewer kiểm tra lại.
