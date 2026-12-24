import { PageStub } from '@/components/PageStub';

export default function DashboardPage() {
  return (
    <PageStub
      title="Tổng quan UTB-LMS Assistant"
      description="Bảng điều khiển tóm tắt số lớp học phần, bài tập đang mở, bài nộp chờ AI chấm, bài đã duyệt và trạng thái đồng bộ với Tây Bắc LMS (lms.utb.edu.vn)."
      taskId="T07"
      routeHint="/"
      endpoints={['GET /api/v1/health', 'GET /api/v1/lms/status', 'GET /api/v1/lms/courses']}
    />
  );
}
