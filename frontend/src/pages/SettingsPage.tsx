import { PageStub } from '@/components/PageStub';

export default function SettingsPage() {
  return (
    <PageStub
      title="Cấu hình LMS & AI Providers"
      description="Kết nối Tây Bắc LMS (REST Token / Cookie MoodleSession / tài khoản) và quản lý API Key Gemini (primary) + OpenAI (fallback) cùng bước làm tròn điểm mặc định."
      taskId="T07"
      routeHint="/settings"
      endpoints={[
        'GET /api/v1/settings/ai',
        'PUT /api/v1/settings/ai',
        'POST /api/v1/settings/ai/test',
        'POST /api/v1/lms/connect',
        'GET /api/v1/lms/status',
      ]}
    />
  );
}
