import { useParams } from 'react-router-dom';
import { PageStub } from '@/components/PageStub';

export default function CourseDetailPage() {
  const { id } = useParams();
  return (
    <PageStub
      title={`Chi tiết Học phần #${id ?? '—'}`}
      description="Danh sách sinh viên chuẩn MSSV/userid, danh sách bài tập kèm tỷ lệ nộp (file + onlinetext) và nút đồng bộ trực tiếp từ LMS."
      taskId="T07"
      routeHint={`/courses/${id ?? ':id'}`}
      endpoints={[
        'POST /api/v1/lms/courses/{course_id}/sync',
        'GET /api/v1/courses/{course_id}/assignments',
      ]}
    />
  );
}
