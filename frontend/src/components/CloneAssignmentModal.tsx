import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, CheckCircle2, Copy, Loader2, X } from 'lucide-react';
import { ApiClientError, apiPost } from '@/api/client';
import { queryKeys } from '@/api/queries';
import type { Assignment, Course } from '@/types/api';

interface CloneAssignmentModalProps {
  open: boolean;
  assignment: Assignment | null;
  courses: Course[];
  sessionEnabled: boolean;
  onClose: () => void;
  onCloned?: (created: Assignment[]) => void;
}

interface PartialCloneInfo {
  createdCourseIds: number[];
  failedCourseId: number | null;
}

function mergeUniqueIds(existing: number[], incoming: number[]): number[] {
  const seen = new Set(existing);
  const next = [...existing];
  for (const id of incoming) {
    if (!seen.has(id)) {
      seen.add(id);
      next.push(id);
    }
  }
  return next;
}

function mergeAssignmentsByCourse(existing: Assignment[], incoming: Assignment[]): Assignment[] {
  const byCourse = new Map<number, Assignment>();
  for (const item of existing) {
    byCourse.set(item.course_id, item);
  }
  for (const item of incoming) {
    byCourse.set(item.course_id, item);
  }
  return Array.from(byCourse.values());
}

export function CloneAssignmentModal({
  open,
  assignment,
  courses,
  sessionEnabled,
  onClose,
  onCloned,
}: CloneAssignmentModalProps) {
  const queryClient = useQueryClient();
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [succeededCourseIds, setSucceededCourseIds] = useState<number[]>([]);
  const [succeededAssignments, setSucceededAssignments] = useState<Assignment[]>([]);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [partialInfo, setPartialInfo] = useState<PartialCloneInfo | null>(null);

  const courseById = useMemo(() => new Map(courses.map((c) => [c.id, c])), [courses]);

  const succeededSet = useMemo(() => new Set(succeededCourseIds), [succeededCourseIds]);

  const eligibleCourses = useMemo(() => {
    if (!assignment) return [];
    return courses.filter(
      (c) =>
        c.id !== assignment.course_id &&
        c.source === 'lms' &&
        Boolean(c.moodle_course_id && c.moodle_course_id > 0),
    );
  }, [assignment, courses]);

  const selectableCourses = useMemo(
    () => eligibleCourses.filter((c) => !succeededSet.has(c.id)),
    [eligibleCourses, succeededSet],
  );

  const excludedOfflineCount = useMemo(() => {
    if (!assignment) return 0;
    return courses.filter(
      (c) => c.id !== assignment.course_id && (c.source !== 'lms' || !c.moodle_course_id),
    ).length;
  }, [assignment, courses]);

  const sourceValid = Boolean(
    assignment &&
      Number.isInteger(assignment.max_grade) &&
      assignment.max_grade >= 1 &&
      (assignment.allow_file || assignment.allow_onlinetext),
  );

  useEffect(() => {
    setSelectedIds([]);
    setSucceededCourseIds([]);
    setSucceededAssignments([]);
    setErrorMessage(null);
    setPartialInfo(null);
  }, [open, assignment?.id]);

  const cloneMutation = useMutation({
    retry: false,
    mutationFn: (targetCourseIds: number[]) => {
      if (!assignment) {
        throw new Error('Không tìm thấy bài tập gốc.');
      }
      return apiPost<Assignment[]>(`/assignments/${assignment.id}/clone`, {
        target_course_ids: targetCourseIds,
      });
    },
    onSuccess: (created) => {
      const newlySucceededIds = created.map((item) => item.course_id);
      const newlySucceededSet = new Set(newlySucceededIds);
      const mergedAssignments = mergeAssignmentsByCourse(succeededAssignments, created);
      const mergedIds = mergeUniqueIds(succeededCourseIds, newlySucceededIds);

      setErrorMessage(null);
      setPartialInfo(null);
      setSucceededCourseIds(mergedIds);
      setSucceededAssignments(mergedAssignments);
      setSelectedIds((prev) => prev.filter((id) => !newlySucceededSet.has(id)));

      for (const item of created) {
        void queryClient.invalidateQueries({ queryKey: queryKeys.courseAssignments(item.course_id) });
      }
      void queryClient.invalidateQueries({ queryKey: queryKeys.courses });
      onCloned?.(mergedAssignments);
    },
    onError: (err) => {
      if (err instanceof ApiClientError) {
        setErrorMessage(`${err.message} (${err.code})`);
        const createdIds = Array.isArray(err.details?.created_course_ids)
          ? err.details.created_course_ids.filter((v): v is number => typeof v === 'number')
          : [];
        const failedId =
          typeof err.details?.failed_course_id === 'number' ? err.details.failed_course_id : null;

        if (createdIds.length > 0 || failedId !== null) {
          const createdSet = new Set(createdIds);
          const mergedSucceeded = mergeUniqueIds(succeededCourseIds, createdIds);
          setSucceededCourseIds(mergedSucceeded);
          // H01: remove already-created courses so retry only sends failed/unprocessed courses.
          setSelectedIds((prev) => prev.filter((id) => !createdSet.has(id)));
          setPartialInfo({ createdCourseIds: mergedSucceeded, failedCourseId: failedId });
          for (const id of createdIds) {
            void queryClient.invalidateQueries({ queryKey: queryKeys.courseAssignments(id) });
          }
          if (createdIds.length > 0) {
            void queryClient.invalidateQueries({ queryKey: queryKeys.courses });
          }
        } else {
          setPartialInfo(
            succeededCourseIds.length > 0
              ? { createdCourseIds: succeededCourseIds, failedCourseId: null }
              : null,
          );
        }
      } else if (err instanceof Error) {
        setErrorMessage(err.message);
        setPartialInfo(null);
      } else {
        setErrorMessage('Nhân bản bài tập thất bại.');
        setPartialInfo(null);
      }
    },
  });

  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !cloneMutation.isPending) {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [open, cloneMutation.isPending, onClose]);

  if (!open || !assignment) return null;

  const pendingSelectedIds = Array.from(new Set(selectedIds)).filter(
    (id) => !succeededSet.has(id),
  );
  const canClone =
    sourceValid && sessionEnabled && pendingSelectedIds.length > 0 && !cloneMutation.isPending;

  const handleClose = () => {
    if (cloneMutation.isPending) return;
    onClose();
  };

  const toggleCourse = (id: number) => {
    if (cloneMutation.isPending || succeededSet.has(id)) return;
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    );
  };

  const formatCourseLabel = (id: number) => {
    const c = courseById.get(id);
    return c ? `${c.shortname} (${c.fullname})` : `ID #${id}`;
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!sourceValid || !sessionEnabled || cloneMutation.isPending) return;
    // Re-filter right before POST to guarantee already-succeeded courses are never resent.
    const targetIds = Array.from(new Set(selectedIds)).filter((id) => !succeededSet.has(id));
    if (targetIds.length === 0) return;
    setErrorMessage(null);
    cloneMutation.mutate(targetIds);
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="clone-assignment-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) handleClose();
      }}
    >
      <div className="flex max-h-[90vh] w-full max-w-xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xl">
        <div className="flex items-start justify-between border-b border-slate-200 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-utb-50 text-utb-700">
              <Copy className="h-5 w-5" />
            </div>
            <div>
              <h2 id="clone-assignment-title" className="text-base font-bold text-slate-900">
                Nhân bản bài tập sang nhiều lớp LMS
              </h2>
              <p className="truncate text-xs text-slate-500">Bài gốc: {assignment.title}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={handleClose}
            disabled={cloneMutation.isPending}
            aria-label="Đóng hộp thoại"
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 disabled:opacity-40"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 overflow-y-auto p-6">
          <div className="rounded-xl border border-utb-100 bg-utb-50/70 p-3 text-xs leading-relaxed text-utb-900">
            Hệ thống sẽ tạo bài tập mới trên từng lớp LMS được chọn với cùng đề bài, hạn nộp, hình
            thức nộp và thang điểm (<code>/{assignment.max_grade}</code>). Rubric được quản lý riêng
            theo từng bài tập.
          </div>

          {!sourceValid && (
            <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>
                Bài gốc không hợp lệ để nhân bản lên Moodle: cần thang điểm nguyên dương (≥ 1) và ít
                nhất 1 hình thức nộp (<code>file</code> hoặc <code>onlinetext</code>).
              </span>
            </div>
          )}

          {!sessionEnabled && (
            <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>
                Cần kết nối Web Session (<code>MoodleSession</code>) tại{' '}
                <Link
                  to="/settings"
                  onClick={handleClose}
                  className="font-semibold underline hover:text-amber-900"
                >
                  Cấu hình LMS &amp; AI
                </Link>{' '}
                để nhân bản bài tập lên Moodle.
              </span>
            </div>
          )}

          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <p className="text-sm font-medium text-slate-700">
                Chọn học phần LMS đích ({pendingSelectedIds.length}/{selectableCourses.length} còn
                lại)
              </p>
              {selectableCourses.length > 0 && (
                <div className="flex items-center gap-2 text-xs font-medium">
                  <button
                    type="button"
                    disabled={cloneMutation.isPending}
                    onClick={() => setSelectedIds(selectableCourses.map((c) => c.id))}
                    className="text-utb-700 hover:underline disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    Chọn tất cả
                  </button>
                  <span className="text-slate-300">|</span>
                  <button
                    type="button"
                    disabled={cloneMutation.isPending}
                    onClick={() => setSelectedIds([])}
                    className="text-slate-500 hover:underline disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    Bỏ chọn
                  </button>
                </div>
              )}
            </div>

            {eligibleCourses.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-4 text-center text-sm text-slate-500">
                Không có học phần LMS nào khác để nhân bản. Hãy đồng bộ thêm khóa học tại{' '}
                <Link
                  to="/courses"
                  onClick={handleClose}
                  className="font-semibold text-utb-700 hover:underline"
                >
                  Học phần LMS
                </Link>
                .
              </div>
            ) : (
              <ul className="max-h-60 divide-y divide-slate-100 overflow-y-auto rounded-xl border border-slate-200">
                {eligibleCourses.map((course) => {
                  const isSucceeded = succeededSet.has(course.id);
                  const checked = !isSucceeded && pendingSelectedIds.includes(course.id);
                  const disabled = isSucceeded || cloneMutation.isPending;
                  return (
                    <li key={course.id}>
                      <label
                        className={[
                          'flex items-start gap-3 px-4 py-3',
                          isSucceeded
                            ? 'bg-emerald-50/60 opacity-80'
                            : disabled
                              ? 'cursor-not-allowed opacity-60'
                              : 'cursor-pointer hover:bg-slate-50',
                        ].join(' ')}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={disabled}
                          data-course-id={course.id}
                          onChange={() => toggleCourse(course.id)}
                          className="mt-0.5 h-4 w-4 rounded border-slate-300 text-utb-600 focus:ring-utb-500 disabled:cursor-not-allowed"
                        />
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2">
                            <p className="truncate text-sm font-semibold text-slate-900">
                              {course.shortname}
                            </p>
                            {isSucceeded && (
                              <span className="shrink-0 rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                                Đã tạo
                              </span>
                            )}
                          </div>
                          <p className="truncate text-xs text-slate-600">{course.fullname}</p>
                          {course.semester && (
                            <p className="text-[11px] text-slate-400">{course.semester}</p>
                          )}
                        </div>
                      </label>
                    </li>
                  );
                })}
              </ul>
            )}

            {excludedOfflineCount > 0 && (
              <p className="text-xs text-slate-500">
                Đã ẩn {excludedOfflineCount} học phần offline (chưa liên kết Moodle).
              </p>
            )}
          </div>

          {errorMessage && (
            <div className="space-y-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
              <div className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{errorMessage}</span>
              </div>
              {partialInfo && (
                <div className="space-y-1 rounded-lg bg-white/80 p-2.5 text-xs text-slate-700">
                  {partialInfo.createdCourseIds.length > 0 && (
                    <p>
                      <strong className="text-emerald-700">Đã tạo thành công (đã khóa):</strong>{' '}
                      {partialInfo.createdCourseIds.map(formatCourseLabel).join(', ')}
                    </p>
                  )}
                  {partialInfo.failedCourseId !== null && (
                    <p>
                      <strong className="text-rose-700">Thất bại tại:</strong>{' '}
                      {formatCourseLabel(partialInfo.failedCourseId)}
                    </p>
                  )}
                </div>
              )}
            </div>
          )}

          {succeededCourseIds.length > 0 && !partialInfo && (
            <div className="space-y-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">
              <div className="flex items-center gap-2 font-semibold">
                <CheckCircle2 className="h-4 w-4 shrink-0" />
                <span>Đã nhân bản thành công sang {succeededCourseIds.length} lớp!</span>
              </div>
              <ul className="space-y-1 text-xs">
                {succeededCourseIds.map((courseId) => {
                  const createdItem = succeededAssignments.find((a) => a.course_id === courseId);
                  return (
                    <li key={courseId}>
                      • <strong>{formatCourseLabel(courseId)}</strong>
                      {createdItem?.moodle_cmid ? ` — cmid #${createdItem.moodle_cmid}` : ''}
                    </li>
                  );
                })}
              </ul>
            </div>
          )}

          <div className="flex items-center justify-end gap-2 border-t border-slate-100 pt-4">
            <button
              type="button"
              onClick={handleClose}
              disabled={cloneMutation.isPending}
              className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              {selectableCourses.length === 0 && succeededCourseIds.length > 0 ? 'Đóng' : 'Hủy'}
            </button>
            {selectableCourses.length > 0 && (
              <button
                type="submit"
                disabled={!canClone}
                className="inline-flex items-center gap-2 rounded-lg bg-utb-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-utb-700 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {cloneMutation.isPending && <Loader2 className="h-4 w-4 animate-spin" />}
                <span>
                  {cloneMutation.isPending
                    ? 'Đang nhân bản...'
                    : partialInfo
                      ? `Thử lại ${pendingSelectedIds.length} lớp còn lại`
                      : `Nhân bản sang ${pendingSelectedIds.length} lớp`}
                </span>
              </button>
            )}
          </div>
        </form>
      </div>
    </div>
  );
}
