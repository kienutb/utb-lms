import type { ApiResponse } from '@/types/api';

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? '/api/v1';

export class ApiClientError extends Error {
  public readonly code: string;
  public readonly status: number;
  public readonly details?: Record<string, unknown>;

  constructor(
    code: string,
    message: string,
    status: number,
    details?: Record<string, unknown>,
  ) {
    super(message);
    this.name = 'ApiClientError';
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

export interface RequestOptions extends Omit<RequestInit, 'body'> {
  body?: unknown;
  params?: Record<string, string | number | boolean | undefined | null>;
}

function buildUrl(path: string, params?: RequestOptions['params']): string {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  const fullPath = `${API_BASE_URL.replace(/\/$/, '')}${normalizedPath}`;
  if (!params) return fullPath;

  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') {
      search.set(key, String(value));
    }
  }
  const query = search.toString();
  return query ? `${fullPath}?${query}` : fullPath;
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { body, params, headers, ...rest } = options;
  const isFormData = typeof FormData !== 'undefined' && body instanceof FormData;

  const finalHeaders = new Headers(headers);
  if (!isFormData && body !== undefined && !finalHeaders.has('Content-Type')) {
    finalHeaders.set('Content-Type', 'application/json');
  }

  let response: Response;
  try {
    response = await fetch(buildUrl(path, params), {
      ...rest,
      headers: finalHeaders,
      body: isFormData
        ? (body as FormData)
        : body !== undefined
          ? JSON.stringify(body)
          : undefined,
    });
  } catch (err) {
    throw new ApiClientError(
      'NETWORK_ERROR',
      err instanceof Error ? err.message : 'Không thể kết nối tới máy chủ backend.',
      0,
    );
  }

  let payload: ApiResponse<T> | null = null;
  const contentType = response.headers.get('content-type') ?? '';
  if (contentType.includes('application/json')) {
    try {
      payload = (await response.json()) as ApiResponse<T>;
    } catch {
      payload = null;
    }
  }

  if (payload && typeof payload === 'object' && 'ok' in payload) {
    if (payload.ok) {
      return payload.data;
    }
    throw new ApiClientError(
      payload.error.code,
      payload.error.message,
      response.status,
      payload.error.details,
    );
  }

  if (!response.ok) {
    throw new ApiClientError(
      'INTERNAL_ERROR',
      `Yêu cầu thất bại (HTTP ${response.status}).`,
      response.status,
    );
  }

  throw new ApiClientError(
    'INVALID_RESPONSE',
    'Phản hồi từ server không đúng chuẩn envelope { ok, data, error }.',
    response.status,
  );
}

export const apiGet = <T>(path: string, params?: RequestOptions['params']) =>
  apiRequest<T>(path, { method: 'GET', params });

export const apiPost = <T>(path: string, body?: unknown, params?: RequestOptions['params']) =>
  apiRequest<T>(path, { method: 'POST', body, params });

export const apiPut = <T>(path: string, body?: unknown) =>
  apiRequest<T>(path, { method: 'PUT', body });

export const apiPatch = <T>(path: string, body?: unknown) =>
  apiRequest<T>(path, { method: 'PATCH', body });

export const apiDelete = <T>(path: string) =>
  apiRequest<T>(path, { method: 'DELETE' });

export const apiUpload = <T>(path: string, formData: FormData) =>
  apiRequest<T>(path, { method: 'POST', body: formData });

export async function apiDownloadBlob(
  path: string,
  params?: RequestOptions['params'],
): Promise<{ blob: Blob; filename: string | null }> {
  const response = await fetch(buildUrl(path, params), { method: 'GET' });
  if (!response.ok) {
    throw new ApiClientError(
      'DOWNLOAD_FAILED',
      `Không thể tải tệp (HTTP ${response.status}).`,
      response.status,
    );
  }
  const disposition = response.headers.get('content-disposition') ?? '';
  const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  const plainMatch = disposition.match(/filename="?([^";]+)"?/i);
  const filename = utf8Match
    ? decodeURIComponent(utf8Match[1])
    : plainMatch
      ? plainMatch[1]
      : null;

  return { blob: await response.blob(), filename };
}

export function getSubmissionFileUrl(
  submissionId: number,
  fileId: number,
  variant?: 'original' | 'preprocessed',
): string {
  return buildUrl(`/submissions/${submissionId}/files/${fileId}`, {
    variant: variant === 'preprocessed' ? 'preprocessed' : undefined,
  });
}
