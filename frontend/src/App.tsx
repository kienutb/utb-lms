import { lazy, Suspense } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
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
  );
}
