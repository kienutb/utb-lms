import { PageStub } from '@/components/PageStub';

export default function CoursesPage() {
  return (
    <PageStub
      title="Danh sách Học phần LMS"
      description="Đồng bộ lớp học phần từ Tây Bắc LMS hoặc import thư mục offline (.xlsx participants + .zip/.folder bài nộp gồm cả file lẫn onlinetext)."
      taskId="T07"
      routeHint="/courses"
      endpoints={['GET /api/v1/lms/courses', 'POST /api/v1/lms/import-offline']}
    />
  );
}
