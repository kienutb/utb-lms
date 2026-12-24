import { useParams } from 'react-router-dom';
import { PageStub } from '@/components/PageStub';

export default function AssignmentsPage() {
  const { id } = useParams();
  return (
    <PageStub
      title="Ra bài tập, Nhân bản đa lớp & Rubric"
      description="Tạo bài tập trực tiếp lên Tây Bắc LMS (qua MoodleSession), nhân bản bài tập sang nhiều lớp song song, và biên soạn Rubric / AI tạo nháp Rubric."
      taskId="T09"
      routeHint={id ? `/courses/${id}/assignments` : '/assignments'}
      endpoints={[
        'POST /api/v1/courses/{course_id}/assignments',
        'POST /api/v1/assignments/{assignment_id}/clone',
        'GET /api/v1/assignments/{assignment_id}/rubric',
        'PUT /api/v1/assignments/{assignment_id}/rubric',
        'POST /api/v1/rubrics/generate-ai',
      ]}
    />
  );
}
