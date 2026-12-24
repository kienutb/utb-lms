import { useParams } from 'react-router-dom';
import { PageStub } from '@/components/PageStub';

export default function GradebookPage() {
  const { id } = useParams();
  return (
    <PageStub
      title="Bảng điểm tổng hợp & Xuất Excel UTB"
      description="Tổng hợp điểm quá trình theo sinh viên × bài tập, xem trước dry-run trước khi đẩy điểm lên Moodle, và xuất file Excel 3 sheet (DTP, DD, All) chuẩn ĐH Tây Bắc."
      taskId="T18"
      routeHint={id ? `/courses/${id}/gradebook` : '/gradebook'}
      endpoints={[
        'GET /api/v1/courses/{course_id}/gradebook',
        'POST /api/v1/assignments/{assignment_id}/push-grades',
        'GET /api/v1/assignments/{assignment_id}/sync-logs',
        'GET /api/v1/courses/{course_id}/export-utb-excel',
      ]}
    />
  );
}
