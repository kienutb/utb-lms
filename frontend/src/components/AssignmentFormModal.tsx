import { useEffect, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, FilePlus2, Loader2, X } from 'lucide-react';
import { ApiClientError, apiPost } from '@/api/client';
import { queryKeys } from '@/api/queries';
import type { Assignment, AssignmentCategory, Course } from '@/types/api';

interface AssignmentFormModalProps {
  open: boolean;
  course: Course | null;
  sessionEnabled: boolean;
  onClose: () => void;
  onCreated?: (assignment: Assignment) => void;
}

const CATEGORY_OPTIONS: Array<{ value: AssignmentCategory; label: string }> = [
  { value: 'homework', label: 'Bài tập' },
  { value: 'group', label: 'Bài tập nhóm' },
  { value: 'midterm', label: 'Giữa kỳ' },
  { value: 'attendance', label: 'Chuyên cần' },
  { value: 'essay_photo', label: 'Tự luận ảnh' },
];

interface CreateAssignmentPayload {
  title: string;
  description_html: string | null;
  section_number: number;
  max_grade: number;
  category: AssignmentCategory;
  allow_file: boolean;
  allow_onlinetext: boolean;
  open_at: string | null;
  due_at: string | null;
  cutoff_at: string | null;
}

function toIsoOrNull(localValue: string): string | null {
  const trimmed = localValue.trim();
  if (!trimmed) return null;
  const parsed = new Date(trimmed);
  if (Number.isNaN(parsed.getTime())) return null;
  return parsed.toISOString();
}

