import type { ReactNode } from 'react';
import { Hammer } from 'lucide-react';

interface PageStubProps {
  title: string;
  description: string;
  taskId: string;
  routeHint: string;
  endpoints?: string[];
  children?: ReactNode;
}

export function PageStub({
  title,
  description,
  taskId,
  routeHint,
  endpoints = [],
  children,
}: PageStubProps) {
  return (
    <section className="space-y-4">
      <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="inline-flex items-center gap-2 rounded-full bg-utb-50 px-3 py-1 text-xs font-semibold text-utb-700">
              <Hammer className="h-3.5 w-3.5" />
              <span>Route stub · {taskId}</span>
            </div>
            <h1 className="text-xl font-bold text-slate-900">{title}</h1>
            <p className="max-w-2xl text-sm text-slate-600">{description}</p>
          </div>
          <code className="rounded-lg bg-slate-100 px-3 py-1.5 text-xs font-medium text-slate-700">
            {routeHint}
          </code>
        </div>

        {endpoints.length > 0 && (
          <div className="mt-5 border-t border-slate-100 pt-4">
            <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
              Endpoints theo API_CONTRACT.md
            </p>
            <div className="flex flex-wrap gap-2">
              {endpoints.map((ep) => (
                <code
                  key={ep}
                  className="rounded-md bg-slate-50 px-2.5 py-1 text-xs text-slate-700 ring-1 ring-slate-200"
                >
                  {ep}
                </code>
              ))}
            </div>
          </div>
        )}

        {children && <div className="mt-5">{children}</div>}
      </div>
    </section>
  );
}
