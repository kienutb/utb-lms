import { useQuery } from '@tanstack/react-query';
import { apiGet } from '@/api/client';
import type { HealthStatus, LMSConnectionStatus } from '@/types/api';

export const queryKeys = {
  health: ['health'] as const,
  aiSettings: ['settings', 'ai'] as const,
  lmsStatus: ['lms', 'status'] as const,
  courses: ['lms', 'courses'] as const,
  courseStudents: (courseId: number | string) => ['courses', String(courseId), 'students'] as const,
  courseAssignments: (courseId: number | string) =>
    ['courses', String(courseId), 'assignments'] as const,
  assignmentRubric: (assignmentId: number | string) =>
    ['assignments', String(assignmentId), 'rubric'] as const,
  assignmentSubmissions: (assignmentId: number | string) =>
    ['assignments', String(assignmentId), 'submissions'] as const,
  assignmentSyncLogs: (assignmentId: number | string) =>
    ['assignments', String(assignmentId), 'sync-logs'] as const,
  photoBatches: (courseId?: number | string) =>
    ['photo-batches', courseId ? String(courseId) : 'all'] as const,
  photoBatch: (batchId: number | string) => ['photo-batches', 'detail', String(batchId)] as const,
  gradebook: (courseId: number | string) => ['courses', String(courseId), 'gradebook'] as const,
};

/**
 * M06: Derive LMS connection state safely whether backend sends `connected`
 * explicitly or only `rest_enabled` / `session_enabled`.
 */
export function isLmsConnected(status: LMSConnectionStatus | undefined | null): boolean {
  if (!status) return false;
  if (typeof status.connected === 'boolean') {
    return status.connected;
  }
  return Boolean(status.rest_enabled || status.session_enabled);
}

export function useHealthQuery() {
  return useQuery({
    queryKey: queryKeys.health,
    queryFn: () => apiGet<HealthStatus>('/health'),
    retry: 1,
    refetchInterval: 30_000,
  });
}

export function useLmsStatusQuery() {
  return useQuery({
    queryKey: queryKeys.lmsStatus,
    queryFn: () => apiGet<LMSConnectionStatus>('/lms/status'),
    retry: 0,
    refetchInterval: 60_000,
  });
}
