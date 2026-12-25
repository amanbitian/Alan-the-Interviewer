/**
 * Fetch wrapper for the local Buddy FastAPI backend.
 *
 * - Adds `Authorization: Bearer <token>` (token from `POST /api/local/login`,
 *   kept in localStorage).
 * - Unwraps the NewResponseBuilder envelope `{success, data}` and throws an
 *   `ApiError` on `{success:false, error}` (or any non-2xx).
 * - One typed function per endpoint (`api.*`). URLs, methods and JSON keys
 *   mirror the TS routes 1:1 (see PORTING.md "API layer contract").
 */
import type * as T from './types';

/**
 * Two identities, like the hosted app (customInstance used `adminToken` under
 * /admin and the candidate `token` elsewhere): the admin console keeps an
 * admin token, the candidate interview flow (/interview/**) uses the token of
 * the candidate it logged in as.
 */
export type AuthRole = 'admin' | 'candidate';
const AUTH_KEYS: Record<AuthRole, string> = {
  admin: 'alan.auth.admin',
  candidate: 'alan.auth.candidate',
};

/** An interview keeps the profile it was opened with, also when another one is picked in a second tab. */
const INTERVIEW_KEY = 'alan.auth.interview';

export interface AuthInfo {
  token: string;
  userId: number;
  admin: boolean;
  email?: string;
  name?: string;
}

export function currentRole(): AuthRole {
  return typeof window !== 'undefined' && window.location.pathname.startsWith('/interview')
    ? 'candidate'
    : 'admin';
}

export function getAuth(role: AuthRole = currentRole()): AuthInfo | null {
  try {
    let raw = localStorage.getItem(AUTH_KEYS[role]);
    if (role === 'candidate') {
      if (currentRole() !== 'candidate') sessionStorage.removeItem(INTERVIEW_KEY);
      else {
        raw = sessionStorage.getItem(INTERVIEW_KEY) ?? raw;
        if (raw) sessionStorage.setItem(INTERVIEW_KEY, raw);
      }
    }
    return raw ? (JSON.parse(raw) as AuthInfo) : null;
  } catch {
    return null;
  }
}

export function getToken(role: AuthRole = currentRole()): string | null {
  return getAuth(role)?.token ?? null;
}

export function setAuth(auth: AuthInfo | null, role: AuthRole = currentRole()): void {
  try {
    if (!auth) localStorage.removeItem(AUTH_KEYS[role]);
    else localStorage.setItem(AUTH_KEYS[role], JSON.stringify(auth));
    if (role === 'candidate') sessionStorage.removeItem(INTERVIEW_KEY);
  } catch {
    /* storage unavailable */
  }
  window.dispatchEvent(new Event('buddy-auth-changed'));
}

/** Append `?secret_token=` so `<audio src>` / `<img src>` can authenticate. */
export function withToken(url: string | null | undefined): string | undefined {
  if (!url) return undefined;
  const token = getToken();
  if (!token || !url.startsWith('/api/')) return url;
  // A server-signed URL (?exp=&sig=) needs no login token; keeping the token out
  // of URLs keeps it out of logs, history and Referer headers.
  if (/[?&]sig=/.test(url)) return url;
  return `${url}${url.includes('?') ? '&' : '?'}secret_token=${encodeURIComponent(token)}`;
}

/**
 * B6: fired (as a window CustomEvent, detail `{ role }`) when an authenticated
 * call gets a 401. The admin layout listens and, if the backend has auth
 * enabled, sends the user to the Login page.
 */
export const AUTH_REQUIRED_EVENT = 'buddy-auth-required';

export function notifyAuthRequired(role: AuthRole): void {
  try {
    window.dispatchEvent(new CustomEvent(AUTH_REQUIRED_EVENT, { detail: { role } }));
  } catch {
    /* non-browser */
  }
}

export class ApiError extends Error {
  status: number;
  code: string | null;
  body: unknown;
  /** axios-compatible shape so ported admin code reading `err.response.data` keeps working. */
  response: { status: number; data: unknown };
  constructor(status: number, message: string, code: string | null, body: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.body = body;
    this.response = { status, data: body };
  }
}

