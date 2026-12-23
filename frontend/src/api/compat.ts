/**
 * Orval-compatible hooks for the ported admin components.
 *
 * The original admin components (BuddyReviewer, BuddyMonitoring, BuddyAiPrompts)
 * consumed Orval-generated react-query hooks from `client/core/vetting.ts`,
 * whose data is the raw `{success, data}` envelope (axios `customInstance`
 * returned `response.data`). To keep the ported component code as close to
 * the source as possible these hooks keep the same names, the same call
 * signatures and the same envelope-shaped `data`, but are implemented on top
 * of the local fetch client (`./client.ts`).
 */
import {
  useMutation,
  useQuery,
  type UseMutationOptions,
  type UseQueryOptions,
} from '@tanstack/react-query';
import { request } from './client';
import type * as T from './types';

type Envelope<D = any> = { success: boolean; data: D };

/** `customInstance` replacement: `{url, method, params, data}` → envelope. */
export function customInstance<R = any>(config: {
  url: string;
  method?: string;
  params?: Record<string, any>;
  data?: unknown;
}): Promise<R> {
  return request<R>((config.method ?? 'get').toUpperCase(), config.url, {
    query: config.params,
    body: config.data,
    envelope: true,
  });
}

type QOpts = { query?: Omit<UseQueryOptions<any, any, any, any>, 'queryKey' | 'queryFn'> };
type MOpts<V> = { mutation?: UseMutationOptions<any, any, V, any> };

const getHook =
  (urlFn: (sessionId: string) => string) =>
  (sessionId: string, opts?: QOpts) => {
    const url = urlFn(sessionId);
    return useQuery<Envelope>({
      queryKey: [url],
      queryFn: () => customInstance<Envelope>({ url, method: 'get' }),
      ...(opts?.query ?? {}),
    });
  };

// ─── Reviewer ───────────────────────────────────────────────────────────────

export const useGetApiBuddyReviewSessions = (
  params?: T.ListBuddyReviewerSessionsQuery,
  options?: QOpts
) =>
  useQuery<Envelope<T.ListBuddyReviewerSessionsResponse>>({
    queryKey: ['/api/buddy/review/sessions', ...(params ? [params] : [])],
    queryFn: () => customInstance({ url: '/api/buddy/review/sessions', method: 'get', params }),
    // No keepPreviousData: the Orval hook never set it, so a page/filter change shows the table's loading state like the hosted admin.
    ...(options?.query ?? {}),
  });

export const useGetApiBuddyReviewSessionIdProfilesnapshot = getHook(
  (sessionId: string) => `/api/buddy/review/${sessionId}/profile_snapshot`
);
export const useGetApiBuddyReviewSessionsSessionIdReport = getHook(
  (sessionId: string) => `/api/buddy/review/sessions/${sessionId}/report`
);
export const useGetApiBuddyReviewSessionsSessionIdTranscript = getHook(
  (sessionId: string) => `/api/buddy/review/sessions/${sessionId}/transcript`
);
export const useGetApiBuddyReviewSessionsSessionIdSummary = getHook(
  (sessionId: string) => `/api/buddy/review/sessions/${sessionId}/summary`
);
export const useGetApiBuddyReviewSessionsSessionIdDispositions = getHook(
  (sessionId: string) => `/api/buddy/review/sessions/${sessionId}/dispositions`
);
export const useGetApiBuddyReviewSessionIdCost = getHook(
  (sessionId: string) => `/api/buddy/review/${sessionId}/cost`
);
export const useGetApiBuddyReviewSessionsSessionIdFacesnapshots = getHook(
  (sessionId: string) => `/api/buddy/review/sessions/${sessionId}/face_snapshots`
);

export const usePostApiBuddyReviewSessionsSessionIdDispositions = (
  options?: MOpts<{ sessionId: string; data: T.CreateBuddyDispositionBody }>
) =>
  useMutation({
    mutationFn: ({ sessionId, data }: { sessionId: string; data: T.CreateBuddyDispositionBody }) =>
      customInstance({
        url: `/api/buddy/review/sessions/${sessionId}/dispositions`,
        method: 'post',
        data,
      }),
    ...(options?.mutation ?? {}),
  });

export const usePostApiBuddyReviewRescore = (options?: MOpts<{ data: T.RescoreBuddySessionsBody }>) =>
  useMutation({
    mutationFn: ({ data }: { data: T.RescoreBuddySessionsBody }) =>
      customInstance({ url: '/api/buddy/review/rescore', method: 'post', data }),
    ...(options?.mutation ?? {}),
  });

// ─── Monitoring ─────────────────────────────────────────────────────────────

export type { MonitoringOverviewResponseDtoData } from './monitoringTypes';

export const usePostApiAdminBuddyMonitoringOverview = (
  options?: MOpts<{ data: T.MonitoringOverviewBody }>
) =>
  useMutation({
    mutationFn: ({ data }: { data: T.MonitoringOverviewBody }) =>
      customInstance({ url: '/api/admin/buddy/monitoring/overview', method: 'post', data }),
    ...(options?.mutation ?? {}),
  });

// ─── AI prompts ─────────────────────────────────────────────────────────────

export const usePostApiAdminGetbuddyaiprompts = (
  options?: MOpts<{ data: T.GetBuddyAiPromptsListBody }>
) =>
  useMutation({
    mutationFn: ({ data }: { data: T.GetBuddyAiPromptsListBody }) =>
      customInstance({ url: '/api/admin/get_buddy_ai_prompts', method: 'post', data }),
    ...(options?.mutation ?? {}),
  });

export const usePostApiAdminCreatebuddyaiprompt = (
  options?: MOpts<{ data: T.CreateBuddyAiPromptBody }>
) =>
  useMutation({
    mutationFn: ({ data }: { data: T.CreateBuddyAiPromptBody }) =>
      customInstance({ url: '/api/admin/create_buddy_ai_prompt', method: 'post', data }),
    ...(options?.mutation ?? {}),
  });

export const usePutApiAdminUpdatebuddyaiprompt = (
  options?: MOpts<{ data: T.UpdateBuddyAiPromptBody }>
) =>
  useMutation({
    mutationFn: ({ data }: { data: T.UpdateBuddyAiPromptBody }) =>
      customInstance({ url: '/api/admin/update_buddy_ai_prompt', method: 'put', data }),
    ...(options?.mutation ?? {}),
  });

export const usePostApiAdminCopybuddyaiprompts = (
  options?: MOpts<{ data: T.CopyBuddyAiPromptsBody }>
) =>
  useMutation({
    mutationFn: ({ data }: { data: T.CopyBuddyAiPromptsBody }) =>
      customInstance({ url: '/api/admin/copy_buddy_ai_prompts', method: 'post', data }),
    ...(options?.mutation ?? {}),
  });

export const useGetApiAdminGetbuddyaimodels = (options?: QOpts) =>
  useQuery<Envelope>({
    queryKey: ['/api/admin/get_buddy_ai_models'],
    queryFn: () => customInstance({ url: '/api/admin/get_buddy_ai_models', method: 'get' }),
    ...(options?.query ?? {}),
  });

export const usePostApiAdminGetbuddychallengesforprompts = (options?: MOpts<void>) =>
  useMutation({
    mutationFn: () =>
      customInstance({ url: '/api/admin/get_buddy_challenges_for_prompts', method: 'post' }),
    ...(options?.mutation ?? {}),
  });
