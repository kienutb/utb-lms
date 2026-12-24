import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Calendar,
  CheckCircle2,
  ClipboardList,
  Download,
  FileText,
  Loader2,
  RefreshCw,
  Table2,
  Users,
} from 'lucide-react';
import { ApiClientError, apiGet, apiPost } from '@/api/client';
import { queryKeys } from '@/api/queries';
import type { Assignment, AssignmentCategory, Course, Student } from '@/types/api';

interface CourseSyncResponse {
  students_synced?: number;
  assignments_synced?: number;
  submissions_synced?: number;
  files_downloaded?: number;
}

const CATEGORY_LABELS: Record<AssignmentCategory, string> = {
  attendance: 'Chuyên cần',
  homework: 'Bài tập',
  group: 'Bài tập nhóm',
  midterm: 'Giữa kỳ',
  essay_photo: 'Tự luận ảnh',
};

type ActiveTab = 'assignments' | 'students';

export default function CourseDetailPage() {
  const { id } = useParams();
  const courseId = id ?? '';
  const queryClient = useQueryClient();
  const [downloadFiles, setDownloadFiles] = useState(true);
  const [activeTab, setActiveTab] = useState<ActiveTab>('assignments');
  const [syncMessage, setSyncMessage] = useState<{ tone: 'ok' | 'err'; text: string } | null>(null);

  const coursesQuery = useQuery({
    queryKey: queryKeys.courses,
    queryFn: () => apiGet<Course[]>('/lms/courses'),
    retry: 0,
  });

  const assignmentsQuery = useQuery({
    queryKey: queryKeys.courseAssignments(courseId),
    queryFn: () => apiGet<Assignment[]>(`/courses/${courseId}/assignments`),
    enabled: Boolean(courseId),
    retry: 0,
  });

  // M05: Student roster ordered by MSSV (requires GET /courses/{id}/students from T06).
  const studentsQuery = useQuery({
    queryKey: queryKeys.courseStudents(courseId),
    queryFn: () => apiGet<Student[]>(`/courses/${courseId}/students`),
    enabled: Boolean(courseId),
    retry: 0,
  });

  const course = coursesQuery.data?.find((c) => String(c.id) === courseId);

  const syncMutation = useMutation({
    mutationFn: () =>
      apiPost<CourseSyncResponse>(`/lms/courses/${courseId}/sync`, {
        download_files: downloadFiles,
      }),
    onSuccess: (res) => {
      const parts = [
        res.students_synced !== undefined ? `${res.students_synced} SV` : null,
        res.assignments_synced !== undefined ? `${res.assignments_synced} bài tập` : null,
        res.submissions_synced !== undefined ? `${res.submissions_synced} bài nộp` : null,
        res.files_downloaded !== undefined ? `${res.files_downloaded} tệp mới` : null,
      ].filter(Boolean);
      setSyncMessage({
        tone: 'ok',
        text: `Đồng bộ thành công${parts.length > 0 ? `: ${parts.join(' · ')}` : '.'}`,
      });
      void queryClient.invalidateQueries({ queryKey: queryKeys.courses });
      void queryClient.invalidateQueries({ queryKey: queryKeys.courseAssignments(courseId) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.courseStudents(courseId) });
    },
    onError: (err) => {
      setSyncMessage({
        tone: 'err',
        text:
          err instanceof ApiClientError
            ? `${err.message} (${err.code})`
            : 'Đồng bộ khóa học thất bại.',
      });
    },
  });

  const assignments = assignmentsQuery.data ?? [];
  // M05: Always render students sorted by MSSV ascending even if backend returns unsorted rows.
  const students = [...(studentsQuery.data ?? [])].sort((a, b) =>
    a.mssv.localeCompare(b.mssv, 'vi', { numeric: true, sensitivity: 'base' }),
  );

  return (
    <div className="space-y-6">
      <div>
        <Link
          to="/courses"
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-500 hover:text-utb-700"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          <span>Quay lại danh sách học phần</span>
        </Link>
      </div>

      {/* Course header */}
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <code className="rounded bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-700">
                {course?.shortname ?? `course #${courseId}`}
              </code>
              {course && (
                <span
                  className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                    course.source === 'lms'
                      ? 'bg-utb-50 text-utb-700'
                      : 'bg-slate-100 text-slate-600'
                  }`}
                >
                  {course.source === 'lms' ? 'LMS' : 'Offline'}
                </span>
              )}
            </div>
            <h1 className="text-2xl font-bold text-slate-900">
              {course?.fullname ?? `Chi tiết học phần #${courseId}`}
            </h1>
            <div className="flex flex-wrap gap-4 text-xs text-slate-500">
              {course?.semester && <span>{course.semester}</span>}
              <span className="inline-flex items-center gap-1">
                <Users className="h-3.5 w-3.5" />
                {studentsQuery.isSuccess ? students.length : (course?.student_count ?? 0)} sinh viên
              </span>
              <span className="inline-flex items-center gap-1">
                <ClipboardList className="h-3.5 w-3.5" />
                {assignments.length} bài tập
              </span>
              {course?.last_synced_at && (
                <span>
                  Đồng bộ lần cuối: {new Date(course.last_synced_at).toLocaleString('vi-VN')}
                </span>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Link
              to={`/courses/${courseId}/assignments`}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              <ClipboardList className="h-4 w-4" />
              <span>Ra bài tập &amp; Rubric</span>
            </Link>
            <Link
              to={`/courses/${courseId}/gradebook`}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              <Table2 className="h-4 w-4" />
              <span>Bảng điểm UTB</span>
            </Link>
          </div>
        </div>

        {/* Sync control bar */}
        <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
          <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-slate-700">
            <input
              type="checkbox"
              checked={downloadFiles}
              onChange={(e) => setDownloadFiles(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300 text-utb-600 focus:ring-utb-500"
            />
            <Download className="h-4 w-4 text-slate-400" />
            <span>Tải kèm file bài nộp về cache cục bộ (chống trùng bằng SHA-256)</span>
          </label>

          <button
            type="button"
            disabled={syncMutation.isPending || !courseId}
            onClick={() => syncMutation.mutate()}
            className="inline-flex items-center gap-2 rounded-lg bg-utb-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-utb-700 disabled:opacity-60"
          >
            {syncMutation.isPending ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <RefreshCw className="h-4 w-4" />
            )}
            <span>{syncMutation.isPending ? 'Đang đồng bộ...' : 'Đồng bộ LMS'}</span>
          </button>
        </div>

        {syncMessage && (
          <div
            className={`mt-4 flex items-start gap-2 rounded-xl border p-3 text-sm ${
              syncMessage.tone === 'ok'
                ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                : 'border-rose-200 bg-rose-50 text-rose-700'
            }`}
          >
            {syncMessage.tone === 'ok' ? (
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
            ) : (
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            )}
            <span>{syncMessage.text}</span>
          </div>
        )}
      </section>

      {/* Tabs: Assignments | Students */}
      <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-6 py-3">
          <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-1 text-xs font-semibold">
            <button
              type="button"
              onClick={() => setActiveTab('assignments')}
              className={`rounded-md px-3 py-1.5 transition ${
                activeTab === 'assignments'
                  ? 'bg-white text-utb-700 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Bài tập ({assignments.length})
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('students')}
              className={`rounded-md px-3 py-1.5 transition ${
                activeTab === 'students'
                  ? 'bg-white text-utb-700 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Sinh viên ({studentsQuery.isSuccess ? students.length : (course?.student_count ?? 0)})
            </button>
          </div>
        </div>

        {activeTab === 'assignments' ? (
          assignmentsQuery.isError ? (
            <div className="flex items-start gap-2 p-6 text-sm text-amber-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>
                Chưa tải được bài tập (<code>GET /api/v1/courses/{courseId}/assignments</code>).
              </span>
            </div>
          ) : assignmentsQuery.isLoading ? (
            <div className="p-6 text-sm text-slate-500">Đang tải danh sách bài tập...</div>
          ) : assignments.length === 0 ? (
            <div className="flex flex-col items-center justify-center gap-2 px-6 py-12 text-center">
              <FileText className="h-8 w-8 text-slate-300" />
              <p className="text-sm font-semibold text-slate-700">Chưa có bài tập nào</p>
              <p className="text-xs text-slate-500">
                Bấm <strong>Đồng bộ LMS</strong> để lấy bài tập hiện có hoặc vào{' '}
                <strong>Ra bài tập &amp; Rubric</strong> để tạo mới.
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
                <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="px-6 py-3">Bài tập</th>
                    <th className="px-4 py-3">Loại / Nộp</th>
                    <th className="px-4 py-3">Hạn nộp</th>
                    <th className="px-4 py-3">Tiến độ</th>
                    <th className="px-6 py-3 text-right">Thao tác</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {assignments.map((assign) => {
                    const stats = assign.submission_stats;
                    return (
                      <tr key={assign.id} className="hover:bg-slate-50/70">
                        <td className="px-6 py-4">
                          <p className="font-semibold text-slate-900">{assign.title}</p>
                          <p className="mt-0.5 text-xs text-slate-500">
                            Thang điểm: {assign.max_grade}
                            {assign.section_number !== null ? ` · Mục ${assign.section_number}` : ''}
                          </p>
                        </td>
                        <td className="px-4 py-4">
                          <div className="flex flex-wrap gap-1.5 text-[11px] font-semibold">
                            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-slate-700">
                              {CATEGORY_LABELS[assign.category] ?? assign.category}
                            </span>
                            {assign.allow_file && (
                              <span className="rounded-full bg-utb-50 px-2 py-0.5 text-utb-700">
                                File
                              </span>
                            )}
                            {assign.allow_onlinetext && (
                              <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-indigo-700">
                                Online text
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="whitespace-nowrap px-4 py-4 text-xs text-slate-600">
                          {assign.due_at ? (
                            <span className="inline-flex items-center gap-1">
                              <Calendar className="h-3.5 w-3.5 text-slate-400" />
                              {new Date(assign.due_at).toLocaleString('vi-VN')}
                            </span>
                          ) : (
                            '—'
                          )}
                        </td>
                        <td className="px-4 py-4 text-xs">
                          {stats ? (
                            <div className="space-y-1">
                              <p className="font-medium text-slate-800">
                                Nộp: {stats.submitted}/{stats.total_students}
                              </p>
                              <div className="flex flex-wrap gap-2 text-[11px]">
                                <span className="text-amber-700">Nháp AI: {stats.ai_draft}</span>
                                <span className="text-utb-700">Duyệt: {stats.approved}</span>
                                <span className="text-emerald-700">Đã đẩy: {stats.synced}</span>
                              </div>
                            </div>
                          ) : (
                            <span className="text-slate-400">Chưa đồng bộ</span>
                          )}
                        </td>
                        <td className="whitespace-nowrap px-6 py-4 text-right">
                          <Link
                            to={`/assignments/${assign.id}/grade`}
                            className="inline-flex items-center gap-1 rounded-lg bg-utb-50 px-3 py-1.5 text-xs font-semibold text-utb-700 hover:bg-utb-100"
                          >
                            <span>Chấm bài AI</span>
                            <ArrowRight className="h-3.5 w-3.5" />
                          </Link>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )
        ) : studentsQuery.isError ? (
          <div className="flex items-start gap-2 p-6 text-sm text-amber-800">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              Chưa tải được danh sách sinh viên (<code>GET /api/v1/courses/{courseId}/students</code>
              ). Endpoint này cần được tích hợp cùng <code>T06</code>.
            </span>
          </div>
        ) : studentsQuery.isLoading ? (
          <div className="p-6 text-sm text-slate-500">Đang tải danh sách sinh viên...</div>
        ) : students.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-2 px-6 py-12 text-center">
            <Users className="h-8 w-8 text-slate-300" />
            <p className="text-sm font-semibold text-slate-700">Lớp chưa có sinh viên</p>
            <p className="text-xs text-slate-500">
              Bấm <strong>Đồng bộ LMS</strong> hoặc import tệp <code>*participants*.xlsx</code>.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
              <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-6 py-3">STT</th>
                  <th className="px-4 py-3">MSSV</th>
                  <th className="px-4 py-3">Họ và tên</th>
                  <th className="px-4 py-3">Lớp / Nhóm</th>
                  <th className="px-6 py-3">Email</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {students.map((st, idx) => (
                  <tr key={st.id} className="hover:bg-slate-50/70">
                    <td className="px-6 py-3 text-xs text-slate-500">{idx + 1}</td>
                    <td className="px-4 py-3 font-mono text-xs font-semibold text-slate-900">
                      {st.mssv}
                    </td>
                    <td className="px-4 py-3 font-medium text-slate-900">{st.full_name}</td>
                    <td className="px-4 py-3 text-xs text-slate-600">{st.class_group ?? '—'}</td>
                    <td className="px-6 py-3 text-xs text-slate-600">{st.email ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
