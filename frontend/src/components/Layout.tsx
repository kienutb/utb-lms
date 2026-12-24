import { useState } from 'react';
import { NavLink, Outlet } from 'react-router-dom';
import {
  BookOpen,
  Camera,
  ClipboardList,
  GraduationCap,
  LayoutDashboard,
  Menu,
  Settings,
  Sparkles,
  Table2,
  X,
} from 'lucide-react';
import { isLmsConnected, useHealthQuery, useLmsStatusQuery } from '@/api/queries';

interface NavItem {
  to: string;
  label: string;
  icon: typeof LayoutDashboard;
  end?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { to: '/', label: 'Tổng quan', icon: LayoutDashboard, end: true },
  { to: '/courses', label: 'Học phần LMS', icon: BookOpen },
  { to: '/assignments', label: 'Ra bài tập & Rubric', icon: ClipboardList },
  { to: '/photo-essays', label: 'Chấm tự luận ảnh', icon: Camera },
  { to: '/gradebook', label: 'Bảng điểm UTB', icon: Table2 },
  { to: '/settings', label: 'Cấu hình LMS & AI', icon: Settings },
];

export function Layout() {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const healthQuery = useHealthQuery();
  const lmsQuery = useLmsStatusQuery();

  const backendOnline = healthQuery.isSuccess;
  const geminiReady = healthQuery.data?.ai.has_gemini_api_key ?? false;
  const openaiReady = healthQuery.data?.ai.has_openai_api_key ?? false;
  const lmsConnected = isLmsConnected(lmsQuery.data);

  const renderSidebarContent = () => (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-3 border-b border-slate-200 px-5 py-4">
        <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-utb-600 text-white shadow-sm">
          <GraduationCap className="h-5 w-5" />
        </div>
        <div className="min-w-0">
          <p className="truncate text-sm font-bold text-slate-900">UTB-LMS Assistant</p>
          <p className="truncate text-xs text-slate-500">lms.utb.edu.vn</p>
        </div>
      </div>

      <nav className="flex-1 space-y-1 p-3">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              onClick={() => setSidebarOpen(false)}
              className={({ isActive }) =>
                [
                  'flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors',
                  isActive
                    ? 'bg-utb-50 text-utb-700'
                    : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900',
                ].join(' ')
              }
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span className="truncate">{item.label}</span>
            </NavLink>
          );
        })}
      </nav>

      <div className="border-t border-slate-200 p-4 text-xs text-slate-500">
        <div className="mb-2 flex items-center gap-1.5 font-medium text-slate-700">
          <Sparkles className="h-3.5 w-3.5 text-utb-600" />
          <span>Ưu tiên AI: Gemini → OpenAI</span>
        </div>
        <p className="leading-relaxed">
          Nguyên tắc Human-in-the-loop: điểm AI luôn ở trạng thái nháp cho tới khi giảng viên duyệt.
        </p>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-slate-50">
      {/* Desktop sidebar */}
      <aside className="hidden w-64 shrink-0 border-r border-slate-200 bg-white lg:block">
        <div className="sticky top-0 h-screen">{renderSidebarContent()}</div>
      </aside>

      {/* Mobile sidebar drawer */}
      {sidebarOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-900/40"
            onClick={() => setSidebarOpen(false)}
            aria-hidden="true"
          />
          <aside className="relative z-10 flex w-72 max-w-[85vw] flex-col bg-white shadow-xl">
            <button
              type="button"
              onClick={() => setSidebarOpen(false)}
              aria-label="Đóng menu"
              className="absolute right-3 top-3 rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
            >
              <X className="h-5 w-5" />
            </button>
            {renderSidebarContent()}
          </aside>
        </div>
      )}

      {/* Main area */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-4 border-b border-slate-200 bg-white/95 px-4 backdrop-blur sm:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setSidebarOpen(true)}
              aria-label="Mở menu"
              className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 lg:hidden"
            >
              <Menu className="h-5 w-5" />
            </button>
            <span className="text-sm font-semibold text-slate-800 sm:hidden">
              UTB-LMS Assistant
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs font-medium">
            <StatusPill
              label={backendOnline ? 'Backend Online' : 'Backend Offline'}
              tone={backendOnline ? 'green' : 'slate'}
            />
            <StatusPill
              label={lmsConnected ? 'LMS Đã kết nối' : 'LMS Chưa kết nối'}
              tone={lmsConnected ? 'blue' : 'amber'}
            />
            <StatusPill
              label={
                geminiReady
                  ? openaiReady
                    ? 'AI: Gemini + OpenAI'
                    : 'AI: Gemini sẵn sàng'
                  : openaiReady
                    ? 'AI: Chỉ OpenAI'
                    : 'AI: Chưa cấu hình'
              }
              tone={geminiReady ? 'green' : openaiReady ? 'amber' : 'slate'}
            />
          </div>
        </header>

        <main className="mx-auto w-full max-w-7xl flex-1 p-4 sm:p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}

interface StatusPillProps {
  label: string;
  tone: 'green' | 'blue' | 'amber' | 'slate';
}

function StatusPill({ label, tone }: StatusPillProps) {
  const toneClasses: Record<StatusPillProps['tone'], string> = {
    green: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
    blue: 'bg-utb-50 text-utb-700 ring-utb-100',
    amber: 'bg-amber-50 text-amber-700 ring-amber-200',
    slate: 'bg-slate-100 text-slate-600 ring-slate-200',
  };

  const dotClasses: Record<StatusPillProps['tone'], string> = {
    green: 'bg-emerald-500',
    blue: 'bg-utb-500',
    amber: 'bg-amber-500',
    slate: 'bg-slate-400',
  };

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 ring-1 ring-inset ${toneClasses[tone]}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${dotClasses[tone]}`} />
      <span>{label}</span>
    </span>
  );
}