export function AssignmentFormModal({
  open,
  course,
  sessionEnabled,
  onClose,
  onCreated,
}: AssignmentFormModalProps) {
  const queryClient = useQueryClient();
  const [title, setTitle] = useState('');
  const [descriptionHtml, setDescriptionHtml] = useState('');
  const [sectionNumber, setSectionNumber] = useState('0');
  const [maxGrade, setMaxGrade] = useState('10');
  const [category, setCategory] = useState<AssignmentCategory>('homework');
  const [allowFile, setAllowFile] = useState(true);
  const [allowOnlinetext, setAllowOnlinetext] = useState(false);
  const [openAt, setOpenAt] = useState('');
  const [dueAt, setDueAt] = useState('');
  const [cutoffAt, setCutoffAt] = useState('');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const courseLinked = Boolean(
    course && course.source === 'lms' && course.moodle_course_id && course.moodle_course_id > 0,
  );
  const canPublish = courseLinked && sessionEnabled;

  const resetForm = () => {
    setTitle('');
    setDescriptionHtml('');
    setSectionNumber('0');
    setMaxGrade('10');
    setCategory('homework');
    setAllowFile(true);
    setAllowOnlinetext(false);
    setOpenAt('');
    setDueAt('');
    setCutoffAt('');
    setErrorMessage(null);
  };

  const createMutation = useMutation({
    retry: false,
    mutationFn: (payload: CreateAssignmentPayload) => {
      if (!course) {
        throw new Error('Chưa chọn học phần đích.');
      }
      return apiPost<Assignment>(`/courses/${course.id}/assignments`, payload);
    },
    onSuccess: (created) => {
      // L01: upsert created assignment into cache immediately before selecting it.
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
      void queryClient.invalidateQueries({
        queryKey: queryKeys.courseAssignments(created.course_id),
      });
      void queryClient.invalidateQueries({ queryKey: queryKeys.courses });
      onCreated?.(created);
      resetForm();
      onClose();
    },
    onError: (err) => {
      if (err instanceof ApiClientError) {
        setErrorMessage(`${err.message} (${err.code})`);
      } else if (err instanceof Error) {
        setErrorMessage(err.message);
      } else {
        setErrorMessage('Không thể tạo bài tập trên LMS.');
      }
    },
  });

  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !createMutation.isPending) {
        setErrorMessage(null);
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [open, createMutation.isPending, onClose]);

  if (!open) return null;

  const handleClose = () => {
    if (createMutation.isPending) return;
    setErrorMessage(null);
    onClose();
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!canPublish || !course) return;

    const trimmedTitle = title.trim();
    if (!trimmedTitle) {
      setErrorMessage('Vui lòng nhập tiêu đề bài tập.');
      return;
    }
    if (trimmedTitle.length > 255) {
      setErrorMessage('Tiêu đề bài tập không được vượt quá 255 ký tự.');
      return;
    }

    const sectionRaw = sectionNumber.trim();
    const sectionNum = sectionRaw === '' ? 0 : Number(sectionRaw);
    if (!Number.isInteger(sectionNum) || sectionNum < 0) {
      setErrorMessage('Tuần / Phần (section) phải là số nguyên không âm.');
      return;
    }

    const maxGradeNum = Number(maxGrade.trim());
    if (!maxGrade.trim() || !Number.isInteger(maxGradeNum) || maxGradeNum < 1) {
      setErrorMessage(
        'Thang điểm tối đa phải là số nguyên dương (≥ 1) để tương thích form Moodle.',
      );
      return;
    }

    if (!allowFile && !allowOnlinetext) {
      setErrorMessage('Vui lòng chọn ít nhất một hình thức nộp bài (Tệp hoặc Văn bản trực tuyến).');
      return;
    }

    const openIso = toIsoOrNull(openAt);
    const dueIso = toIsoOrNull(dueAt);
    const cutoffIso = toIsoOrNull(cutoffAt);

    if (openAt.trim() && !openIso) {
      setErrorMessage('Thời gian mở nộp không hợp lệ.');
      return;
    }
    if (dueAt.trim() && !dueIso) {
      setErrorMessage('Hạn nộp không hợp lệ.');
      return;
    }
    if (cutoffAt.trim() && !cutoffIso) {
      setErrorMessage('Hạn khóa nộp (cutoff) không hợp lệ.');
      return;
    }

    const ordered = [openIso, dueIso, cutoffIso].filter((v): v is string => v !== null);
    for (let i = 1; i < ordered.length; i += 1) {
      if (new Date(ordered[i]).getTime() < new Date(ordered[i - 1]).getTime()) {
        setErrorMessage('Thứ tự thời gian phải thỏa mãn: Mở nộp ≤ Hạn nộp ≤ Hạn khóa (cutoff).');
        return;
      }
    }

    setErrorMessage(null);
    createMutation.mutate({
      title: trimmedTitle,
      description_html: descriptionHtml.trim() || null,
      section_number: sectionNum,
      max_grade: maxGradeNum,
      category,
      allow_file: allowFile,
      allow_onlinetext: allowOnlinetext,
      open_at: openIso,
      due_at: dueIso,
      cutoff_at: cutoffIso,
    });
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="create-assignment-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) handleClose();
      }}
    >
      <div className="flex max-h-[92vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xl">
        <div className="flex items-start justify-between border-b border-slate-200 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-utb-50 text-utb-700">
              <FilePlus2 className="h-5 w-5" />
            </div>
            <div>
              <h2 id="create-assignment-title" className="text-base font-bold text-slate-900">
                Tạo bài tập mới lên Tây Bắc LMS
              </h2>
              <p className="text-xs text-slate-500">
                {course
                  ? `Học phần: ${course.shortname} — ${course.fullname}`
                  : 'Chưa chọn học phần đích'}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={handleClose}
            aria-label="Đóng hộp thoại"
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 overflow-y-auto p-6">
          {!courseLinked && (
            <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>
                Chỉ tạo trực tiếp lên LMS cho học phần đã liên kết Moodle (<code>source = lms</code>
                ). Vui lòng chọn học phần LMS khác.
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
                để tạo bài tập mới trên Moodle.
              </span>
            </div>
          )}

          <div className="space-y-1.5">
            <label htmlFor="assign-title" className="block text-sm font-medium text-slate-700">
              Tiêu đề bài tập <span className="text-rose-500">*</span>
            </label>
            <input
              id="assign-title"
              type="text"
              maxLength={255}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Ví dụ: Bài tập chương 2 - Biến đổi Z"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor="assign-desc" className="block text-sm font-medium text-slate-700">
              Đề bài / Hướng dẫn (HTML hoặc văn bản thuần)
            </label>
            <textarea
              id="assign-desc"
              rows={4}
              value={descriptionHtml}
              onChange={(e) => setDescriptionHtml(e.target.value)}
              placeholder="Nhập yêu cầu bài tập, định dạng nộp, lưu ý cho sinh viên..."
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
            />
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label htmlFor="assign-section" className="block text-sm font-medium text-slate-700">
                Tuần / Phần (section)
              </label>
              <input
                id="assign-section"
                type="number"
                min={0}
                step={1}
                value={sectionNumber}
                onChange={(e) => setSectionNumber(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
              />
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="assign-max-grade"
                className="block text-sm font-medium text-slate-700"
              >
                Thang điểm tối đa
              </label>
              <input
                id="assign-max-grade"
                type="number"
                min={1}
                step={1}
                value={maxGrade}
                onChange={(e) => setMaxGrade(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
              />
              <p className="text-[11px] text-slate-500">Số nguyên dương (Moodle point)</p>
            </div>

            <div className="space-y-1.5">
              <label htmlFor="assign-category" className="block text-sm font-medium text-slate-700">
                Nhóm điểm
              </label>
              <select
                id="assign-category"
                value={category}
                onChange={(e) => setCategory(e.target.value as AssignmentCategory)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
              >
                {CATEGORY_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="space-y-2">
            <p className="text-sm font-medium text-slate-700">
              Hình thức nộp bài <span className="text-rose-500">*</span>
            </p>
            <div className="flex flex-wrap gap-4">
              <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-slate-700">
                <input
                  type="checkbox"
                  checked={allowFile}
                  onChange={(e) => setAllowFile(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-300 text-utb-600 focus:ring-utb-500"
                />
                <span>
                  Tải tệp đính kèm (<code>file</code>)
                </span>
              </label>
              <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-slate-700">
                <input
                  type="checkbox"
                  checked={allowOnlinetext}
                  onChange={(e) => setAllowOnlinetext(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-300 text-utb-600 focus:ring-utb-500"
                />
                <span>
                  Văn bản trực tuyến (<code>onlinetext</code>)
                </span>
              </label>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label htmlFor="assign-open-at" className="block text-sm font-medium text-slate-700">
                Mở nộp (tùy chọn)
              </label>
              <input
                id="assign-open-at"
                type="datetime-local"
                value={openAt}
                onChange={(e) => setOpenAt(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="assign-due-at" className="block text-sm font-medium text-slate-700">
                Hạn nộp (tùy chọn)
              </label>
              <input
                id="assign-due-at"
                type="datetime-local"
                value={dueAt}
                onChange={(e) => setDueAt(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
              />
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="assign-cutoff-at"
                className="block text-sm font-medium text-slate-700"
              >
                Hạn khóa nộp (tùy chọn)
              </label>
              <input
                id="assign-cutoff-at"
                type="datetime-local"
                value={cutoffAt}
                onChange={(e) => setCutoffAt(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
              />
            </div>
          </div>

          {errorMessage && (
            <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{errorMessage}</span>
            </div>
          )}

          <div className="flex items-center justify-end gap-2 border-t border-slate-100 pt-4">
            <button
              type="button"
              onClick={handleClose}
              disabled={createMutation.isPending}
              className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              Hủy
            </button>
            <button
              type="submit"
              disabled={!canPublish || createMutation.isPending}
              className="inline-flex items-center gap-2 rounded-lg bg-utb-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-utb-700 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {createMutation.isPending && <Loader2 className="h-4 w-4 animate-spin" />}
              <span>{createMutation.isPending ? 'Đang tạo trên LMS...' : 'Tạo bài tập lên LMS'}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
