import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useQueries, useQuery } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowRight,
  BookOpen,
  Camera,
  CheckCircle2,
  ClipboardList,
  Clock,
  FolderInput,
  Settings,
  Sparkles,
  Table2,
  Users,
} from 'lucide-react';
import { apiGet } from '@/api/client';
import { isLmsConnected, queryKeys, useHealthQuery, useLmsStatusQuery } from '@/api/queries';
import { OfflineImportModal } from '@/components/OfflineImportModal';
import type { Assignment, Course } from '@/types/api';

export default function DashboardPage() {
  const [importOpen, setImportOpen] = useState(false);
  const healthQuery = useHealthQuery();
  const lmsStatusQuery = useLmsStatusQuery();
  const coursesQuery = useQuery({
    queryKey: queryKeys.courses,
    queryFn: () => apiGet<Course[]>('/lms/courses'),
    retry: 0,
  });

  const courses = coursesQuery.data ?? [];

  // M04: Aggregate pending-review and approved counts from per-course assignments.
  const assignmentQueries = useQueries({
    queries: courses.map((course) => ({
      queryKey: queryKeys.courseAssignments(course.id),
      queryFn: () => apiGet<Assignment[]>(`/courses/${course.id}/assignments`),
      retry: 0,
      enabled: coursesQuery.isSuccess,
    })),
  });

  const totalStudents = courses.reduce((sum, c) => sum + (c.student_count ?? 0), 0);
  const totalAssignments = courses.reduce((sum, c) => sum + (c.assignment_count ?? 0), 0);

  const statsLoading =
    coursesQuery.isLoading || assignmentQueries.some((query) => query.isLoading);
  const statsError = coursesQuery.isError || assignmentQueries.some((query) => query.isError);

  const aggregated = assignmentQueries.reduce(
    (acc, query) => {
      for (const assign of query.data ?? []) {
        const st = assign.submission_stats;
        if (!st) {
          acc.missingStats += 1;
          continue;
        }
        acc.withStats += 1;
        // Pending grading/review assumes `approved` and `synced` are disjoint GradeStatus values.
        const unapproved = Math.max(0, st.submitted - st.approved - st.synced);
        acc.pending += unapproved;
        acc.approved += st.approved;
        acc.synced += st.synced;
      }
      return acc;
    },
    { pending: 0, approved: 0, synced: 0, missingStats: 0, withStats: 0 },
  );

  const backendOnline = healthQuery.isSuccess;
  const lmsConnected = isLmsConnected(lmsStatusQuery.data);
  const geminiConfigured = healthQuery.data?.ai.has_gemini_api_key ?? false;
  const openaiConfigured = healthQuery.data?.ai.has_openai_api_key ?? false;

  const metricDisplay = (val: number) => {
    if (statsLoading) return '…';
    if (statsError) return '—';
    if (aggregated.missingStats > 0 && aggregated.withStats === 0) return '—';
    if (aggregated.missingStats > 0) return `${val}+`;
    return val;
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Tổng quan UTB-LMS Assistant</h1>
          <p className="mt-1 text-sm text-slate-600">
            Trợ lý ra bài tập, chấm bài LMS và chấm tự luận qua ảnh chụp cho Tây Bắc LMS (
            <code>lms.utb.edu.vn</code>).
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setImportOpen(true)}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            <FolderInput className="h-4 w-4 text-utb-600" />
            <span>Import Offline</span>
          </button>
          <Link
            to="/settings"
            className="inline-flex items-center gap-2 rounded-lg bg-utb-600 px-3.5 py-2 text-sm font-semibold text-white shadow-sm hover:bg-utb-700"
          >
            <Settings className="h-4 w-4" />
            <span>Cấu hình LMS &amp; AI</span>
          </Link>
        </div>
      </div>

      {!backendOnline && !healthQuery.isLoading && (
        <div className="flex items-start gap-3 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
          <div className="space-y-1">
            <p className="font-semibold">Backend chưa chạy trên cổng loopback 8000</p>
            <p className="text-xs leading-relaxed text-amber-800">
              Khởi động đồng thời Backend và Frontend bằng lệnh{' '}
              <code className="rounded bg-amber-100 px-1.5 py-0.5 font-mono">
                .\scripts\dev.ps1
              </code>{' '}
              tại thư mục gốc dự án để đồng bộ LMS, import offline và chấm bài bằng AI.
            </p>
          </div>
        </div>
      )}

      {/* KPI cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
        <KpiCard
          label="Học phần"
          value={coursesQuery.isLoading ? '…' : coursesQuery.isError ? '—' : courses.length}
          hint={
            coursesQuery.isError
              ? 'Lỗi tải'
              : coursesQuery.isLoading
                ? 'Đang tải…'
                : `${courses.filter((c) => c.source === 'lms').length} LMS · ${courses.filter((c) => c.source === 'offline').length} offline`
          }
          icon={BookOpen}
          accent="blue"
        />
        <KpiCard
          label="Sinh viên"
          value={coursesQuery.isLoading ? '…' : coursesQuery.isError ? '—' : totalStudents}
          hint={coursesQuery.isError ? 'Lỗi tải' : 'Chuẩn userid / MSSV'}
          icon={Users}
          accent="emerald"
        />
        <KpiCard
          label="Bài tập"
          value={coursesQuery.isLoading ? '…' : coursesQuery.isError ? '—' : totalAssignments}
          hint={coursesQuery.isError ? 'Lỗi tải' : 'File & onlinetext'}
          icon={ClipboardList}
          accent="indigo"
        />
        <KpiCard
          label="Bài chờ chấm"
          value={metricDisplay(aggregated.pending)}
          hint={
            statsLoading
              ? 'Đang tải…'
              : statsError
                ? 'Lỗi tải tiến độ'
                : aggregated.missingStats > 0
                  ? `Thiếu thống kê ở ${aggregated.missingStats} bài`
                  : aggregated.pending === 0
                    ? 'Không có bài chờ'
                    : 'Cần chấm / duyệt'
          }
          icon={Clock}
          accent="amber"
        />
        <KpiCard
          label="Bài đã duyệt"
          value={metricDisplay(aggregated.approved)}
          hint={
            statsLoading
              ? 'Đang tải…'
              : statsError
                ? 'Lỗi tải tiến độ'
                : aggregated.missingStats > 0
                  ? `Thiếu thống kê ở ${aggregated.missingStats} bài`
                  : `${aggregated.synced} đã đẩy LMS`
          }
          icon={CheckCircle2}
          accent="emerald"
        />
        <KpiCard
          label="LMS & AI"
          value={lmsConnected ? 'Sẵn sàng' : 'Chưa nối LMS'}
          hint={
            geminiConfigured
              ? openaiConfigured
                ? 'Gemini + OpenAI'
                : 'Gemini sẵn sàng'
              : openaiConfigured
                ? 'Chỉ OpenAI'
                : 'Chưa có key'
          }
          icon={Sparkles}
          accent={lmsConnected && geminiConfigured ? 'emerald' : 'amber'}
        />
      </div>

      {/* Quick actions */}
      <section className="space-y-3">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500">
          Lối tắt nghiệp vụ
        </h2>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <QuickActionCard
            to="/courses"
            title="Học phần LMS"
            desc="Đồng bộ lớp, xem danh sách SV & bài nộp."
            icon={BookOpen}
          />
          <QuickActionCard
            to="/assignments"
            title="Ra bài tập & Rubric"
            desc="Tạo/nhân bản bài tập trực tiếp lên LMS."
            icon={ClipboardList}
          />
          <QuickActionCard
            to="/photo-essays"
            title="Chấm tự luận ảnh"
            desc="Upload scan hoặc quét QR chụp từ điện thoại."
            icon={Camera}
          />
          <QuickActionCard
            to="/gradebook"
            title="Bảng điểm UTB"
            desc="Xem trước dry-run, đẩy điểm & xuất Excel 3 sheet."
            icon={Table2}
          />
        </div>
      </section>

      {/* Recent courses */}
      <section className="rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
          <h2 className="text-base font-bold text-slate-900">Học phần gần đây</h2>
          <Link
            to="/courses"
            className="inline-flex items-center gap-1 text-sm font-medium text-utb-700 hover:text-utb-900"
          >
            <span>Xem tất cả</span>
            <ArrowRight className="h-4 w-4" />
          </Link>
        </div>

        {coursesQuery.isLoading ? (
          <div className="p-6 text-sm text-slate-500">Đang tải danh sách học phần...</div>
        ) : coursesQuery.isError ? (
          <div className="flex items-start gap-2 p-6 text-sm text-amber-800">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>Không thể tải danh sách học phần từ backend.</span>
          </div>
        ) : courses.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-3 px-6 py-10 text-center">
            <BookOpen className="h-8 w-8 text-slate-300" />
            <div className="space-y-1">
              <p className="text-sm font-semibold text-slate-700">Chưa có học phần nào</p>
              <p className="text-xs text-slate-500">
                Kết nối Tây Bắc LMS để đồng bộ lớp học phần, hoặc dùng nút Import Offline để nạp
                dữ liệu từ thư mục máy tính.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Link
                to="/settings"
                className="rounded-lg bg-utb-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-utb-700"
              >
                Kết nối LMS ngay
              </Link>
              <button
                type="button"
                onClick={() => setImportOpen(true)}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                Import Offline
              </button>
            </div>
          </div>
        ) : (
          <div className="divide-y divide-slate-100">
            {courses.slice(0, 6).map((course) => (
              <Link
                key={course.id}
                to={`/courses/${course.id}`}
                className="flex flex-wrap items-center justify-between gap-3 px-6 py-4 transition hover:bg-slate-50"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="truncate text-sm font-bold text-slate-900">
                      {course.fullname}
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                        course.source === 'lms'
                          ? 'bg-utb-50 text-utb-700'
                          : 'bg-slate-100 text-slate-600'
                      }`}
                    >
                      {course.source === 'lms' ? 'LMS' : 'Offline'}
                    </span>
                  </div>
                  <p className="mt-0.5 text-xs text-slate-500">
                    {course.shortname}
                    {course.semester ? ` · ${course.semester}` : ''}
                  </p>
                </div>
                <div className="flex items-center gap-4 text-xs text-slate-600">
                  <span>{course.student_count ?? 0} SV</span>
                  <span>{course.assignment_count ?? 0} bài tập</span>
                  <ArrowRight className="h-4 w-4 text-slate-400" />
                </div>
              </Link>
            ))}
          </div>
        )}
      </section>

      <OfflineImportModal open={importOpen} onClose={() => setImportOpen(false)} />
    </div>
  );
}

interface KpiCardProps {
  label: string;
  value: number | string;
  hint: string;
  icon: typeof BookOpen;
  accent: 'blue' | 'emerald' | 'indigo' | 'amber';
}

function KpiCard({ label, value, hint, icon: Icon, accent }: KpiCardProps) {
  const accentMap: Record<KpiCardProps['accent'], string> = {
    blue: 'bg-utb-50 text-utb-700',
    emerald: 'bg-emerald-50 text-emerald-700',
    indigo: 'bg-indigo-50 text-indigo-700',
    amber: 'bg-amber-50 text-amber-700',
  };

  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-xs font-medium text-slate-500">{label}</p>
          <p className="mt-1.5 text-xl font-bold text-slate-900">{value}</p>
          <p className="mt-1 truncate text-[11px] text-slate-500">{hint}</p>
        </div>
        <div
          className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${accentMap[accent]}`}
        >
          <Icon className="h-4 w-4" />
        </div>
      </div>
    </div>
  );
}

interface QuickActionCardProps {
  to: string;
  title: string;
  desc: string;
  icon: typeof BookOpen;
}

function QuickActionCard({ to, title, desc, icon: Icon }: QuickActionCardProps) {
  return (
    <Link
      to={to}
      className="group rounded-2xl border border-slate-200 bg-white p-5 shadow-sm transition hover:border-utb-300 hover:shadow-md"
    >
      <div className="mb-3 flex h-9 w-9 items-center justify-center rounded-xl bg-slate-100 text-slate-700 transition group-hover:bg-utb-600 group-hover:text-white">
        <Icon className="h-4 w-4" />
      </div>
      <p className="text-sm font-bold text-slate-900">{title}</p>
      <p className="mt-1 text-xs leading-relaxed text-slate-500">{desc}</p>
    </Link>
  );
}
