import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowRight,
  BookOpen,
  ClipboardList,
  FolderInput,
  Loader2,
  RefreshCw,
  Search,
  Table2,
  Users,
} from 'lucide-react';
import { ApiClientError, apiGet } from '@/api/client';
import { queryKeys } from '@/api/queries';
import { OfflineImportModal } from '@/components/OfflineImportModal';
import type { Course } from '@/types/api';

type SourceFilter = 'all' | 'lms' | 'offline';

export default function CoursesPage() {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState('');
  const [sourceFilter, setSourceFilter] = useState<SourceFilter>('all');
  const [importOpen, setImportOpen] = useState(false);
  const [refreshError, setRefreshError] = useState<string | null>(null);

  const coursesQuery = useQuery({
    queryKey: queryKeys.courses,
    queryFn: () => apiGet<Course[]>('/lms/courses'),
    retry: 0,
  });

  const refreshMutation = useMutation({
    mutationFn: () => apiGet<Course[]>('/lms/courses', { refresh: true }),
    onSuccess: (data) => {
      setRefreshError(null);
      queryClient.setQueryData(queryKeys.courses, data);
    },
    onError: (err) => {
      setRefreshError(
        err instanceof ApiClientError
          ? `${err.message} (${err.code})`
          : 'Không thể làm mới danh sách khóa học từ LMS.',
      );
    },
  });

  const filteredCourses = useMemo(() => {
    const list = coursesQuery.data ?? [];
    const q = search.trim().toLowerCase();
    return list.filter((course) => {
      if (sourceFilter !== 'all' && course.source !== sourceFilter) return false;
      if (!q) return true;
      return (
        course.fullname.toLowerCase().includes(q) ||
        course.shortname.toLowerCase().includes(q) ||
        (course.semester ?? '').toLowerCase().includes(q)
      );
    });
  }, [coursesQuery.data, search, sourceFilter]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Học phần LMS</h1>
          <p className="mt-1 text-sm text-slate-600">
            Đồng bộ danh sách lớp từ Tây Bắc LMS hoặc import thư mục offline (<code>.xlsx</code> +{' '}
            <code>.zip</code>).
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => refreshMutation.mutate()}
            disabled={refreshMutation.isPending}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
          >
            {refreshMutation.isPending ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <RefreshCw className="h-4 w-4" />
            )}
            <span>Làm mới từ LMS</span>
          </button>
          <button
            type="button"
            onClick={() => setImportOpen(true)}
            className="inline-flex items-center gap-2 rounded-lg bg-utb-600 px-3.5 py-2 text-sm font-semibold text-white shadow-sm hover:bg-utb-700"
          >
            <FolderInput className="h-4 w-4" />
            <span>Import thư mục Offline</span>
          </button>
        </div>
      </div>

      {/* Filter toolbar */}
      <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Tìm theo mã lớp, tên học phần hoặc học kỳ..."
            className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
          />
        </div>

        <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-1 text-xs font-medium">
          {(
            [
              { value: 'all', label: 'Tất cả' },
              { value: 'lms', label: 'Từ LMS' },
              { value: 'offline', label: 'Offline' },
            ] as Array<{ value: SourceFilter; label: string }>
          ).map((item) => (
            <button
              key={item.value}
              type="button"
              onClick={() => setSourceFilter(item.value)}
              className={`rounded-md px-3 py-1.5 transition ${
                sourceFilter === item.value
                  ? 'bg-white text-utb-700 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      {refreshError && (
        <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{refreshError}</span>
        </div>
      )}

      {coursesQuery.isError && (
        <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            Không thể tải danh sách học phần (<code>GET /api/v1/lms/courses</code>). Kiểm tra
            backend đang chạy hoặc kết nối LMS tại{' '}
            <Link to="/settings" className="font-semibold underline">
              Cấu hình LMS &amp; AI
            </Link>
            .
          </span>
        </div>
      )}

      {coursesQuery.isLoading ? (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {[1, 2, 3].map((idx) => (
            <div
              key={idx}
              className="h-44 animate-pulse rounded-2xl border border-slate-200 bg-white p-5"
            />
          ))}
        </div>
      ) : filteredCourses.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-3 rounded-2xl border border-dashed border-slate-300 bg-white px-6 py-14 text-center">
          <BookOpen className="h-10 w-10 text-slate-300" />
          <div>
            <p className="text-sm font-semibold text-slate-800">Không tìm thấy học phần phù hợp</p>
            <p className="mt-1 text-xs text-slate-500">
              Thử đổi bộ lọc, bấm <strong>Làm mới từ LMS</strong>, hoặc{' '}
              <strong>Import thư mục Offline</strong>.
            </p>
          </div>
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {filteredCourses.map((course) => (
            <article
              key={course.id}
              className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-sm transition hover:border-utb-200 hover:shadow-md"
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <code className="rounded bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-700">
                    {course.shortname}
                  </code>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                      course.source === 'lms'
                        ? 'bg-utb-50 text-utb-700'
                        : 'bg-slate-100 text-slate-600'
                    }`}
                  >
                    {course.source === 'lms' ? 'LMS' : 'Offline'}
                  </span>
                </div>

                <h2 className="mt-3 text-base font-bold leading-snug text-slate-900">
                  {course.fullname}
                </h2>
                <p className="mt-1 text-xs text-slate-500">
                  {course.semester ?? 'Chưa gắn học kỳ'}
                </p>

                <div className="mt-4 flex flex-wrap gap-4 text-xs text-slate-600">
                  <span className="inline-flex items-center gap-1.5">
                    <Users className="h-3.5 w-3.5 text-slate-400" />
                    {course.student_count ?? 0} sinh viên
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <ClipboardList className="h-3.5 w-3.5 text-slate-400" />
                    {course.assignment_count ?? 0} bài tập
                  </span>
                </div>
              </div>

              <div className="mt-5 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3.5 text-xs font-semibold">
                <div className="flex items-center gap-3">
                  <Link
                    to={`/courses/${course.id}/assignments`}
                    className="text-slate-600 hover:text-utb-700"
                  >
                    Bài tập
                  </Link>
                  <Link
                    to={`/courses/${course.id}/gradebook`}
                    className="inline-flex items-center gap-1 text-slate-600 hover:text-utb-700"
                  >
                    <Table2 className="h-3.5 w-3.5" />
                    Bảng điểm
                  </Link>
                </div>
                <Link
                  to={`/courses/${course.id}`}
                  className="inline-flex items-center gap-1 text-utb-700 hover:text-utb-900"
                >
                  <span>Chi tiết</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
            </article>
          ))}
        </div>
      )}

      <OfflineImportModal open={importOpen} onClose={() => setImportOpen(false)} />
    </div>
  );
}
