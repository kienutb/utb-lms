import { useState, type FormEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, CheckCircle2, FolderInput, Loader2, X } from 'lucide-react';
import { ApiClientError, apiPost } from '@/api/client';
import { queryKeys } from '@/api/queries';

interface OfflineImportResponse {
  course_id?: number;
  course_name?: string;
  students_imported?: number;
  assignments_imported?: number;
  submissions_imported?: number;
  file_submissions?: number;
  onlinetext_submissions?: number;
  unmatched_warnings?: string[];
}

interface OfflineImportModalProps {
  open: boolean;
  onClose: () => void;
  onImported?: (result: OfflineImportResponse) => void;
}

export function OfflineImportModal({ open, onClose, onImported }: OfflineImportModalProps) {
  const queryClient = useQueryClient();
  const [localDir, setLocalDir] = useState('');
  const [courseShortname, setCourseShortname] = useState('');
  const [courseFullname, setCourseFullname] = useState('');
  const [semester, setSemester] = useState('');
  const [result, setResult] = useState<OfflineImportResponse | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const importMutation = useMutation({
    mutationFn: () =>
      apiPost<OfflineImportResponse>('/lms/import-offline', {
        local_dir: localDir.trim(),
        course_shortname: courseShortname.trim() || undefined,
        course_fullname: courseFullname.trim() || undefined,
        semester: semester.trim() || undefined,
      }),
    onSuccess: (data) => {
      setErrorMessage(null);
      setResult(data);
      void queryClient.invalidateQueries({ queryKey: queryKeys.courses });
      onImported?.(data);
    },
    onError: (err) => {
      setResult(null);
      if (err instanceof ApiClientError) {
        setErrorMessage(`${err.message} (${err.code})`);
      } else {
        setErrorMessage('Không thể import thư mục học phần offline.');
      }
    },
  });

  if (!open) return null;

  const handleClose = () => {
    if (importMutation.isPending) return;
    setErrorMessage(null);
    setResult(null);
    onClose();
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!localDir.trim()) {
      setErrorMessage('Vui lòng nhập đường dẫn thư mục học phần trên máy.');
      return;
    }
    setErrorMessage(null);
    importMutation.mutate();
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="offline-import-title"
    >
      <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white shadow-xl">
        <div className="flex items-start justify-between border-b border-slate-200 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-utb-50 text-utb-700">
              <FolderInput className="h-5 w-5" />
            </div>
            <div>
              <h2 id="offline-import-title" className="text-base font-bold text-slate-900">
                Import thư mục học phần Offline
              </h2>
              <p className="text-xs text-slate-500">
                Hỗ trợ đầy đủ bài nộp tệp (<code>file</code>) và văn bản trực tuyến (
                <code>onlinetext</code>)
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

        <form onSubmit={handleSubmit} className="space-y-4 p-6">
          <div className="rounded-xl border border-utb-100 bg-utb-50/70 p-3 text-xs leading-relaxed text-utb-900">
            Thư mục cần chứa tệp danh sách lớp <code>*participants*.xlsx</code> và các tệp{' '}
            <code>.zip</code> hoặc thư mục bài nộp xuất từ Moodle. Dữ liệu gốc sẽ chỉ được đọc,
            không bị chỉnh sửa hay xóa.
          </div>

          <div className="space-y-1.5">
            <label htmlFor="offline-dir" className="block text-sm font-medium text-slate-700">
              Đường dẫn thư mục học phần <span className="text-rose-500">*</span>
            </label>
            <input
              id="offline-dir"
              type="text"
              value={localDir}
              onChange={(e) => setLocalDir(e.target.value)}
              placeholder="Ví dụ: D:\coding\utb-lms\XLTHS-2522"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 shadow-sm outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
            />
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <label htmlFor="course-shortname" className="block text-sm font-medium text-slate-700">
                Mã học phần (tùy chọn)
              </label>
              <input
                id="course-shortname"
                type="text"
                value={courseShortname}
                onChange={(e) => setCourseShortname(e.target.value)}
                placeholder="VD: 252_ICT0078_02"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="course-semester" className="block text-sm font-medium text-slate-700">
                Học kỳ (tùy chọn)
              </label>
              <input
                id="course-semester"
                type="text"
                value={semester}
                onChange={(e) => setSemester(e.target.value)}
                placeholder="VD: Học kỳ 2 năm học 2025-2026"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="course-fullname" className="block text-sm font-medium text-slate-700">
              Tên học phần đầy đủ (tùy chọn)
            </label>
            <input
              id="course-fullname"
              type="text"
              value={courseFullname}
              onChange={(e) => setCourseFullname(e.target.value)}
              placeholder="VD: Xử lý tín hiệu số - K64 CNTT"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
            />
          </div>

          {errorMessage && (
            <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{errorMessage}</span>
            </div>
          )}

          {result && (
            <div className="space-y-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">
              <div className="flex items-center gap-2 font-semibold">
                <CheckCircle2 className="h-4 w-4 shrink-0" />
                <span>Import hoàn tất{result.course_name ? `: ${result.course_name}` : ''}</span>
              </div>
              <div className="grid grid-cols-3 gap-2 text-xs">
                <div className="rounded-lg bg-white/80 px-2.5 py-1.5">
                  <p className="text-slate-500">Sinh viên</p>
                  <p className="font-bold text-slate-900">{result.students_imported ?? '—'}</p>
                </div>
                <div className="rounded-lg bg-white/80 px-2.5 py-1.5">
                  <p className="text-slate-500">Bài tập</p>
                  <p className="font-bold text-slate-900">{result.assignments_imported ?? '—'}</p>
                </div>
                <div className="rounded-lg bg-white/80 px-2.5 py-1.5">
                  <p className="text-slate-500">Bài nộp</p>
                  <p className="font-bold text-slate-900">{result.submissions_imported ?? '—'}</p>
                </div>
              </div>
              {(result.file_submissions !== undefined ||
                result.onlinetext_submissions !== undefined) && (
                <p className="text-xs text-emerald-700">
                  Chi tiết: {result.file_submissions ?? 0} bài tệp ·{' '}
                  {result.onlinetext_submissions ?? 0} bài văn bản trực tuyến.
                </p>
              )}
              {result.unmatched_warnings && result.unmatched_warnings.length > 0 && (
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-800">
                  <p className="mb-1 font-semibold">
                    Cảnh báo chưa khớp tự động ({result.unmatched_warnings.length}):
                  </p>
                  <ul className="max-h-28 list-inside list-disc space-y-0.5 overflow-y-auto">
                    {result.unmatched_warnings.map((w, idx) => (
                      <li key={`${idx}-${w}`}>{w}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}

          <div className="flex items-center justify-end gap-2 border-t border-slate-100 pt-4">
            <button
              type="button"
              onClick={handleClose}
              disabled={importMutation.isPending}
              className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              Đóng
            </button>
            <button
              type="submit"
              disabled={importMutation.isPending}
              className="inline-flex items-center gap-2 rounded-lg bg-utb-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-utb-700 disabled:opacity-60"
            >
              {importMutation.isPending && <Loader2 className="h-4 w-4 animate-spin" />}
              <span>{importMutation.isPending ? 'Đang import...' : 'Bắt đầu Import'}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