type Query = Record<string, string | number | boolean | null | undefined>;

export interface RequestOptions {
  query?: Query;
  body?: unknown;
  formData?: FormData;
  /** Return the raw `{success,data}` envelope instead of unwrapping. */
  envelope?: boolean;
  keepalive?: boolean;
  signal?: AbortSignal;
  noAuth?: boolean;
  role?: AuthRole;
}

function buildUrl(url: string, query?: Query): string {
  if (!query) return url;
  const qs = new URLSearchParams();
  Object.entries(query).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') qs.append(k, String(v));
  });
  const s = qs.toString();
  return s ? `${url}${url.includes('?') ? '&' : '?'}${s}` : url;
}

function extractError(body: any, fallback: string): { message: string; code: string | null } {
  if (!body || typeof body !== 'object') return { message: fallback, code: null };
  const err = body.error ?? body.detail ?? null;
  if (typeof err === 'string') return { message: err, code: null };
  if (Array.isArray(err)) {
    return {
      message: err.map((e: any) => e?.msg ?? JSON.stringify(e)).join('; '),
      code: 'validation_error',
    };
  }
  if (err && typeof err === 'object') {
    return {
      message: err.message ?? body.message ?? fallback,
      code: err.code ?? err.reason ?? err.context?.reason ?? null,
    };
  }
  return { message: body.message ?? fallback, code: body.code ?? null };
}

export async function request<R = unknown>(
  method: string,
  url: string,
  opts: RequestOptions = {}
): Promise<R> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  const token = opts.noAuth ? null : getToken(opts.role);
  if (token) headers.Authorization = `Bearer ${token}`;
  let body: BodyInit | undefined;
  if (opts.formData) {
    body = opts.formData;
  } else if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(opts.body);
  }

  let res: Response;
  try {
    res = await fetch(buildUrl(url, opts.query), {
      method,
      headers,
      body,
      keepalive: opts.keepalive,
      signal: opts.signal,
    });
  } catch (e) {
    throw new ApiError(0, `Network error: ${(e as Error).message}`, 'network_error', null);
  }

  if (res.status === 204) return undefined as R;
  const text = await res.text();
  let json: any = null;
  if (text) {
    try {
      json = JSON.parse(text);
    } catch {
      json = text;
    }
  }

  if (!res.ok) {
    if (res.status === 401 && !opts.noAuth) notifyAuthRequired(opts.role ?? currentRole());
    const { message, code } = extractError(json, `${res.status} ${res.statusText}`);
    throw new ApiError(res.status, message, code, json);
  }
  if (json && typeof json === 'object' && 'success' in json) {
    if (json.success === false) {
      const { message, code } = extractError(json, 'Request failed');
      throw new ApiError(res.status, message, code, json);
    }
    return (opts.envelope ? json : json.data) as R;
  }
  return json as R;
}

const enc = encodeURIComponent;

