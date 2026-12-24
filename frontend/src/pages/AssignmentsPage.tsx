import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowLeft,
  ClipboardCheck,
  ClipboardList,
  Copy,
  FilePlus2,
  Loader2,
  RefreshCw,
  Search,
} from 'lucide-react';
import { ApiClientError, apiGet } from '@/api/client';
import { queryKeys, useLmsStatusQuery } from '@/api/queries';
import { AssignmentFormModal } from '@/components/AssignmentFormModal';
import { CloneAssignmentModal } from '@/components/CloneAssignmentModal';
import { RubricEditor } from '@/components/RubricEditor';
import type { Assignment, AssignmentCategory, Course } from '@/types/api';

const CATEGORY_LABELS: Record<AssignmentCategory, string> = {
  attendance: 'Chuyên cần',
  homework: 'Bài tập',
  group: 'Bài tập nhóm',
  midterm: 'Giữa kỳ',
  essay_photo: 'Tự luận ảnh',
};

function formatDateVi(iso: string | null): string {
  if (!iso) return 'Không giới hạn';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleString('vi-VN', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export default function AssignmentsPage() {
  const { id: routeCourseId } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const isCourseRoute = routeCourseId !== undefined;
  const isValidRouteId =
    isCourseRoute && /^\d+$/.test(routeCourseId) && Number.isSafeInteger(Number(routeCourseId)) && Number(routeCourseId) > 0;
  const parsedRouteCourseId = isValidRouteId ? Number(routeCourseId) : null;

  // Used only on `/assignments` (when URL does not pin a course ID).
  const [manualCourseId, setManualCourseId] = useState<number | null>(null);
  const [selectedAssignmentId, setSelectedAssignmentId] = useState<number | null>(null);
  const [isRubricDirty, setIsRubricDirty] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [categoryFilter, setCategoryFilter] = useState<'all' | AssignmentCategory>('all');
  const [createOpen, setCreateOpen] = useState(false);
  const [cloneTarget, setCloneTarget] = useState<Assignment | null>(null);

  const prevCourseIdRef = useRef<number | null>(null);
  const pendingCreatedIdRef = useRef<number | null>(null);

  const lmsStatusQuery = useLmsStatusQuery();
  const sessionEnabled = Boolean(lmsStatusQuery.data?.session_enabled);

  const coursesQuery = useQuery({
    queryKey: queryKeys.courses,
    queryFn: () => apiGet<Course[]>('/lms/courses'),
  });

  const courses = coursesQuery.data ?? [];

  // H03: derive activeCourseId directly from URL on `/courses/:id/assignments`
  // so selecting another course navigates the URL cleanly and Back/Forward works.
  const activeCourseId = useMemo<number | null>(() => {
    if (isCourseRoute) {
      return parsedRouteCourseId;
    }
    if (manualCourseId !== null && courses.some((c) => c.id === manualCourseId)) {
      return manualCourseId;
    }
    if (courses.length === 0) return null;
    const firstLms = courses.find((c) => c.source === 'lms');
    return (firstLms ?? courses[0]).id;
  }, [isCourseRoute, parsedRouteCourseId, manualCourseId, courses]);

  const selectedCourse = useMemo(
    () => (activeCourseId !== null ? courses.find((c) => c.id === activeCourseId) ?? null : null),
    [courses, activeCourseId],
  );

  const routeCourseMissing =
    isCourseRoute && isValidRouteId && coursesQuery.isSuccess && !selectedCourse;

  // Only reset selected assignment when the active course actually changes (never on courses refetch).
  useEffect(() => {
    if (prevCourseIdRef.current !== activeCourseId) {
      prevCourseIdRef.current = activeCourseId;
      pendingCreatedIdRef.current = null;
      setSelectedAssignmentId(null);
      setIsRubricDirty(false);
    }
  }, [activeCourseId]);

  const assignmentsQuery = useQuery({
    queryKey: queryKeys.courseAssignments(activeCourseId ?? 0),
    queryFn: () => apiGet<Assignment[]>(`/courses/${activeCourseId}/assignments`),
    enabled: Boolean(activeCourseId && (!coursesQuery.isSuccess || selectedCourse)),
  });

  const assignments = assignmentsQuery.data ?? [];

  const filteredAssignments = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return assignments.filter((a) => {
      if (categoryFilter !== 'all' && a.category !== categoryFilter) return false;
      if (q && !a.title.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [assignments, searchQuery, categoryFilter]);

  useEffect(() => {
    const pendingId = pendingCreatedIdRef.current;
    if (pendingId !== null) {
      if (assignments.some((a) => a.id === pendingId)) {
        pendingCreatedIdRef.current = null;
        if (selectedAssignmentId !== pendingId) {
          setSelectedAssignmentId(pendingId);
        }
        return;
      }
      if (assignmentsQuery.isFetching) {
        return;
      }
      pendingCreatedIdRef.current = null;
    }

    if (assignments.length === 0) {
      if (selectedAssignmentId !== null) {
        setSelectedAssignmentId(null);
      }
      return;
    }
    if (
      selectedAssignmentId === null ||
      !assignments.some((a) => a.id === selectedAssignmentId)
    ) {
      setSelectedAssignmentId(assignments[0].id);
    }
  }, [assignments, selectedAssignmentId, assignmentsQuery.isFetching]);

  const selectedAssignment = useMemo(
    () => assignments.find((a) => a.id === selectedAssignmentId) ?? null,
    [assignments, selectedAssignmentId],
  );

  const confirmLeaveDirtyRubric = useCallback(
    (actionLabel: string): boolean => {
      if (!isRubricDirty) return true;
      return window.confirm(
        `Rubric hiện tại có thay đổi chưa lưu. Bạn có chắc muốn ${actionLabel} và bỏ các thay đổi chưa lưu?`,
      );
    },
    [isRubricDirty],
  );

  const handleSelectCourse = (nextId: number) => {
    if (!Number.isFinite(nextId) || nextId === activeCourseId) return;
    if (!confirmLeaveDirtyRubric('chuyển sang học phần khác')) return;
    pendingCreatedIdRef.current = null;
    setSelectedAssignmentId(null);
    setIsRubricDirty(false);
    if (isCourseRoute) {
      navigate(`/courses/${nextId}/assignments`);
    } else {
      setManualCourseId(nextId);
    }
  };

  const handleSelectAssignment = (assignId: number) => {
    if (assignId === selectedAssignmentId) return;
    if (!confirmLeaveDirtyRubric('chuyển sang bài tập khác')) return;
    setIsRubricDirty(false);
    setSelectedAssignmentId(assignId);
  };

  const handleAssignmentCreated = (created: Assignment) => {
    // L01: Ignore stale responses belonging to a different course.
    if (created.course_id !== activeCourseId) return;

    // Ensure created assignment is present in cache without duplicates.
    queryClient.setQueryData<Assignment[]>(
      queryKeys.courseAssignments(created.course_id),
      (prev) => {
        if (!prev) return [created];
        const exists = prev.some((item) => item.id === created.id);
        return exists
          ? prev.map((item) => (item.id === created.id ? created : item))
          : [...prev, created];
      },
    );

    // Clear filters if they would hide the newly created assignment.
    if (categoryFilter !== 'all' && created.category !== categoryFilter) {
      setCategoryFilter('all');
    }
    const q = searchQuery.trim().toLowerCase();
    if (q && !created.title.toLowerCase().includes(q)) {
      setSearchQuery('');
    }

    pendingCreatedIdRef.current = created.id;
    setIsRubricDirty(false);
    setSelectedAssignmentId(created.id);
  };

  const handleDirtyChange = useCallback((dirty: boolean) => {
    setIsRubricDirty(dirty);
  }, []);

  return (
    <div className="space-y-6">
      {/* Page header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          {isCourseRoute && isValidRouteId && (
            <Link
              to={`/courses/${parsedRouteCourseId}`}
              className="inline-flex items-center gap-1 text-xs font-medium text-utb-700 hover:underline"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              <span>Quay lại chi tiết học phần</span>
            </Link>
          )}
          <h1 className="text-2xl font-bold text-slate-900">Ra bài tập, Nhân bản &amp; Rubric</h1>
          <p className="text-sm text-slate-600">
            Tạo bài tập trực tiếp lên Tây Bắc LMS, nhân bản sang nhiều lớp song song và soạn Rubric
            (hỗ trợ AI tạo nháp).
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={!selectedCourse || assignmentsQuery.isFetching}
            onClick={() => void assignmentsQuery.refetch()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw
              className={`h-4 w-4 ${assignmentsQuery.isFetching ? 'animate-spin' : ''}`}
            />
            <span>Làm mới</span>
          </button>
          <button
            type="button"
            disabled={!selectedCourse}
            onClick={() => setCreateOpen(true)}
            className="inline-flex items-center gap-2 rounded-lg bg-utb-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-utb-700 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <FilePlus2 className="h-4 w-4" />
            <span>Tạo bài tập lên LMS</span>
          </button>
        </div>
      </div>

      {/* Course selector bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-center gap-3">
          <label htmlFor="course-picker" className="text-sm font-medium text-slate-700">
            Học phần:
          </label>
          {coursesQuery.isLoading ? (
            <span className="inline-flex items-center gap-2 text-sm text-slate-500">
              <Loader2 className="h-4 w-4 animate-spin" />
              Đang tải học phần...
            </span>
          ) : courses.length === 0 ? (
            <span className="text-sm text-slate-500">
              Chưa có học phần nào.{' '}
              <Link to="/courses" className="font-semibold text-utb-700 hover:underline">
                Đồng bộ LMS hoặc Import Offline
              </Link>
              .
            </span>
          ) : (
            <select
              id="course-picker"
              value={activeCourseId ?? ''}
              onChange={(e) => handleSelectCourse(Number(e.target.value))}
              className="min-w-[260px] rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-900 outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
            >
              {!isValidRouteId && isCourseRoute && (
                <option value="" disabled>
                  -- Chọn học phần hợp lệ --
                </option>
              )}
              {routeCourseMissing && (
                <option value={parsedRouteCourseId ?? ''} disabled>
                  Không tìm thấy học phần #{parsedRouteCourseId}
                </option>
              )}
              {courses.map((course) => (
                <option key={course.id} value={course.id}>
                  {course.shortname} — {course.fullname}
                </option>
              ))}
            </select>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs font-medium">
          {selectedCourse && (
            <span
              className={[
                'rounded-full px-2.5 py-1 ring-1 ring-inset',
                selectedCourse.source === 'lms'
                  ? 'bg-utb-50 text-utb-700 ring-utb-200'
                  : 'bg-slate-100 text-slate-600 ring-slate-200',
              ].join(' ')}
            >
              {selectedCourse.source === 'lms' ? 'Liên kết Moodle LMS' : 'Offline cục bộ'}
            </span>
          )}
          <span
            className={[
              'rounded-full px-2.5 py-1 ring-1 ring-inset',
              sessionEnabled
                ? 'bg-emerald-50 text-emerald-700 ring-emerald-200'
                : 'bg-amber-50 text-amber-700 ring-amber-200',
            ].join(' ')}
          >
            {sessionEnabled ? 'Web Session sẵn sàng' : 'Chưa kết nối Web Session'}
          </span>
        </div>
      </div>

      {isCourseRoute && !isValidRouteId && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-rose-200 bg-rose-50 p-5 text-sm text-rose-700">
          <div className="flex items-start gap-2">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              Mã học phần trên đường dẫn (<code>{routeCourseId}</code>) không hợp lệ.
            </span>
          </div>
          <div className="flex items-center gap-2">
            <Link
              to="/assignments"
              className="rounded-lg bg-white px-3 py-1.5 text-xs font-semibold text-utb-700 ring-1 ring-slate-200 hover:bg-slate-50"
            >
              Về trang bài tập
            </Link>
            <Link
              to="/courses"
              className="rounded-lg bg-utb-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-utb-700"
            >
              Danh sách học phần
            </Link>
          </div>
        </div>
      )}

      {routeCourseMissing && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-200 bg-amber-50 p-5 text-sm text-amber-800">
          <div className="flex items-start gap-2">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              Không tìm thấy học phần <strong>#{parsedRouteCourseId}</strong> trong danh sách đã
              đồng bộ.
            </span>
          </div>
          <div className="flex items-center gap-2">
            <Link
              to="/assignments"
              className="rounded-lg bg-white px-3 py-1.5 text-xs font-semibold text-utb-700 ring-1 ring-amber-200 hover:bg-amber-100"
            >
              Chọn học phần khác
            </Link>
            <Link
              to="/courses"
              className="rounded-lg bg-utb-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-utb-700"
            >
              Danh sách học phần
            </Link>
          </div>
        </div>
      )}

      {coursesQuery.isError && (
        <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            {coursesQuery.error instanceof ApiClientError
              ? `${coursesQuery.error.message} (${coursesQuery.error.code})`
              : 'Không thể tải danh sách học phần.'}
          </span>
        </div>
      )}

      {/* Main master-detail layout */}
      {selectedCourse && (
        <div className="grid gap-6 lg:grid-cols-12">
          {/* Left column: Assignment list */}
          <section className="space-y-4 lg:col-span-5">
            <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
              <div className="flex flex-wrap gap-2">
                <div className="relative min-w-[160px] flex-1">
                  <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Tìm tên bài tập..."
                    className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm text-slate-900 outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
                  />
                </div>
                <select
                  value={categoryFilter}
                  onChange={(e) => setCategoryFilter(e.target.value as 'all' | AssignmentCategory)}
                  aria-label="Lọc nhóm điểm"
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs font-medium text-slate-700 outline-none focus:border-utb-500"
                >
                  <option value="all">Tất cả nhóm</option>
                  {Object.entries(CATEGORY_LABELS).map(([key, label]) => (
                    <option key={key} value={key}>
                      {label}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {assignmentsQuery.isLoading ? (
              <div className="flex min-h-[200px] items-center justify-center rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-500 shadow-sm">
                <Loader2 className="mr-2 h-4 w-4 animate-spin text-utb-600" />
                <span>Đang tải danh sách bài tập...</span>
              </div>
            ) : assignmentsQuery.isError ? (
              <div className="rounded-2xl border border-rose-200 bg-rose-50 p-5 text-sm text-rose-700">
                <div className="flex items-start gap-2">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>
                    {assignmentsQuery.error instanceof ApiClientError
                      ? `${assignmentsQuery.error.message} (${assignmentsQuery.error.code})`
                      : 'Không thể tải danh sách bài tập.'}
                  </span>
                </div>
              </div>
            ) : filteredAssignments.length === 0 ? (
              <div className="flex flex-col items-center justify-center gap-3 rounded-2xl border border-dashed border-slate-300 bg-white px-6 py-12 text-center">
                <ClipboardList className="h-8 w-8 text-slate-400" />
                <div>
                  <p className="text-sm font-semibold text-slate-800">
                    {assignments.length === 0
                      ? 'Chưa có bài tập nào trong học phần này'
                      : 'Không có bài tập khớp bộ lọc'}
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    Bấm &ldquo;Tạo bài tập lên LMS&rdquo; hoặc đồng bộ khóa học từ Moodle.
                  </p>
                </div>
              </div>
            ) : (
              <div className="space-y-3">
                {filteredAssignments.map((assign) => {
                  const active = assign.id === selectedAssignmentId;
                  const stats = assign.submission_stats;
                  return (
                    <article
                      key={assign.id}
                      data-assignment-id={assign.id}
                      className={[
                        'rounded-2xl border bg-white p-4 shadow-sm transition',
                        active
                          ? 'border-utb-500 ring-2 ring-utb-100'
                          : 'border-slate-200 hover:border-slate-300',
                      ].join(' ')}
                    >
                      <button
                        type="button"
                        onClick={() => handleSelectAssignment(assign.id)}
                        className="w-full text-left"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <h3 className="text-sm font-bold text-slate-900">{assign.title}</h3>
                          <span className="shrink-0 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-700">
                            {CATEGORY_LABELS[assign.category] ?? assign.category}
                          </span>
                        </div>

                        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
                          <span>Phần {assign.section_number ?? '—'}</span>
                          <span>
                            Thang điểm:{' '}
                            <strong className="text-slate-700">
                              {assign.max_grade > 0 ? `/${assign.max_grade}` : 'Scale'}
                            </strong>
                          </span>
                          <span>
                            {[
                              assign.allow_file ? 'Tệp' : null,
                              assign.allow_onlinetext ? 'Văn bản' : null,
                            ]
                              .filter(Boolean)
                              .join(' + ') || '—'}
                          </span>
                        </div>

                        <p className="mt-1.5 text-xs text-slate-500">
                          Hạn nộp: {formatDateVi(assign.due_at)}
                        </p>

                        <div className="mt-2.5 flex flex-wrap items-center gap-2 text-[11px] font-medium">
                          {assign.active_rubric_id ? (
                            <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-emerald-700 ring-1 ring-emerald-200">
                              Có Rubric
                            </span>
                          ) : (
                            <span className="rounded-full bg-amber-50 px-2 py-0.5 text-amber-700 ring-1 ring-amber-200">
                              Chưa có Rubric
                            </span>
                          )}
                          {stats && (
                            <span className="text-slate-500">
                              Nộp: {stats.submitted}/{stats.total_students} · Duyệt:{' '}
                              {stats.approved + stats.synced}
                            </span>
                          )}
                        </div>
                      </button>

                      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
                        <button
                          type="button"
                          onClick={() => handleSelectAssignment(assign.id)}
                          className={[
                            'rounded-lg px-2.5 py-1.5 text-xs font-semibold',
                            active
                              ? 'bg-utb-600 text-white'
                              : 'bg-utb-50 text-utb-700 hover:bg-utb-100',
                          ].join(' ')}
                        >
                          Sửa Rubric
                        </button>
                        <button
                          type="button"
                          onClick={() => setCloneTarget(assign)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                        >
                          <Copy className="h-3.5 w-3.5" />
                          <span>Nhân bản đa lớp</span>
                        </button>
                        <Link
                          to={`/assignments/${assign.id}/grade`}
                          className="ml-auto inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-utb-700 hover:bg-utb-50"
                        >
                          <ClipboardCheck className="h-3.5 w-3.5" />
                          <span>Chấm bài</span>
                        </Link>
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </section>

          {/* Right column: Active Rubric Editor */}
          <section className="lg:col-span-7">
            {selectedAssignment ? (
              <RubricEditor
                key={selectedAssignment.id}
                assignment={selectedAssignment}
                courseId={selectedCourse.id}
                onDirtyChange={handleDirtyChange}
              />
            ) : (
              <div className="flex min-h-[320px] flex-col items-center justify-center gap-2 rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center">
                <ClipboardList className="h-8 w-8 text-slate-400" />
                <p className="text-sm font-semibold text-slate-700">
                  Chọn một bài tập bên trái để biên soạn Rubric
                </p>
                <p className="text-xs text-slate-500">
                  Hoặc tạo bài tập mới trực tiếp lên Tây Bắc LMS.
                </p>
              </div>
            )}
          </section>
        </div>
      )}

      {/* Modals */}
      <AssignmentFormModal
        open={createOpen}
        course={selectedCourse}
        sessionEnabled={sessionEnabled}
        onClose={() => setCreateOpen(false)}
        onCreated={handleAssignmentCreated}
      />

      <CloneAssignmentModal
        open={Boolean(cloneTarget)}
        assignment={cloneTarget}
        courses={courses}
        sessionEnabled={sessionEnabled}
        onClose={() => setCloneTarget(null)}
      />
    </div>
  );
}
