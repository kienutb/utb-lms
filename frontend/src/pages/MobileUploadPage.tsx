import { useParams } from 'react-router-dom';
import { Camera } from 'lucide-react';

export default function MobileUploadPage() {
  const { token } = useParams();
  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-slate-900 p-6 text-white">
      <div className="w-full max-w-sm rounded-2xl bg-slate-800 p-6 text-center shadow-xl ring-1 ring-white/10">
        <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-full bg-utb-600">
          <Camera className="h-6 w-6" />
        </div>
        <h1 className="text-lg font-bold">Chụp bài tự luận (QR LAN)</h1>
        <p className="mt-2 text-sm text-slate-300">
          Trang tối ưu cho camera điện thoại sẽ được hoàn thiện ở task <strong>T13</strong>.
        </p>
        <code className="mt-4 block truncate rounded-lg bg-slate-950/60 px-3 py-2 text-xs text-slate-300">
          token: {token ?? '—'}
        </code>
      </div>
    </main>
  );
}
