import { useParams } from 'react-router-dom';
import { PageStub } from '@/components/PageStub';

export default function GradingWorkbenchPage() {
  const { id } = useParams();
  return (
    <PageStub
      title={`Bàn chấm AI (Split-view) · Bài tập #${id ?? '—'}`}
      description="Cột trái xem ảnh/PDF/Word/code/onlinetext (zoom, xoay, chuyển trang); cột phải hiển thị OCR text, cảnh báo chữ mờ, bảng điểm tiêu chí AI và duyệt điểm trước khi đẩy LMS."
      taskId="T14"
      routeHint={`/assignments/${id ?? ':id'}/grade`}
      endpoints={[
        'GET /api/v1/assignments/{assignment_id}/submissions',
        'GET /api/v1/submissions/{submission_id}/files/{file_id}',
        'POST /api/v1/submissions/{submission_id}/grade-ai',
        'POST /api/v1/assignments/{assignment_id}/grade-ai-batch',
        'PATCH /api/v1/grades/{result_id}',
      ]}
    />
  );
}
