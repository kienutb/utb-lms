import { Component, lazy, Suspense, type ErrorInfo, type ReactNode } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import { AlertTriangle, RotateCw } from 'lucide-react';
import { Layout } from '@/components/Layout';

const DashboardPage = lazy(() => import('@/pages/DashboardPage'));
const SettingsPage = lazy(() => import('@/pages/SettingsPage'));
const CoursesPage = lazy(() => import('@/pages/CoursesPage'));
const CourseDetailPage = lazy(() => import('@/pages/CourseDetailPage'));
const AssignmentsPage = lazy(() => import('@/pages/AssignmentsPage'));
const GradingWorkbenchPage = lazy(() => import('@/pages/GradingWorkbenchPage'));
const PhotoEssaysPage = lazy(() => import('@/pages/PhotoEssaysPage'));
const MobileUploadPage = lazy(() => import('@/pages/MobileUploadPage'));
const GradebookPage = lazy(() => import('@/pages/GradebookPage'));

interface ErrorBoundaryState {
  hasError: boolean;
  message: string | null;
}

/**
 * L03: Catch lazy-loaded route chunk errors and runtime render errors cleanly.
 */
class ChunkErrorBoundary extends Component<{ children: ReactNode }, ErrorBoundaryState> {
  state: ErrorBoundaryState = { hasError: false, message: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return {
      hasError: true,
      message: error.message || 'Không thể tải module giao diện.',
    };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo) {
    // Error is already surfaced in the fallback UI without leaking sensitive details.
  }

  private handleReload = () => {
    window.location.reload();
  };

  render() {
    if (this.state.hasError) {
      return (
        <main className="flex min-h-screen items-center justify-center bg-slate-50 p-6">
          <div className="w-full max-w-md rounded-2xl border border-rose-200 bg-white p-6 text-center shadow-sm">
            <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-full bg-rose-50 text-rose-600">
              <AlertTriangle className="h-6 w-6" />
            </div>
            <h1 className="text-lg font-bold text-slate-900">Không thể tải trang</h1>
            <p className="mt-2 text-sm text-slate-600">
              Đã xảy ra lỗi khi tải module giao diện (có thể do mất kết nối tạm thời hoặc ứng dụng
              vừa được cập nhật).
            </p>
            {this.state.message && (
              <p className="mt-3 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-500">
                {this.state.message}
              </p>
            )}
            <button
              type="button"
              onClick={this.handleReload}
              className="mt-5 inline-flex items-center gap-2 rounded-lg bg-utb-600 px-4 py-2 text-sm font-semibold text-white hover:bg-utb-700"
            >
              <RotateCw className="h-4 w-4" />
              <span>Tải lại trang</span>
            </button>
          </div>
        </main>
      );
    }
    return this.props.children;
  }
}

function PageLoader() {
  return (
    <div className="flex min-h-[240px] items-center justify-center">
      <div className="flex items-center gap-3 text-sm text-slate-500">
        <span className="h-4 w-4 animate-spin rounded-full border-2 border-utb-600 border-t-transparent" />
        <span>Đang tải màn hình...</span>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <ChunkErrorBoundary>
      <Suspense fallback={<PageLoader />}>
        <Routes>
          {/* Full-screen mobile camera upload route (no desktop sidebar) */}
          <Route path="/mobile-upload/:token" element={<MobileUploadPage />} />

          {/* Main lecturer desktop layout */}
          <Route element={<Layout />}>
            <Route index element={<DashboardPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/courses" element={<CoursesPage />} />
            <Route path="/courses/:id" element={<CourseDetailPage />} />
            <Route path="/courses/:id/assignments" element={<AssignmentsPage />} />
            <Route path="/courses/:id/gradebook" element={<GradebookPage />} />
            <Route path="/assignments" element={<AssignmentsPage />} />
            <Route path="/assignments/:id/grade" element={<GradingWorkbenchPage />} />
            <Route path="/photo-essays" element={<PhotoEssaysPage />} />
            <Route path="/gradebook" element={<GradebookPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </Suspense>
    </ChunkErrorBoundary>
  );
}
