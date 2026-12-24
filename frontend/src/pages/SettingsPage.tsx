import { useEffect, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  CheckCircle2,
  FlaskConical,
  KeyRound,
  Link2,
  Loader2,
  Save,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import { ApiClientError, apiGet, apiPost, apiPut } from '@/api/client';
import { isLmsConnected, queryKeys, useLmsStatusQuery } from '@/api/queries';
import type {
  AIProviderName,
  AIQuality,
  AISettings,
  AISettingsUpdateRequest,
  LMSAuthMode,
  LMSConnectRequest,
  LMSConnectionStatus,
  RoundingStep,
} from '@/types/api';

interface AITestResult {
  provider?: string;
  model?: string;
  latency_ms?: number;
  fallback_triggered?: boolean;
  message?: string;
}

const AUTH_MODE_OPTIONS: Array<{ value: LMSAuthMode; label: string; desc: string }> = [
  {
    value: 'rest_token',
    label: 'REST Token',
    desc: 'Đồng bộ khóa học, bài nộp & đẩy điểm nhanh qua Web Services API.',
  },
  {
    value: 'web_session',
    label: 'Web Session (Cookie)',
    desc: 'Bắt buộc để tạo/nhân bản bài tập và dự phòng khi trường tắt REST API.',
  },
  {
    value: 'hybrid',
    label: 'Hybrid (Khuyến nghị)',
    desc: 'Kết hợp cả REST Token và Web Session cho đầy đủ chức năng.',
  },
];

function formatError(err: unknown, fallback: string): string {
  if (err instanceof ApiClientError) {
    return `${err.message} (${err.code})`;
  }
  return fallback;
}

export default function SettingsPage() {
  const queryClient = useQueryClient();
  const lmsStatusQuery = useLmsStatusQuery();
  const aiSettingsQuery = useQuery({
    queryKey: queryKeys.aiSettings,
    queryFn: () => apiGet<AISettings>('/settings/ai'),
    retry: 0,
  });

  // LMS form state
  const [baseUrl, setBaseUrl] = useState('https://lms.utb.edu.vn');
  const [authMode, setAuthMode] = useState<LMSAuthMode>('hybrid');
  const [restToken, setRestToken] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [sessionCookie, setSessionCookie] = useState('');
  const [lmsMessage, setLmsMessage] = useState<{ tone: 'ok' | 'err'; text: string } | null>(null);

  // AI form state
  const [provider, setProvider] = useState<AIProviderName>('auto');
  const [quality, setQuality] = useState<AIQuality>('fast');
  const [geminiApiKey, setGeminiApiKey] = useState('');
  const [openaiApiKey, setOpenaiApiKey] = useState('');
  const [roundingStep, setRoundingStep] = useState<RoundingStep>(0.25);
  const [concurrency, setConcurrency] = useState(3);
  const [aiMessage, setAiMessage] = useState<{ tone: 'ok' | 'err'; text: string } | null>(null);
  const [testResult, setTestResult] = useState<{
    provider: AIProviderName;
    ok: boolean;
    text: string;
  } | null>(null);

  useEffect(() => {
    const data = lmsStatusQuery.data;
    if (data?.base_url) setBaseUrl(data.base_url);
    if (data?.auth_mode) setAuthMode(data.auth_mode);
    if (data?.username) setUsername(data.username);
  }, [lmsStatusQuery.data]);

  useEffect(() => {
    const s = aiSettingsQuery.data;
    if (!s) return;
    setProvider(s.provider);
    setQuality(s.quality);
    setRoundingStep(s.rounding_step);
    setConcurrency(s.concurrency);
  }, [aiSettingsQuery.data]);

  const lmsConnectMutation = useMutation({
    mutationFn: (payload: LMSConnectRequest) => apiPost<LMSConnectionStatus>('/lms/connect', payload),
    onSuccess: (status) => {
      setLmsMessage({
        tone: 'ok',
        text: `Kết nối thành công${status.display_name ? ` với tài khoản ${status.display_name}` : ''}.`,
      });
      setPassword('');
      setRestToken('');
      setSessionCookie('');
      void queryClient.invalidateQueries({ queryKey: queryKeys.lmsStatus });
      void queryClient.invalidateQueries({ queryKey: queryKeys.courses });
    },
    onError: (err) => {
      setLmsMessage({ tone: 'err', text: formatError(err, 'Không thể kết nối Tây Bắc LMS.') });
    },
  });

  const aiSaveMutation = useMutation({
    mutationFn: (payload: AISettingsUpdateRequest) => apiPut<AISettings>('/settings/ai', payload),
    onSuccess: () => {
      setAiMessage({ tone: 'ok', text: 'Đã lưu cấu hình AI an toàn.' });
      setGeminiApiKey('');
      setOpenaiApiKey('');
      void queryClient.invalidateQueries({ queryKey: queryKeys.aiSettings });
      void queryClient.invalidateQueries({ queryKey: queryKeys.health });
    },
    onError: (err) => {
      setAiMessage({ tone: 'err', text: formatError(err, 'Không thể lưu cấu hình AI.') });
    },
  });

  const aiTestMutation = useMutation({
    mutationFn: async (provider: AIProviderName) => {
      const res = await apiPost<AITestResult>('/settings/ai/test', { provider });
      return { provider, res };
    },
    onSuccess: ({ provider, res }) => {
      const detail = [
        res.provider ? `provider: ${res.provider}` : null,
        res.model ? `model: ${res.model}` : null,
        res.latency_ms !== undefined ? `${res.latency_ms}ms` : null,
        res.fallback_triggered ? 'đã fallback' : null,
      ]
        .filter(Boolean)
        .join(' · ');
      setTestResult({
        provider,
        ok: true,
        text: `${res.message ?? 'Kết nối AI thành công.'}${detail ? ` (${detail})` : ''}`,
      });
    },
    onError: (err, provider) => {
      setTestResult({
        provider,
        ok: false,
        text: formatError(err, `Kiểm tra provider "${provider}" thất bại.`),
      });
    },
  });

  const handleAuthModeChange = (nextMode: LMSAuthMode) => {
    setAuthMode(nextMode);
    setLmsMessage(null);
    // H04: Clear secrets that are no longer allowed by the selected auth mode.
    if (nextMode === 'rest_token') {
      setPassword('');
      setSessionCookie('');
    } else if (nextMode === 'web_session') {
      setRestToken('');
    }
  };

  const handleLmsSubmit = (e: FormEvent) => {
    e.preventDefault();
    setLmsMessage(null);
    const payload: LMSConnectRequest = {
      base_url: baseUrl.trim() || 'https://lms.utb.edu.vn',
      auth_mode: authMode,
    };
    // H04: Only send fields permitted for the active authentication mode.
    if (authMode === 'rest_token' || authMode === 'hybrid') {
      if (restToken.trim()) payload.rest_token = restToken.trim();
    }
    if (authMode === 'web_session' || authMode === 'hybrid') {
      if (username.trim()) payload.username = username.trim();
      if (password) payload.password = password;
      if (sessionCookie.trim()) payload.session_cookie = sessionCookie.trim();
    }
    lmsConnectMutation.mutate(payload);
  };

  const handleAiSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!aiSettingsQuery.isSuccess) {
      setAiMessage({
        tone: 'err',
        text: 'Chưa tải xong cấu hình AI hiện tại từ backend. Vui lòng thử lại trước khi lưu.',
      });
      return;
    }
    setAiMessage(null);
    const payload: AISettingsUpdateRequest = {
      provider,
      quality,
      rounding_step: roundingStep,
      concurrency,
    };
    if (geminiApiKey.trim()) payload.gemini_api_key = geminiApiKey.trim();
    if (openaiApiKey.trim()) payload.openai_api_key = openaiApiKey.trim();
    aiSaveMutation.mutate(payload);
  };

  const lmsStatus = lmsStatusQuery.data;
  const lmsConnected = isLmsConnected(lmsStatus);
  const aiSettings = aiSettingsQuery.data;
  const aiFormReady = aiSettingsQuery.isSuccess;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Cấu hình LMS &amp; AI Providers</h1>
        <p className="mt-1 text-sm text-slate-600">
          Quản lý kết nối trực tiếp tới Tây Bắc LMS (<code>lms.utb.edu.vn</code>) và thứ tự ưu tiên
          chấm AI (mặc định <strong>Gemini → OpenAI fallback</strong>).
        </p>
      </div>

      <div className="grid gap-6 xl:grid-cols-2">
        {/* Card 1: LMS Connection */}
        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-utb-50 text-utb-700">
                <Link2 className="h-5 w-5" />
              </div>
              <div>
                <h2 className="text-base font-bold text-slate-900">Kết nối Tây Bắc LMS</h2>
                <p className="text-xs text-slate-500">Hybrid Moodle REST API + Web Session</p>
              </div>
            </div>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ${
                lmsConnected
                  ? 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200'
                  : 'bg-amber-50 text-amber-700 ring-1 ring-amber-200'
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  lmsConnected ? 'bg-emerald-500' : 'bg-amber-500'
                }`}
              />
              {lmsConnected ? 'Đã kết nối' : 'Chưa kết nối'}
            </span>
          </div>

          {lmsStatus && (
            <div className="mt-4 grid grid-cols-2 gap-2 rounded-xl bg-slate-50 p-3 text-xs sm:grid-cols-4">
              <div>
                <p className="text-slate-500">Giảng viên</p>
                <p className="truncate font-semibold text-slate-800">
                  {lmsStatus.display_name ?? lmsStatus.username ?? '—'}
                </p>
              </div>
              <div>
                <p className="text-slate-500">REST API</p>
                <p
                  className={`font-semibold ${
                    lmsStatus.rest_enabled ? 'text-emerald-700' : 'text-slate-500'
                  }`}
                >
                  {lmsStatus.rest_enabled ? 'Khả dụng' : 'Chưa bật'}
                </p>
              </div>
              <div>
                <p className="text-slate-500">Web Session</p>
                <p
                  className={`font-semibold ${
                    lmsStatus.session_enabled ? 'text-emerald-700' : 'text-slate-500'
                  }`}
                >
                  {lmsStatus.session_enabled ? 'Khả dụng' : 'Chưa bật'}
                </p>
              </div>
              <div>
                <p className="text-slate-500">Xác minh lần cuối</p>
                <p className="truncate font-semibold text-slate-800">
                  {lmsStatus.last_verified_at
                    ? new Date(lmsStatus.last_verified_at).toLocaleString('vi-VN')
                    : '—'}
                </p>
              </div>
            </div>
          )}

          <form onSubmit={handleLmsSubmit} className="mt-5 space-y-4">
            <div className="space-y-1.5">
              <label htmlFor="lms-url" className="block text-sm font-medium text-slate-700">
                Địa chỉ LMS
              </label>
              <input
                id="lms-url"
                type="url"
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
              />
            </div>

            <div className="space-y-2">
              <p className="text-sm font-medium text-slate-700">Chế độ xác thực</p>
              <div className="grid gap-2 sm:grid-cols-3">
                {AUTH_MODE_OPTIONS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => handleAuthModeChange(opt.value)}
                    className={`rounded-xl border p-2.5 text-left transition ${
                      authMode === opt.value
                        ? 'border-utb-500 bg-utb-50 text-utb-900'
                        : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                    }`}
                  >
                    <p className="text-xs font-bold">{opt.label}</p>
                    <p className="mt-0.5 text-[11px] leading-snug text-slate-500">{opt.desc}</p>
                  </button>
                ))}
              </div>
            </div>

            {(authMode === 'rest_token' || authMode === 'hybrid') && (
              <div className="space-y-1.5">
                <label htmlFor="lms-token" className="block text-sm font-medium text-slate-700">
                  Moodle REST Token (<code>wstoken</code>)
                </label>
                <input
                  id="lms-token"
                  type="password"
                  value={restToken}
                  onChange={(e) => setRestToken(e.target.value)}
                  placeholder="Dán token Moodle mobile web service..."
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
                />
              </div>
            )}

            {(authMode === 'web_session' || authMode === 'hybrid') && (
              <>
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="space-y-1.5">
                    <label htmlFor="lms-user" className="block text-sm font-medium text-slate-700">
                      Tài khoản Moodle
                    </label>
                    <input
                      id="lms-user"
                      type="text"
                      value={username}
                      onChange={(e) => setUsername(e.target.value)}
                      placeholder="VD: kienpt"
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <label htmlFor="lms-pass" className="block text-sm font-medium text-slate-700">
                      Mật khẩu Moodle
                    </label>
                    <input
                      id="lms-pass"
                      type="password"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="Để trống nếu dùng cookie phiên"
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
                    />
                  </div>
                </div>

                <div className="space-y-1.5">
                  <label htmlFor="lms-cookie" className="block text-sm font-medium text-slate-700">
                    Cookie <code>MoodleSession</code> (dành cho SSO Google)
                  </label>
                  <input
                    id="lms-cookie"
                    type="password"
                    value={sessionCookie}
                    onChange={(e) => setSessionCookie(e.target.value)}
                    placeholder="Dán giá trị cookie MoodleSession..."
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
                  />
                </div>
              </>
            )}

            <div className="flex items-start gap-2 rounded-xl bg-slate-50 p-3 text-xs text-slate-600">
              <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
              <span>
                Token và cookie phiên được mã hóa bằng Fernet trên máy cục bộ, không bao giờ gửi
                xuống trình duyệt hay đưa lên Git.
              </span>
            </div>

            {lmsMessage && (
              <div
                className={`flex items-start gap-2 rounded-xl border p-3 text-sm ${
                  lmsMessage.tone === 'ok'
                    ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                    : 'border-rose-200 bg-rose-50 text-rose-700'
                }`}
              >
                {lmsMessage.tone === 'ok' ? (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
                ) : (
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                )}
                <span>{lmsMessage.text}</span>
              </div>
            )}

            <div className="flex justify-end">
              <button
                type="submit"
                disabled={lmsConnectMutation.isPending}
                className="inline-flex items-center gap-2 rounded-lg bg-utb-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-utb-700 disabled:opacity-60"
              >
                {lmsConnectMutation.isPending ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Link2 className="h-4 w-4" />
                )}
                <span>{lmsConnectMutation.isPending ? 'Đang kiểm tra...' : 'Kết nối LMS'}</span>
              </button>
            </div>
          </form>
        </section>

        {/* Card 2: AI Providers */}
        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-50 text-indigo-700">
                <Sparkles className="h-5 w-5" />
              </div>
              <div>
                <h2 className="text-base font-bold text-slate-900">Cấu hình AI Providers</h2>
                <p className="text-xs text-slate-500">
                  Mặc định <code>auto</code>: gọi Gemini trước, fallback sang OpenAI khi lỗi
                </p>
              </div>
            </div>
            {aiSettingsQuery.isLoading && (
              <Loader2 className="h-4 w-4 animate-spin text-slate-400" />
            )}
          </div>

          {aiSettingsQuery.isError && (
            <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
              <div className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>
                  Chưa tải được cấu hình từ backend (<code>GET /api/v1/settings/ai</code>). Nút lưu
                  tạm khóa để tránh ghi đè bằng giá trị mặc định.
                </span>
              </div>
              <button
                type="button"
                onClick={() => void aiSettingsQuery.refetch()}
                className="rounded-lg border border-amber-300 bg-white px-2.5 py-1 font-semibold text-amber-900 hover:bg-amber-100"
              >
                Thử lại
              </button>
            </div>
          )}

          <form onSubmit={handleAiSubmit} className="mt-5 space-y-4">
            <fieldset disabled={!aiFormReady || aiSaveMutation.isPending} className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <div className="space-y-1.5">
                <label htmlFor="ai-provider" className="block text-sm font-medium text-slate-700">
                  Chế độ mặc định
                </label>
                <select
                  id="ai-provider"
                  value={provider}
                  onChange={(e) => setProvider(e.target.value as AIProviderName)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
                >
                  <option value="auto">Auto (Gemini → OpenAI)</option>
                  <option value="gemini">Chỉ Gemini</option>
                  <option value="openai">Chỉ OpenAI</option>
                </select>
              </div>

              <div className="space-y-1.5">
                <label htmlFor="ai-quality" className="block text-sm font-medium text-slate-700">
                  Mức chất lượng
                </label>
                <select
                  id="ai-quality"
                  value={quality}
                  onChange={(e) => setQuality(e.target.value as AIQuality)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
                >
                  <option value="fast">Nhanh (Flash / 4o-mini)</option>
                  <option value="accurate">Chính xác (Pro / 4o)</option>
                </select>
              </div>

              <div className="space-y-1.5">
                <label htmlFor="ai-rounding" className="block text-sm font-medium text-slate-700">
                  Làm tròn điểm
                </label>
                <select
                  id="ai-rounding"
                  value={String(roundingStep)}
                  onChange={(e) => setRoundingStep(Number(e.target.value) as RoundingStep)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
                >
                  <option value="0">Không làm tròn</option>
                  <option value="0.25">Bước 0.25 điểm</option>
                  <option value="0.5">Bước 0.5 điểm</option>
                </select>
              </div>

              <div className="space-y-1.5">
                <label
                  htmlFor="ai-concurrency"
                  className="block text-sm font-medium text-slate-700"
                >
                  Số luồng chấm
                </label>
                <input
                  id="ai-concurrency"
                  type="number"
                  min={1}
                  max={10}
                  value={concurrency}
                  onChange={(e) =>
                    setConcurrency(Math.max(1, Math.min(10, Number(e.target.value) || 1)))
                  }
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
                />
              </div>
            </div>

            <div className="space-y-3 rounded-xl border border-slate-200 p-4">
              <div className="flex items-center justify-between">
                <p className="flex items-center gap-1.5 text-sm font-semibold text-slate-800">
                  <KeyRound className="h-4 w-4 text-emerald-600" />
                  Google Gemini (Primary)
                </p>
                <span className="text-xs font-mono text-slate-500">
                  {aiSettings?.gemini_api_key_masked ?? 'Chưa có key'}
                </span>
              </div>
              <input
                type="password"
                value={geminiApiKey}
                onChange={(e) => setGeminiApiKey(e.target.value)}
                placeholder="Nhập GEMINI_API_KEY mới (để trống nếu giữ nguyên)"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
              />
              <p className="text-xs text-slate-500">
                Model đang chọn:{' '}
                <code className="font-semibold text-slate-700">
                  {aiSettings?.gemini_model ?? (quality === 'accurate' ? 'gemini-2.5-pro' : 'gemini-2.5-flash')}
                </code>
              </p>
            </div>

            <div className="space-y-3 rounded-xl border border-slate-200 p-4">
              <div className="flex items-center justify-between">
                <p className="flex items-center gap-1.5 text-sm font-semibold text-slate-800">
                  <KeyRound className="h-4 w-4 text-indigo-600" />
                  OpenAI (Secondary / Fallback)
                </p>
                <span className="text-xs font-mono text-slate-500">
                  {aiSettings?.openai_api_key_masked ?? 'Chưa có key'}
                </span>
              </div>
              <input
                type="password"
                value={openaiApiKey}
                onChange={(e) => setOpenaiApiKey(e.target.value)}
                placeholder="Nhập OPENAI_API_KEY mới (để trống nếu giữ nguyên)"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-utb-500 focus:ring-2 focus:ring-utb-100"
              />
              <p className="text-xs text-slate-500">
                Model đang chọn:{' '}
                <code className="font-semibold text-slate-700">
                  {aiSettings?.openai_model ?? (quality === 'accurate' ? 'gpt-4o' : 'gpt-4o-mini')}
                </code>
              </p>
            </div>

            {aiMessage && (
              <div
                className={`flex items-start gap-2 rounded-xl border p-3 text-sm ${
                  aiMessage.tone === 'ok'
                    ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                    : 'border-rose-200 bg-rose-50 text-rose-700'
                }`}
              >
                {aiMessage.tone === 'ok' ? (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
                ) : (
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                )}
                <span>{aiMessage.text}</span>
              </div>
            )}

            {testResult && (
              <div
                className={`flex items-start gap-2 rounded-xl border p-3 text-xs ${
                  testResult.ok
                    ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                    : 'border-rose-200 bg-rose-50 text-rose-700'
                }`}
              >
                {testResult.ok ? (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
                ) : (
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                )}
                <span>
                  <strong>Test [{testResult.provider}]:</strong> {testResult.text}
                </span>
              </div>
            )}

            </fieldset>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <div className="flex flex-wrap gap-2">
                {(['gemini', 'openai', 'auto'] as AIProviderName[]).map((p) => (
                  <button
                    key={p}
                    type="button"
                    disabled={aiTestMutation.isPending}
                    onClick={() => {
                      setTestResult(null);
                      aiTestMutation.mutate(p);
                    }}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                  >
                    {aiTestMutation.isPending && aiTestMutation.variables === p ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <FlaskConical className="h-3.5 w-3.5" />
                    )}
                    <span>Test {p}</span>
                  </button>
                ))}
              </div>

              <button
                type="submit"
                disabled={!aiFormReady || aiSaveMutation.isPending}
                className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-slate-800 disabled:opacity-60"
              >
                {aiSaveMutation.isPending ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Save className="h-4 w-4" />
                )}
                <span>
                  {aiSaveMutation.isPending
                    ? 'Đang lưu...'
                    : aiSettingsQuery.isLoading
                      ? 'Đang tải...'
                      : 'Lưu cấu hình AI'}
                </span>
              </button>
            </div>
          </form>
        </section>
      </div>
    </div>
  );
}
