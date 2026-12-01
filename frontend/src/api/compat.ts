/**
 * Orval-compatible hooks for the ported admin components.
 *
 * The original admin components (AlanReviewer, AlanMonitoring, AlanAiPrompts)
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

export const useGetApiAlanReviewSessions = (
  params?: T.ListAlanReviewerSessionsQuery,
  options?: QOpts
) =>
  useQuery<Envelope<T.ListAlanReviewerSessionsResponse>>({
    queryKey: ['/api/alan/review/sessions', ...(params ? [params] : [])],
    queryFn: () => customInstance({ url: '/api/alan/review/sessions', method: 'get', params }),
    // No keepPreviousData: the Orval hook never set it, so a page/filter change shows the table's loading state like the hosted admin.
    ...(options?.query ?? {}),
  });

export const useGetApiAlanReviewSessionIdProfilesnapshot = getHook(
  (sessionId: string) => `/api/alan/review/${sessionId}/profile_snapshot`
);
export const useGetApiAlanReviewSessionsSessionIdReport = getHook(
  (sessionId: string) => `/api/alan/review/sessions/${sessionId}/report`
);
export const useGetApiAlanReviewSessionsSessionIdTranscript = getHook(
  (sessionId: string) => `/api/alan/review/sessions/${sessionId}/transcript`
);
export const useGetApiAlanReviewSessionsSessionIdSummary = getHook(
  (sessionId: string) => `/api/alan/review/sessions/${sessionId}/summary`
);
export const useGetApiAlanReviewSessionsSessionIdDispositions = getHook(
  (sessionId: string) => `/api/alan/review/sessions/${sessionId}/dispositions`
);
export const useGetApiAlanReviewSessionIdCost = getHook(
  (sessionId: string) => `/api/alan/review/${sessionId}/cost`
);
export const useGetApiAlanReviewSessionsSessionIdFacesnapshots = getHook(
  (sessionId: string) => `/api/alan/review/sessions/${sessionId}/face_snapshots`
);

export const usePostApiAlanReviewSessionsSessionIdDispositions = (
  options?: MOpts<{ sessionId: string; data: T.CreateAlanDispositionBody }>
) =>
  useMutation({
    mutationFn: ({ sessionId, data }: { sessionId: string; data: T.CreateAlanDispositionBody }) =>
      customInstance({
        url: `/api/alan/review/sessions/${sessionId}/dispositions`,
        method: 'post',
        data,
      }),
    ...(options?.mutation ?? {}),
  });

export const usePostApiAlanReviewRescore = (options?: MOpts<{ data: T.RescoreAlanSessionsBody }>) =>
  useMutation({
    mutationFn: ({ data }: { data: T.RescoreAlanSessionsBody }) =>
      customInstance({ url: '/api/alan/review/rescore', method: 'post', data }),
    ...(options?.mutation ?? {}),
  });

// ─── Monitoring ─────────────────────────────────────────────────────────────

export type { MonitoringOverviewResponseDtoData } from './monitoringTypes';

export const usePostApiAdminAlanMonitoringOverview = (
  options?: MOpts<{ data: T.MonitoringOverviewBody }>
) =>
  useMutation({
    mutationFn: ({ data }: { data: T.MonitoringOverviewBody }) =>
      customInstance({ url: '/api/admin/alan/monitoring/overview', method: 'post', data }),
    ...(options?.mutation ?? {}),
  });

// ─── AI prompts ─────────────────────────────────────────────────────────────

export const usePostApiAdminGetalanaiprompts = (
  options?: MOpts<{ data: T.GetAlanAiPromptsListBody }>
) =>
  useMutation({
    mutationFn: ({ data }: { data: T.GetAlanAiPromptsListBody }) =>
      customInstance({ url: '/api/admin/get_alan_ai_prompts', method: 'post', data }),
    ...(options?.mutation ?? {}),
  });

export const usePostApiAdminCreatealanaiprompt = (
  options?: MOpts<{ data: T.CreateAlanAiPromptBody }>
) =>
  useMutation({
    mutationFn: ({ data }: { data: T.CreateAlanAiPromptBody }) =>
      customInstance({ url: '/api/admin/create_alan_ai_prompt', method: 'post', data }),
    ...(options?.mutation ?? {}),
  });

export const usePutApiAdminUpdatealanaiprompt = (
  options?: MOpts<{ data: T.UpdateAlanAiPromptBody }>
) =>
  useMutation({
    mutationFn: ({ data }: { data: T.UpdateAlanAiPromptBody }) =>
      customInstance({ url: '/api/admin/update_alan_ai_prompt', method: 'put', data }),
    ...(options?.mutation ?? {}),
  });

export const usePostApiAdminCopyalanaiprompts = (
  options?: MOpts<{ data: T.CopyAlanAiPromptsBody }>
) =>
  useMutation({
    mutationFn: ({ data }: { data: T.CopyAlanAiPromptsBody }) =>
      customInstance({ url: '/api/admin/copy_alan_ai_prompts', method: 'post', data }),
    ...(options?.mutation ?? {}),
  });

export const useGetApiAdminGetalanaimodels = (options?: QOpts) =>
  useQuery<Envelope>({
    queryKey: ['/api/admin/get_alan_ai_models'],
    queryFn: () => customInstance({ url: '/api/admin/get_alan_ai_models', method: 'get' }),
    ...(options?.query ?? {}),
  });

export const usePostApiAdminGetalanchallengesforprompts = (options?: MOpts<void>) =>
  useMutation({
    mutationFn: () =>
      customInstance({ url: '/api/admin/get_alan_challenges_for_prompts', method: 'post' }),
    ...(options?.mutation ?? {}),
  });