/** Typed endpoint functions. */
export const api = {
  // ── local-only ────────────────────────────────────────────────────────────
  localLogin: (body: T.LocalLoginBody) =>
    request<T.LocalLoginResponse>('POST', '/api/local/login', { body, noAuth: true }),
  listCandidates: () => request<T.LocalCandidate[]>('GET', '/api/local/candidates'),
  createCandidate: (body: T.LocalCandidateBody) =>
    request<T.LocalCandidate>('POST', '/api/local/candidates', { body }),
  updateCandidate: (userId: number, body: T.LocalCandidateBody) =>
    request<T.LocalCandidate>('PUT', `/api/local/candidates/${userId}`, { body }),
  uploadCandidateResume: (userId: number, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<T.LocalCandidate>('POST', `/api/local/candidates/${userId}/resume`, {
      formData: fd,
    });
  },
  uploadCandidateAvatar: (userId: number, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<T.LocalCandidate>('POST', `/api/local/candidates/${userId}/avatar`, {
      formData: fd,
    });
  },
  /** Text of a PDF / .docx / .txt / .md file. Nothing is stored (job description upload). */
  extractDocumentText: (file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<{ filename: string; text: string; chars: number }>('POST', '/api/local/documents/extract_text', {
      formData: fd,
    });
  },
  listChallenges: () => request<T.LocalChallenge[]>('GET', '/api/local/challenges'),
  createChallenge: (body: T.LocalChallengeBody) =>
    request<T.LocalChallenge>('POST', '/api/local/challenges', { body }),
  updateChallenge: (challengeId: number, body: T.LocalChallengeBody) =>
    request<T.LocalChallenge>('PUT', `/api/local/challenges/${challengeId}`, { body }),
  questionReview: (body: { alanConfiguration: Record<string, unknown>; jobDescription: string; start: boolean }) =>
    request<T.QuestionReviewResult>('POST', '/api/local/question_review', { body }),
  createAssignment: (body: { userId: number; challengeId: number; difficulty?: T.LocalDifficultyLayers }) =>
    request<T.LocalAssignment>('POST', '/api/local/assignments', { body }),
  getCodingTopics: () => request<T.CodingTopic[]>('GET', '/api/local/coding-topics'),
  getVoicePage: () => request<T.VoicePageData>('GET', '/api/local/voice'),
  createVoiceProfile: (body: { name: string; audio: string; mimeType: string; consent: boolean; engine?: 'chatterbox' | 'voicestudio' }) =>
    request<{ profile: T.VoiceProfile; report: T.VoiceSaveReport }>('POST', '/api/local/voice/profiles', { body }),
  setActiveVoice: (profileId: string | null) => request('PUT', '/api/local/voice/active', { body: { profileId } }),
  deleteVoiceProfile: (profileId: string) => request('DELETE', `/api/local/voice/profiles/${profileId}`),
  keepVoiceClip: (profileId: string, body: { text: string; audio: string; tone?: T.VoiceTone; audioMs?: number }) =>
    request<{ clip: T.VoiceClip }>('POST', `/api/local/voice/profiles/${profileId}/clips`, { body }),
  deleteVoiceClip: (clipId: string) => request('DELETE', `/api/local/voice/clips/${clipId}`),
  restoreVoiceProfile: (profileId: string) =>
    request<{ profile: T.VoiceProfile }>('POST', `/api/local/voice/profiles/${profileId}/restore`),
  setVoiceEngine: (profileId: string, engine: 'chatterbox' | 'voicestudio') =>
    request<{ profile: T.VoiceProfile }>('PUT', `/api/local/voice/profiles/${profileId}/engine`, { body: { engine } }),
  setVoiceTone: (profileId: string, tone: T.VoiceTone) =>
    request<{ tone: T.VoiceTone }>('PUT', `/api/local/voice/profiles/${profileId}/tone`, { body: tone }),
  // ── local additions: invites, privacy, report history, expert ratings ──
  createInvite: (trackChallengeId: number) =>
    request<T.InviteCreated>('POST', `/api/local/assignments/${trackChallengeId}/invite`),
  revokeInvite: (trackChallengeId: number) =>
    request<{ revoked: number }>('DELETE', `/api/local/assignments/${trackChallengeId}/invite`),
  redeemInvite: (token: string) =>
    request<T.InviteRedeemed>('POST', '/api/local/invite/redeem', { body: { token }, noAuth: true }),
  deleteCandidate: (userId: number, confirm: string) =>
    request<Record<string, unknown>>('POST', `/api/local/candidates/${userId}/delete`, { body: { confirm } }),
  getPrivacy: () => request<T.PrivacyView>('GET', '/api/local/privacy'),
  reportVersions: (sessionId: string) =>
    request<T.ReportVersion[]>('GET', `/api/local/sessions/${encodeURIComponent(sessionId)}/report_versions`),
  calibrationQueue: (rater?: string) =>
    request<T.CalibrationQueueItem[]>('GET', `/api/local/calibration/queue${rater ? `?rater=${encodeURIComponent(rater)}` : ''}`),
  calibrationMaterial: (sessionId: string) =>
    request<T.CalibrationMaterial>('GET', `/api/local/calibration/sessions/${encodeURIComponent(sessionId)}`),
  calibrationRate: (sessionId: string, body: T.CalibrationRating) =>
    request<{ saved: boolean }>('POST', `/api/local/calibration/sessions/${encodeURIComponent(sessionId)}/ratings`, { body }),
  calibrationReport: () => request<T.CalibrationReport>('GET', '/api/local/calibration/report'),
  setAssignmentDifficulty: (trackChallengeId: number, body: T.LocalDifficultyLayers) =>
    request<Pick<T.LocalAssignment, 'difficulty' | 'effectiveDifficulty'>>(
      'PUT', `/api/local/assignments/${trackChallengeId}/difficulty`, { body }),
  listAssignments: (userId?: number) =>
    request<T.LocalAssignment[]>('GET', '/api/local/assignments', { query: { userId } }),
  health: () => request<T.LocalHealth>('GET', '/api/local/health'),
  jobs: () => request<T.LocalJob[] | { jobs: T.LocalJob[] }>('GET', '/api/local/jobs'),
  metrics: () => request<Record<string, unknown>>('GET', '/api/buddy/_metrics'),
  ping: () => request<{ ok: boolean }>('GET', '/api/buddy/_ping'),
  selfCheck: () =>
    request<{ ok: boolean; probes: { name: string; status: string; latencyMs: number; detail: string | null }[] }>(
      'GET',
      '/api/buddy/_self-check'
    ),

  // ── buddy_interview launcher ───────────────────────────────────────────────
  /** Practice mode for this interview (no fullscreen; switching and copy/paste allowed but recorded). */
  buddyInterviewMode: (trackChallengeId: number) =>
    request<{ mockInterview: boolean }>('GET', `/api/buddy_interview/${trackChallengeId}/mode`),
  buddyInterviewTestStatus: (trackChallengeId: number) =>
    request<T.BuddyInterviewTestStatusResponse>(
      'GET',
      `/api/buddy_interview/${trackChallengeId}/test_status`
    ),
  buddyInterviewLoadProblem: (trackChallengeId: number, body: { k: string; iv: string; problemId?: number }) =>
    request<T.LoadBuddyInterviewProblemResponse>(
      'PUT',
      `/api/buddy_interview/${trackChallengeId}/load_problem`,
      { body }
    ),
  activeBuddyChallenges: () =>
    request<{ challenges: unknown[] }>('GET', '/api/challenges/buddy_interview/active'),

  // ── candidate session flow ────────────────────────────────────────────────
  createMockInterview: (body: T.MockSetup & { launchId: string; consentSigned: boolean }) =>
    request<{ sessionId: string }>('POST', '/api/buddy/mock-interviews', { body, role: 'candidate' }),
  createDesignInterview: (body: { questionId: string; launchId: string; consentSigned: boolean }) =>
    request<{ sessionId: string }>('POST', '/api/buddy/design-interviews', { body, role: 'candidate' }),
  mockInterview: (sessionId: string) =>
    request<T.MockInterviewStatus>('GET', `/api/buddy/mock-interviews/${enc(sessionId)}`, { role: 'candidate' }),
  retryMockFeedback: (sessionId: string) =>
    request<{ sessionId: string }>('POST', `/api/buddy/mock-interviews/${enc(sessionId)}/retry-feedback`, { role: 'candidate' }),
  retryMockPlan: (sessionId: string) =>
    request<{ sessionId: string }>('POST', `/api/buddy/mock-interviews/${enc(sessionId)}/retry-plan`, { role: 'candidate' }),
  createSession: (body: T.CreateBuddySessionBody) =>
    request<T.CreateBuddySessionResponse>('POST', '/api/buddy/sessions', { body }),
  sessionStatus: (sessionId: string) =>
    request<T.GetBuddySessionStatusResponse>('GET', `/api/buddy/sessions/${enc(sessionId)}/status`),
  /** Re-queue a failed interview plan (offline_plan 1.11). */
  retryPlan: (sessionId: string) =>
    request<T.GetBuddySessionStatusResponse>('POST', `/api/buddy/sessions/${enc(sessionId)}/retry-plan`),
  consent: (sessionId: string, body: T.SubmitBuddyConsentBody) =>
    request<T.SubmitBuddyConsentResponse>('POST', `/api/buddy/sessions/${enc(sessionId)}/consent`, { body }),
  deviceCheck: (sessionId: string, body: T.SubmitBuddyDeviceCheckBody) =>
    request<T.SubmitBuddyDeviceCheckResponse>(
      'POST',
      `/api/buddy/sessions/${enc(sessionId)}/device-check`,
      { body }
    ),
  prepareRecording: (sessionId: string) =>
    request<T.PrepareBuddyRecordingResponse>(
      'POST',
      `/api/buddy/sessions/${enc(sessionId)}/prepare_recording`
    ),
  start: (sessionId: string) =>
    request<T.StartBuddySessionResponse>('POST', `/api/buddy/sessions/${enc(sessionId)}/start`),
  realtimeToken: (sessionId: string) =>
    request<T.PostBuddyRealtimeTokenResponse>(
      'POST',
      `/api/buddy/sessions/${enc(sessionId)}/realtime_token`
    ),
  currentTurn: (sessionId: string) =>
    request<T.GetBuddyCurrentTurnResponse>('GET', `/api/buddy/sessions/${enc(sessionId)}/current_turn`),
  utterance: (sessionId: string, body: T.SubmitBuddyUtteranceBody) =>
    request<T.SubmitBuddyUtteranceResponse>(
      'POST',
      `/api/buddy/sessions/${enc(sessionId)}/utterance`,
      { body }
    ),
  /** Local-only: transcribe the answer so far (the candidate is pausing). */
  earlyTranscript: (sessionId: string, body: T.EarlyTranscriptBody) =>
    request<{ text: string | null }>('POST', `/api/buddy/sessions/${enc(sessionId)}/early_transcript`, { body }),
  /** Local-only: one spoken sentence through the recognition the interview will use. */
  speechCheck: (sessionId: string, body: T.CheckBuddySpeechBody) =>
    request<T.CheckBuddySpeechResponse>('POST', `/api/buddy/sessions/${enc(sessionId)}/speech_check`, { body }),
  /** Local-only: the moments the browser observed for one of Buddy's replies. */
  turnTiming: (sessionId: string, body: T.SubmitBuddyTurnTimingBody) =>
    request<{ accepted: boolean }>('POST', `/api/buddy/sessions/${enc(sessionId)}/turn_timing`, {
      body,
      keepalive: true,
    }),
  features: () => request<T.FeatureSwitch[]>('GET', '/api/local/features'),
  featuresOn: () => request<Record<T.FeatureKey, boolean>>('GET', '/api/local/features/on', { noAuth: true }),
  setFeature: (key: T.FeatureKey, on: boolean) =>
    request<Record<T.FeatureKey, boolean>>('PUT', `/api/local/features/${enc(key)}`, { body: { on } }),
  testAnswerGuard: () => request<T.PromptCheckJob>('POST', '/api/local/features/answer_guard/test'),
  startPromptCheck: (body: { promptKey: string; content: string; challengeId?: number | null; modelId?: number | null }) =>
    request<T.PromptCheckJob>('POST', '/api/local/prompt_check', { body }),
  promptCheck: (id: string) => request<T.PromptCheckJob>('GET', `/api/local/prompt_check/${enc(id)}`),
  reviewerDecisions: () => request<T.ReviewerDecisions>('GET', '/api/local/calibration/reviewers'),
  technicalProblem: (sessionId: string, body: { kind: string; detail?: string; at?: string }) =>
    request<{ accepted: boolean }>('POST', `/api/buddy/sessions/${enc(sessionId)}/technical_problem`, {
      body,
      keepalive: true,
    }),
  technicalProblems: (sessionId: string) =>
    request<T.TechnicalProblemsResponse>('GET', `/api/local/sessions/${enc(sessionId)}/technical_problems`),
  transcriptCheck: (sessionId: string) =>
    request<T.TranscriptCheckResponse>('GET', `/api/local/sessions/${enc(sessionId)}/transcript_check`),
  audioTiming: (sessionId: string) =>
    request<T.AudioTimingResponse>('GET', `/api/local/sessions/${enc(sessionId)}/audio_timing`),
  turns: (sessionId: string, body: T.SubmitBuddyTurnBody) =>
    request<T.SubmitBuddyTurnResponse>('POST', `/api/buddy/sessions/${enc(sessionId)}/turns`, { body }),
  complete: (sessionId: string) =>
    request<T.CompleteBuddySessionResponse>('POST', `/api/buddy/sessions/${enc(sessionId)}/complete`),
  leave: (sessionId: string) =>
    request<T.LeaveBuddySessionResponse>('POST', `/api/buddy/sessions/${enc(sessionId)}/leave`),
  /** The page is closing or reloading: pause the interview so the candidate can come back. */
  disconnected: (sessionId: string) =>
    request<T.LeaveBuddySessionResponse>('POST', `/api/buddy/sessions/${enc(sessionId)}/leave`, {
      body: { reason: 'disconnected' },
      keepalive: true,
    }),
  proctoringEvent: (sessionId: string, body: T.SubmitProctoringEventBody) =>
    request<{ accepted: boolean }>(
      'POST',
      `/api/buddy/sessions/${enc(sessionId)}/proctoring_event`,
      { body }
    ),
  networkTelemetry: (sessionId: string, body: T.SubmitBuddyNetworkTelemetryBody) =>
    request<{ accepted: boolean }>(
      'POST',
      `/api/buddy/sessions/${enc(sessionId)}/network_telemetry`,
      { body }
    ),
  networkEnvironment: (sessionId: string, body: T.SubmitBuddyNetworkEnvironmentBody) =>
    request<{ accepted: boolean }>(
      'POST',
      `/api/buddy/sessions/${enc(sessionId)}/network_environment`,
      { body }
    ),
  liveness: (sessionId: string, body: T.SubmitBuddyLivenessBody) =>
    request<T.SubmitBuddyLivenessResponse>('POST', `/api/buddy/sessions/${enc(sessionId)}/liveness`, {
      body,
    }),
  faceSnapshot: (sessionId: string, body: T.SubmitBuddyFaceSnapshotBody) =>
    request<T.SubmitBuddyFaceSnapshotResponse>(
      'POST',
      `/api/buddy/sessions/${enc(sessionId)}/face_snapshot`,
      { body }
    ),
  screenSnapshot: (sessionId: string, body: T.SubmitBuddyScreenSnapshotBody) =>
    request<T.SubmitBuddyScreenSnapshotResponse>(
      'POST',
      `/api/buddy/sessions/${enc(sessionId)}/screen_snapshot`,
      { body }
    ),
  feedback: (sessionId: string, body: T.SubmitBuddyFeedbackBody) =>
    request<T.SubmitBuddyFeedbackResponse>('POST', `/api/buddy/sessions/${enc(sessionId)}/feedback`, {
      body,
    }),
  /** Local-only: full-session webcam+mic recording (webm), chunked via `append=true`. */
  uploadRecording: (sessionId: string, blob: Blob, append: boolean, filename: string) => {
    const fd = new FormData();
    fd.append('file', blob, filename);
    fd.append('filename', filename);
    if (append) fd.append('append', 'true');
    return request<unknown>('POST', `/api/buddy/sessions/${enc(sessionId)}/recording`, {
      formData: fd,
    });
  },
  claimGraph: (sessionId: string) =>
    request<T.GetBuddyClaimGraphResponse>('GET', `/api/buddy/sessions/${enc(sessionId)}/claim-graph`),

  // ── reviewer ──────────────────────────────────────────────────────────────
  reviewSessions: (query: T.ListBuddyReviewerSessionsQuery) =>
    request<T.ListBuddyReviewerSessionsResponse>('GET', '/api/buddy/review/sessions', {
      query: query as Query,
    }),
  reviewSession: (sessionId: string) =>
    request<any>('GET', `/api/buddy/review/sessions/${enc(sessionId)}`),
  reviewReport: (sessionId: string) =>
    request<any>('GET', `/api/buddy/review/sessions/${enc(sessionId)}/report`),
  reviewTranscript: (sessionId: string) =>
    request<any>('GET', `/api/buddy/review/sessions/${enc(sessionId)}/transcript`),
  reviewSummary: (sessionId: string) =>
    request<any>('GET', `/api/buddy/review/sessions/${enc(sessionId)}/summary`),
  reviewDispositions: (sessionId: string) =>
    request<any>('GET', `/api/buddy/review/sessions/${enc(sessionId)}/dispositions`),
  createDisposition: (sessionId: string, body: T.CreateBuddyDispositionBody) =>
    request<any>('POST', `/api/buddy/review/sessions/${enc(sessionId)}/dispositions`, { body }),
  reviewCost: (sessionId: string) => request<any>('GET', `/api/buddy/review/${enc(sessionId)}/cost`),
  reviewProfileSnapshot: (sessionId: string) =>
    request<any>('GET', `/api/buddy/review/${enc(sessionId)}/profile_snapshot`),
  reviewFaceSnapshots: (sessionId: string) =>
    request<any>('GET', `/api/buddy/review/sessions/${enc(sessionId)}/face_snapshots`),
  reviewRecording: (sessionId: string) =>
    request<any>('GET', `/api/buddy/review/sessions/${enc(sessionId)}/recording`),
  reviewDebug: (sessionId: string) =>
    request<any>('GET', `/api/buddy/review/sessions/${enc(sessionId)}/debug`),
  rescore: (body: T.RescoreBuddySessionsBody) =>
    request<T.RescoreBuddySessionsResponse>('POST', '/api/buddy/review/rescore', { body }),

  // ── admin: prompts + monitoring ──────────────────────────────────────────
  getBuddyAiPrompts: (body: T.GetBuddyAiPromptsListBody) =>
    request<any>('POST', '/api/admin/get_buddy_ai_prompts', { body }),
  createBuddyAiPrompt: (body: T.CreateBuddyAiPromptBody) =>
    request<any>('POST', '/api/admin/create_buddy_ai_prompt', { body }),
  updateBuddyAiPrompt: (body: T.UpdateBuddyAiPromptBody) =>
    request<any>('PUT', '/api/admin/update_buddy_ai_prompt', { body }),
  copyBuddyAiPrompts: (body: T.CopyBuddyAiPromptsBody) =>
    request<any>('POST', '/api/admin/copy_buddy_ai_prompts', { body }),
  getBuddyAiModels: () => request<any>('GET', '/api/admin/get_buddy_ai_models'),
  getBuddyChallengesForPrompts: () =>
    request<any>('POST', '/api/admin/get_buddy_challenges_for_prompts'),
  monitoringOverview: (body: T.MonitoringOverviewBody) =>
    request<any>('POST', '/api/admin/buddy/monitoring/overview', { body }),
};

/** Login helper: obtains a token from POST /api/local/login and stores it for `role`. */
export async function loginAs(
  body: T.LocalLoginBody,
  role: AuthRole,
  extra?: { email?: string; name?: string }
): Promise<AuthInfo> {
  // The login call itself is sent without a token.
  const res = await request<T.LocalLoginResponse>('POST', '/api/local/login', {
    body,
    noAuth: true,
  });
  const auth: AuthInfo = { token: res.token, userId: res.userId, admin: res.admin, ...extra };
  setAuth(auth, role);
  return auth;
}

/**
 * B6 Login page: admin sign-in through the same `/api/local/login` flow.
 * `password` is forwarded only when given (today's backend ignores unknown
 * fields; it is there for a credential check added server-side later).
 */
export async function loginAdmin(email: string, password?: string): Promise<AuthInfo> {
  const body = { email, admin: true, ...(password ? { password } : {}) } as T.LocalLoginBody;
  return loginAs(body, 'admin', { email });
}

/** B6: whether the backend runs with auth disabled (`/api/local/health` → `authDisabled`). */
export async function fetchAuthDisabled(): Promise<boolean | null> {
  try {
    const h = await request<T.LocalHealth>('GET', '/api/local/health', { noAuth: true });
    return typeof h?.authDisabled === 'boolean' ? h.authDisabled : null;
  } catch {
    return null;
  }
}

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  if (e instanceof Error) return e.message;
  return String(e);
}
