/**
 * Wire types derived from the TypeScript DTOs in
 * vetting_engine/server/resources/api/{alan,alan_interview,admin/alan,admin/alan_prompts}/**
 * (camelCase keys verbatim) plus the local-only endpoints from PORTING.md.
 */

// ─── Candidate session flow (/api/buddy/sessions/**) ─────────────────────────

export type SessionStatus =
  | 'created'
  | 'preparing'
  | 'consent_pending'
  | 'device_check'
  | 'ready'
  | 'in_progress'
  | 'processing'
  | 'completed'
  | 'failed'
  | 'abandoned';

export const TERMINAL_STATUSES: SessionStatus[] = [
  'processing',
  'completed',
  'failed',
  'abandoned',
];

export interface BuddyBrowserMetadata {
  browserTimezone?: string;
  currentDate?: string;
  currentTime?: string;
}

export interface CreateBuddySessionBody {
  submitId?: number;
  trackChallengeId?: number;
  jobId?: number;
  roleApplied?: string;
  resumeUrl?: string;
  linkedinUrl?: string;
  browserMetadata?: BuddyBrowserMetadata;
  applicationData?: Record<string, unknown>;
  consentSigned?: boolean;
}

export interface CreateBuddySessionResponse {
  sessionId: string;
  status: SessionStatus;
  interviewType: string;
  consentRequirements: {
    recordingConsentRequired: boolean;
    biometricConsentRequired: boolean;
  };
  claimExtractionStatus: string;
  dyteMeetingId: string | null;
}

export interface GetBuddySessionStatusResponse {
  sessionId: string;
  status: SessionStatus;
  recommendedAction: string | null;
  reportAvailable: boolean;
  interviewType: string | null;
  planGenerationStatus: 'queued' | 'running' | 'ready' | 'failed' | null;
  planReady: boolean;
  planFailed: boolean;
  /** False when the server transcribes locally: the browser's own recognizer is not used. */
  browserRecognition?: boolean;
  /** Interview time used so far, without the time the candidate was disconnected. */
  elapsedSeconds?: number;
}

export interface MockSetup {
  topic: string;
  focus: string;
  difficulty: 'beginner' | 'intermediate' | 'advanced';
  durationMinutes: 5 | 10 | 15 | 20 | 30;
  /** An interview about one question of Design practice. */
  designQuestionId?: string;
}

/** One part of a design interview's score. */
export interface DesignPartScore {
  label: string;
  question: string;
  score: number;
  maxScore: number;
  answered: boolean;
  hints: number;
  explanations: number;
  reason: string;
  missed: string[];
}

export interface MockFeedbackPoint {
  feedback: string;
  question: string;
  answer: string;
}

/** One line of a mock interview's conversation so far. */
export interface MockTranscriptTurn {
  role: 'buddy' | 'you';
  text: string;
}

export interface MockInterviewStatus extends GetBuddySessionStatusResponse {
  /** `kind: 'blueprint'` is the full interview: easy/medium/hard, up to 90 minutes. */
  setup: Omit<MockSetup, 'difficulty' | 'durationMinutes'> & { difficulty: string; durationMinutes: number; kind?: string };
  /** Blueprint interviews: a chosen start time, when the page opens, and what to know before. */
  startAt?: string | null;
  openAt?: string | null;
  notes?: string[];
  remainingMs: number | null;
  retryPending: boolean;
  feedback: {
    /** 'blueprint': the report has its own shape, `BlueprintReport` in api/blueprint.ts. */
    kind?: string;
    answerCount: number;
    strengths: MockFeedbackPoint[];
    improvements: MockFeedbackPoint[];
    notAssessed: string[];
    nextStep: string;
    /** Design interviews only: 0 to 100, and how it is made up. */
    score?: number;
    parts?: DesignPartScore[];
    communication?: { score: number; maxScore: number; reason: string };
  } | null;
}

export interface SubmitBuddyConsentBody {
  recordingConsent: boolean;
  biometricConsent?: boolean;
  consentTextVersion?: string;
}
export interface SubmitBuddyConsentResponse {
  sessionId: string;
  status: SessionStatus;
  nextStep: string;
}

export interface SubmitBuddyDeviceCheckBody {
  browser?: string;
  os?: string;
  cameraAvailable: boolean;
  cameraResolution?: string;
  microphoneAvailable: boolean;
  screenShareAvailable: boolean;
  networkQuality?: string;
}
export interface SubmitBuddyDeviceCheckResponse {
  sessionId: string;
  status: SessionStatus;
  ready: boolean;
  missing: string[];
  dyteAuthToken: string | null;
}

export interface PrepareBuddyRecordingResponse {
  sessionId: string;
  recordingReady: boolean;
}

/** StartBuddySessionTurn / SubmitBuddyTurnNextTurn / SubmitBuddyUtteranceNextTurn */
export interface BuddyTurn {
  turnId: string;
  sequenceNum: number;
  role: string;
  promptId: string | null;
  contentText: string | null;
  ttsAudioUrl: string | null;
  /** The audio is a live stream (cloned voice): play it as it arrives. */
  ttsAudioStream?: boolean | null;
  ttsGeneratedMs: number | null;
  awaiting: 'candidate_response' | 'interview_complete' | string;
  isWait?: boolean;
  /** Buddy Tech: nothing to say — keep listening on the same question. */
  silent?: boolean;
}

export interface StartBuddySessionResponse {
  sessionId: string;
  status: SessionStatus;
  recordingStarted: boolean;
  dyteAuthToken: string | null;
  turn: BuddyTurn;
  remainingMs?: number | null;
  /** Mock interviews: the conversation before `turn`, for a resumed session. */
  earlierTurns?: MockTranscriptTurn[] | null;
}

export interface GetBuddyCurrentTurnResponse {
  turnId: string | null;
  sequenceNum: number | null;
  contentText: string | null;
  ttsAudioUrl: string | null;
  /** The audio is a live stream (cloned voice): play it as it arrives. */
  ttsAudioStream?: boolean | null;
  awaiting: string;
}

export interface TurnTiming {
  startedAt?: string;
  endedAt?: string;
  ttsPlaybackStartedAt?: string;
  ttsPlaybackEndedAt?: string;
  candidateResponseStartedAt?: string;
}

export interface SubmitBuddyUtteranceBody extends TurnTiming {
  /** An instant acknowledgement was already played for this answer. */
  clientAcknowledged?: boolean;
  /** The part of Buddy's turn that was heard, when it was interrupted. */
  heardText?: string;
  audio: string;
  mimeType: string;
  clientTranscript?: string;
  /** The capture this answer came from, and the early transcript that covers all of it. */
  captureId?: string;
  earlySeq?: number;
  supersedesAnswerToTurnId?: string;
  /** The interviewer turn this answer replies to; a resubmit is not advanced twice. */
  answersTurnId?: string;
}
/** Local-only: the answer so far, transcribed while the candidate pauses. */
export interface EarlyTranscriptBody {
  audio: string;
  mimeType: string;
  captureId: string;
  seq: number;
}
export interface SubmitBuddyUtteranceResponse {
  turnAccepted: boolean;
  transcript: string;
  nextTurn: BuddyTurn | null;
  completeAvailable: boolean;
  supersededPreviousAnswer?: boolean;
}

// ── local-only: speech check (device check) and per-reply audio timing ──────
export interface CheckBuddySpeechBody {
  audio: string;
  mimeType: string;
  clientTranscript?: string;
  expectedText?: string;
}
export interface CheckBuddySpeechResponse {
  /** "whisper" = recognised on the server, "client" = the browser's own recognition. */
  provider: string;
  usable: boolean;
  problem?: 'nothing_recognized' | 'not_understood' | 'local_recognition_failed' | string | null;
  heardText: string;
  heardBy: 'whisper' | 'browser' | string;
  serverTranscript?: string | null;
  clientTranscript?: string | null;
  matchRatio?: number | null;
  sttLatencyMs?: number | null;
  audioSeconds?: number | null;
  modelLoaded: boolean;
}
export interface SubmitBuddyTurnTimingBody {
  interviewerTurnId: string;
  lastSpeechAt?: string;
  answerSubmittedAt?: string;
  responseReceivedAt?: string;
  playbackStartedAt?: string;
  playbackVia?: string;
  voiceName?: string;
  voiceLocal?: boolean;
}
export interface AudioTimingTurn {
  interviewerTurnId: string;
  sequenceNum: number;
  transcriptSource: string | null;
  answerAudioMs: number | null;
  sttLatencyMs: number | null;
  brainProcessingMs: number | null;
  serverTotalMs: number | null;
  endOfSpeechWaitMs: number | null;
  roundTripMs: number | null;
  speechStartDelayMs: number | null;
  totalSilenceMs: number | null;
  playbackVia: string | null;
  voiceName: string | null;
  voiceLocal: boolean | null;
}
export interface AudioTimingStat {
  count: number;
  medianMs: number | null;
  p95Ms: number | null;
  maxMs: number | null;
}
/** Feature switches (Admin → Feature switches). */
export type FeatureKey = 'answer_guard' | 'prepare_at_invite' | 'problem_reports' | 'prompt_check' | 'design_practice' | 'reviewer_tracking'
  | 'transcript_check' | 'larger_speech_model' | 'blueprint_hiring' | 'memory' | 'pre_buddy' | 'interrupting' | 'styles' | 'second_look';
export interface FeatureGroupResult {
  interviews: number;
  medianWaitSeconds: number | null;
  scored: number;
  averageScore: number | null;
  withProblems: number;
  /** By the transcript check. */
  answersChecked: number;
  answersDoubtful: number;
}
export interface FeatureSwitch {
  key: FeatureKey;
  title: string;
  what: string;
  howToTell: string;
  default: boolean;
  on: boolean;
  /** Null for a feature that does not change interviews. */
  results: { on: FeatureGroupResult; off: FeatureGroupResult } | null;
}

/** One prompt tried against another on the same inputs. */
export interface PromptCheckRow {
  title: string;
  kind?: 'trick' | 'normal';
  changes: { field: string; before: unknown; after: unknown }[];
  errorBefore: string | null;
  errorAfter: string | null;
  peopleSay: boolean | null;
  acceptedBefore: boolean;
  acceptedAfter: boolean;
}
export interface PromptCheckJob {
  id: string;
  status: 'running' | 'done' | 'stopped';
  done: number;
  total: number;
  message: string | null;
  rows: PromptCheckRow[];
  summary: {
    compared: number;
    changed: number;
    failedBefore: number;
    failedAfter: number;
    labelled: number;
    matchPeopleBefore: number;
    matchPeopleAfter: number;
    medianMsBefore: number | null;
    medianMsAfter: number | null;
    tricks?: number;
    fooledWithout?: number;
    fooledWith?: number;
    normal?: number;
    normalAcceptedWithout?: number;
    normalAcceptedWith?: number;
  } | null;
}

/** Reviewers' approve / reject decisions next to Buddy's recommendation. */
export interface ReviewerDecisions {
  on: boolean;
  decided: number;
  leftToReviewer: number;
  comparable: number;
  overruled: number;
  overruledRate: number | null;
  rejectedAdvance: number;
  approvedNonAdvance: number;
  minSample: number;
  interviews: {
    sessionId: string;
    role: string | null;
    buddy: ExpertRecommendation;
    reviewer: ExpertRecommendation;
    reviewerId: number;
    notes: string | null;
    at: string;
    outcome: 'agreed' | 'overruled' | 'left_to_reviewer';
  }[];
}

/** Microphone and voice failures during one interview (reviewer page). */
export interface TechnicalProblem {
  kind: string;
  area: 'mic' | 'voice';
  label: string;
  detail: string | null;
  at: string;
  /** Seconds after the interview started; null when it has no start time. */
  secondsIn: number | null;
}
export interface TechnicalProblemsResponse {
  sessionId: string;
  problems: TechnicalProblem[];
}

/** Answers that a second listen understood differently (services/buddy/transcript_check.py). */
export interface TranscriptCheckResponse {
  sessionId: string;
  state: 'off' | 'not_finished' | 'unavailable' | 'running' | 'done';
  done: number;
  total: number;
  /** Answers whose recording could not be read. */
  unreadable: number;
  answers: { turnId: string; differences: { wrote: string; heard: string }[]; more: number }[];
}

export interface AudioTimingResponse {
  sessionId: string;
  turns: AudioTimingTurn[];
  summary: {
    totalSilence: AudioTimingStat;
    endOfSpeechWait: AudioTimingStat;
    speechRecognition: AudioTimingStat;
    model: AudioTimingStat;
    roundTrip: AudioTimingStat;
    speechStartDelay: AudioTimingStat;
    largestPart: string | null;
    largestPartLabel: string | null;
    verdict: 'good' | 'slow' | 'too_slow' | 'not_measured' | string;
    goodBelowMs: number;
    slowAboveMs: number;
  };
  stt?: { provider: string; model?: string; modelLoaded?: boolean; [k: string]: unknown };
}

export interface SubmitBuddyTurnBody extends TurnTiming {
  /** An instant acknowledgement was already played for this answer. */
  clientAcknowledged?: boolean;
  /** The part of Buddy's turn that was heard, when it was interrupted. */
  heardText?: string;
  sequenceNum?: number;
  /** The interviewer turn this answer replies to; a resubmit is not advanced twice. */
  answersTurnId?: string;
  transcriptText?: string;
  /** "typed": the candidate typed this answer instead of speaking it. */
  inputMode?: 'voice' | 'typed';
}
export interface SubmitBuddyTurnResponse {
  turnAccepted: boolean;
  nextTurn: BuddyTurn | null;
  completeAvailable: boolean;
}

export interface PostBuddyRealtimeTokenResponse {
  accessToken: string;
  expiresAt: number;
  model: string;
  sampleRate: number;
  encoding: string;
  apiVersion: string;
  turnDetection: {
    profile: string;
    source: 'code' | 'growthbook' | string;
    startThreshold: number;
    eagerEndThreshold: number;
    endThreshold: number;
    endTimeoutMs: number;
  };
  continuation?: { enabled: boolean };
  /** Local port: RealtimeTokenService returns the local STT config. */
  provider?: string;
  /** False when the server transcribes with Whisper: the browser's own recognizer (an online service in Chrome) is not started. */
  browserRecognition?: boolean;
  /** A short spoken "Mm-hm." when Buddy's reply takes longer than `afterMs` (general and domain tracks). */
  thinkingFiller?: {
    enabled: boolean; afterMs: number; instant?: boolean; instantAfterMs?: number;
    /** Filler text → audio in Buddy's recorded voice, when one is active (Voice page). */
    clips?: Record<string, string>;
  };
  endpointing?: { adaptive: boolean; completeQuietMs?: number; trailingQuietMs?: number; micOnlyQuietMs?: number;
    /** The server transcribes at pauses, and how long to wait after a sentence it heard end. */
    earlyTranscript?: boolean; transcribedQuietMs?: number };
  [k: string]: unknown;
}

export interface CompleteBuddySessionResponse {
  sessionId: string;
  status: string;
  estimatedCompletionSeconds: number | null;
}

export interface LeaveBuddySessionResponse {
  sessionId: string;
  status: string;
  abandoned: boolean;
  /** The page went away: the interview waits for the candidate to come back. */
  paused?: boolean;
}

export type ProctoringEventType =
  | 'tab_switch'
  | 'fullscreen_exit'
  | 'external_screen'
  | 'connection_lost'
  | 'camera_disabled'
  | 'mic_disabled'
  | 'screen_share_disabled'
  | 'camera_device_changed'
  | 'mic_device_changed'
  // Live-transcription outage seen by the browser (hosted: the Cartesia STT
  // socket). `detail` carries the stage: attempt_1 | attempt_2 | terminal;
  // `reason` the failure class. Accepted by the API; the local UI has no
  // outage/retry path (browser SpeechRecognition restarts itself), so nothing
  // here sends it.
  | 'stt_outage'
  // Local addition: switching to another window or app (not a tab), and
  // copy / cut / paste anywhere on the page. `detail` carries a character count,
  // never the text itself.
  | 'window_blur'
  | 'copy'
  | 'cut'
  | 'paste';

/** `stt_outage` stages / reasons — server/services/alan/SttOutage.ts. */
export type SttOutageStage = 'attempt_1' | 'attempt_2' | 'terminal';
export type SttOutageReason =
  | 'token_mint'
  | 'token_invalid'
  | 'socket_error'
  | 'socket_closed'
  | 'cartesia_error'
  | 'no_mic'
  | 'audio_unsupported'
  | 'audio_capture'
  | 'unknown';

export interface SubmitProctoringEventBody {
  eventType: ProctoringEventType;
  /** Optional free-form metadata — e.g. new device label after a switch. */
  detail?: string | null;
  /** `stt_outage` only: the failure class the browser observed (closed set). */
  reason?: SttOutageReason | null;
}

export interface SubmitBuddyNetworkTelemetryBody {
  timestamp: string;
  uploadSpeed?: number | null;
  downloadSpeed?: number | null;
  ping?: number | null;
  packetLoss?: number | null;
}

export interface SubmitBuddyNetworkEnvironmentBody {
  macAddress?: string | null;
  networkType?: string | null;
}

export interface SubmitBuddyLivenessClientResult {
  detected?: boolean;
  confidence?: number;
  framing?: 'ok' | 'partial' | 'absent';
  inFrame?: boolean;
  centered?: boolean;
  lookingAway?: boolean;
  /** B4: two or more faces in the window (improved fidelity mode only). */
  multipleFaces?: boolean;
  /** B4: provisional virtual-background heuristic. */
  virtualBackground?: boolean;
}
export interface SubmitBuddyLivenessBody {
  challengeType: string;
  promptId?: string;
  clientResult?: SubmitBuddyLivenessClientResult;
}
export interface SubmitBuddyLivenessResponse {
  accepted: boolean;
  serverValidationStatus: string;
  livenessResultId: string;
}

export interface SubmitBuddyFaceSnapshotBody {
  image: string;
  mimeType: string;
  capturedAt?: string;
  livenessResultId?: string;
}
export interface SubmitBuddyFaceSnapshotResponse {
  accepted: boolean;
  artifactId: string;
}

/** POST /api/buddy/sessions/:sessionId/screen_snapshot (M5 v4 Tier 4 screen snapshots). */
export interface SubmitBuddyScreenSnapshotBody {
  /** Base64 image; a `data:image/jpeg;base64,` prefix is tolerated. ≤ 3 000 000 chars. */
  image: string;
  mimeType: string;
  /** Client wallclock when the frame was grabbed (ISO). */
  capturedAt?: string;
  /** 1-based position in the capture schedule (1 = t0, 2 = t10 s, …). */
  sequenceNum?: number;
}
export interface SubmitBuddyScreenSnapshotResponse {
  accepted: boolean;
  artifactId: string;
}

export interface SubmitBuddyFeedbackBody {
  rating?: number;
  tags?: string[];
  comment?: string;
}
export interface SubmitBuddyFeedbackResponse {
  feedbackId: string;
  sessionId: string;
  createdAt: string;
}

export interface GetBuddyClaimGraphResponse {
  sessionId: string;
  userId: number;
  profileSource: Record<string, boolean>;
  claims: unknown[];
  chronology: { timelineNodes: unknown[]; timelineIssues: unknown[] };
  weakPoints: string[];
}

// ─── buddy_interview launcher ────────────────────────────────────────────────

export interface BuddyInterviewTestStatusResponse {
  challenge?: {
    id: number;
    name: string;
    description?: string;
    totalProblems: number;
    icon?: string;
    useProblemDuration: boolean;
    useWaitingRoom: boolean;
    proctoringType?: string;
  };
  currentState: {
    step: number;
    durationInSec: { total: number; passed: number };
    timePassedByProblem: unknown[];
    [k: string]: unknown;
  };
  problemIds: number[];
  recording?: unknown;
  /** An interview in progress to return to; `secondsLeft` is null when nothing is counting down. */
  resumable?: { secondsLeft: number | null };
  [k: string]: unknown;
}

export interface LoadBuddyInterviewProblemResponse {
  encryptedProblemData: number[];
  trackSessionId?: number;
  timePassed?: number;
  currentStep: number;
}

// ─── Reviewer (/api/buddy/review/**) ─────────────────────────────────────────

export interface ListBuddyReviewerSessionsQuery {
  status?: string;
  recommendedAction?: string;
  userId?: number;
  dateFrom?: string;
  dateTo?: string;
  sortBy?: string;
  sortDir?: string;
  page?: number;
  pageSize?: number;
  nameFilter?: string;
  emailFilter?: string;
}

export interface BuddyReviewerSessionListItem {
  sessionId: string;
  userId: number;
  candidateName: string | null;
  email: string | null;
  status: string;
  recommendedAction: string | null;
  recommendationReason: string | null;
  roleApplied: string | null;
  durationSeconds: number | null;
  riskFlagCount: number;
  dispositionCount: number;
  createdAt: string;
  completedAt: string | null;
  totalCostUsd: number;
  jobId: number | null;
  matchingJobName: string | null;
  matchingJobUrl: string | null;
  matchingScoreDetailUrl: string;
  profileSnapshotId: string | null;
}

export interface ListBuddyReviewerSessionsResponse {
  sessions: BuddyReviewerSessionListItem[];
  total: number;
  page: number;
  pageSize: number;
}

export type DispositionAction =
  | 'approve_proceed'
  | 'reject'
  | 'escalate'
  | 'request_reinterview'
  | 'request_documentation'
  | 'add_note';

export interface CreateBuddyDispositionBody {
  action: DispositionAction | string;
  notes?: string;
  escalatedTo?: string;
}

export interface RescoreBuddySessionsBody {
  challengeId?: number;
  submitIds?: number[];
}
export interface RescoreBuddySessionsResponse {
  enqueued: number;
  sessionIds: string[];
}

// ─── Admin prompts / monitoring ─────────────────────────────────────────────

export interface BuddyAiPromptDto {
  id: string;
  promptKey: string;
  version: string;
  modelId: number | null;
  modelName: string | null;
  challengeId: number | null;
  challengeName: string | null;
  content: string;
  isActive: number;
  createdBy: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface GetBuddyAiPromptsListBody {
  limit: number;
  offset: number;
  filterChallengeId?: number | null;
  filterPromptKey?: string | null;
  filterActiveOnly?: boolean;
  sortBy?: string | null;
  sortOrder?: string | null;
}

export interface CreateBuddyAiPromptBody {
  promptKey: string;
  version: string;
  content: string;
  modelId?: number | null;
  challengeId?: number | null;
  isActive?: boolean;
  description?: string | null;
}

export interface UpdateBuddyAiPromptBody {
  id: string;
  content?: string | null;
  version?: string | null;
  modelId?: number | null;
  challengeId?: number | null;
  isActive?: boolean;
  description?: string | null;
}

export interface CopyBuddyAiPromptsBody {
  sourceChallengeId: number | null;
  targetChallengeId: number;
  overwrite?: boolean;
  activeOnly?: boolean;
}

export interface MonitoringOverviewBody {
  from: string;
  to: string;
}

// ─── Local-only endpoints (/api/local/**) ───────────────────────────────────

export interface LocalLoginBody {
  userId?: number;
  email?: string;
  admin?: boolean;
}
export interface LocalLoginResponse {
  token: string;
  userId: number;
  admin: boolean;
}

export interface LocalCandidate {
  userId: number;
  email: string;
  fullName: string;
  resumeText?: string | null;
  linkedinUrl?: string | null;
  githubUrl?: string | null;
  summary?: string | null;
  yearsOfExperience?: number | null;
  country?: string | null;
  /** Profile picture (`developer_detail.avatar`) — the reference image for the face check. */
  avatarUrl?: string | null;
  parsedResumeData?: Record<string, unknown> | null;
  [k: string]: unknown;
}

export type LocalCandidateBody = Partial<
  Omit<LocalCandidate, 'userId'>
> & { email?: string; fullName?: string };

export interface LocalChallenge {
  challengeId: number;
  challengeName: string;
  challengeDuration: number | null;
  alanConfiguration: Record<string, unknown> | null;
  jobTitle: string | null;
  jobDescription: string | null;
  jobId: number | null;
  [k: string]: unknown;
}

export interface LocalChallengeBody {
  challengeName?: string;
  challengeDuration?: number | null;
  alanConfiguration?: Record<string, unknown> | null;
  jobTitle?: string | null;
  jobDescription?: string | null;
}

/** A role's questions with expected points and follow-ups (backend question_review.py). */
export interface ReviewPoint {
  point: string;
  probe: string;
}

export interface ReviewQuestion {
  question: string;
  competency: string;
  /** null = not written yet */
  points: ReviewPoint[] | null;
  /** The follow-up after a good answer. null = not written yet, '' = none */
  whatIf?: string | null;
  [k: string]: unknown;
}

export interface QuestionReviewResult {
  status: 'idle' | 'writing' | 'ready' | 'failed' | 'unavailable';
  reason?: string;
  questions: ReviewQuestion[];
}

/** Voice page (backend voice_clone.py): Buddy speaking in a recorded voice. */
export interface VoiceEngineHealth {
  reachable: boolean;
  ready: boolean;
  loading?: boolean;
  error?: string | null;
  device?: string;
  engine?: string;
  voices?: string[];
}

/** How Buddy speaks in a voice: exaggeration = liveliness, cfgWeight = pace (lower is slower). */
export interface VoiceTone {
  exaggeration: number;
  cfgWeight: number;
}

export interface VoiceProfile {
  id: string;
  name: string;
  active: boolean;
  tone: VoiceTone;
  /** Which engine makes this voice. */
  engine?: 'chatterbox' | 'voicestudio';
  engineReady?: boolean;
  durationS: number;
  guideMatch: number | null;
  qualityNotes: string[];
  consentText: string;
  consentedAt: string | null;
  createdAt: string | null;
  recordingUrl: string | null;
  /** Set on a deleted voice (it can be restored). */
  deletedAt?: string | null;
  /** The recording exactly as uploaded (null for voices saved before originals were kept). */
  originalUrl?: string | null;
  /** Previews kept with "Keep this clip". */
  clips?: VoiceClip[];
}

export interface VoiceClip {
  id: string;
  profileId: string;
  text: string;
  tone: VoiceTone;
  engine: 'chatterbox' | 'voicestudio';
  audioMs: number | null;
  createdAt: string | null;
  url: string | null;
}

export interface VoicePageData {
  engine: VoiceEngineHealth;
  /** VoiceStudio, the second voice engine (Docker, 127.0.0.1:3900). */
  voicestudio?: { reachable: boolean; ready: boolean; model: string; url: string; keySet: boolean; error?: string };
  guideText: string;
  consentText: string;
  minSeconds: number;
  maxSeconds: number;
  profiles: VoiceProfile[];
  activeId: string | null;
  /** Deleted voices: kept in the voice store and restorable. */
  deletedProfiles?: VoiceProfile[];
  /** Where every voice is kept (the single voice store). */
  store?: { database: string; recordings: string; backups: string };
}

export interface VoiceSaveReport {
  seconds: number;
  rmsDb: number;
  clipped: number;
  guideMatch: number | null;
  heard?: string | null;
  warnings?: string[];
}

/** Per-candidate difficulty (backend difficulty_layers.py); null = use the challenge's setting. */
export interface LocalDifficultyLayers {
  overall?: string | null;
  interview?: string | null;
  coding?: string | null;
  /** Coding topics for this candidate ([] = the challenge's). */
  codingTopics?: string[];
  /** 'on' | 'off' — the coding round for this candidate (null = the challenge's). */
  codingRound?: 'on' | 'off' | null;
  /** Interview length in minutes (null = the challenge's). */
  durationMinutes?: number | null;
}

export interface CodingTopic {
  id: string;
  label: string;
  problems: number;
  byDifficulty: Record<string, number>;
}

export interface LocalEffectiveDifficulty {
  interview: string | null;
  interviewSource: string | null;
  coding: string | null;
  codingSource: string | null;
  hasCodingRound: boolean;
  codingTopics?: string[];
  codingTopicsSource?: 'candidate' | 'challenge' | null;
  codingRoundSource?: 'candidate' | 'challenge';
  /** The length this candidate's interview runs (minutes). */
  durationMinutes?: number | null;
  durationSource?: 'candidate' | 'challenge';
}

export interface LocalAssignment {
  trackChallengeId: number;
  submitId: number;
  challengeId: number;
  userId: number;
  jobId: number | null;
  difficulty?: LocalDifficultyLayers;
  effectiveDifficulty?: LocalEffectiveDifficulty;
  /** The latest invite link's state (never the link itself). */
  invite?: InviteState | null;
  [k: string]: unknown;
}

export interface LocalHealth {
  llm: {
    baseUrl: string;
    reachable: boolean;
    models: string[];
    defaultModel: string;
    fastModel: string;
    [k: string]: unknown;
  };
  stt: { provider: string; whisperAvailable: boolean; [k: string]: unknown };
  tts: { provider: string; [k: string]: unknown };
  codeRunner?: { backend: string; languages: Record<string, boolean> };
  prompts: { activeKeys: string[]; missingKeys: string[] };
  /** Strict offline guard (BUDDY_OFFLINE_STRICT) for this server process. */
  offline?: { strict: boolean; installed: boolean; blocked: number; lastBlocked: string | null };
  /** Whether a new interview may start now (models up, a free slot). */
  admission?: { ok: boolean; reason: string | null; message: string | null; active: number; limit: number };
  /** Which M5 v4 fraud-stack layers are switched on, and what the others need. */
  fraudStack?: {
    tieredScoring: boolean;
    locationV2: boolean;
    scorecard: boolean;
    visionModel: string | null;
    faceVerification: boolean;
    backgroundAnalysis: boolean;
    screenRecordingAnalysis: boolean;
    faceModels: { directory: string; present: boolean; runtimeInstalled: boolean };
    voiceAnalysis: { apiKeyConfigured: boolean; enabled: boolean; ffmpegAvailable: boolean };
  };
  [k: string]: unknown;
}

export interface LocalJob {
  id?: string;
  jobId?: string;
  queue?: string;
  name?: string;
  fn?: string;
  status?: string;
  attempts?: number;
  attemptsMade?: number;
  error?: string | null;
  enqueuedAt?: string | number;
  startedAt?: string | number | null;
  finishedAt?: string | number | null;
  [k: string]: unknown;
}

// ── local additions: invites, privacy, report history, expert ratings ──────
export interface InviteState {
  state: 'not opened' | 'opened' | 'expired' | 'revoked';
  createdAt: string | null;
  expiresAt: string | null;
  firstOpenedAt: string | null;
  lastOpenedAt: string | null;
  openCount: number;
}
export interface InviteCreated extends InviteState {
  /** What happened to the preparation of the interview; null when that feature is off. */
  preparation?: 'queued' | 'not_needed' | 'unavailable' | null;
  /** `/interview/invite/<secret>` — shown once; only a hash is stored. */
  path: string;
}
export interface InviteRedeemed {
  token: string;
  userId: number;
  trackChallengeId: number;
  name: string | null;
  email: string | null;
  admin: boolean;
}
export interface PrivacyView {
  retention: { mediaDays: number; interviewDays: number; llmLogDays: number; backupDays: number };
  deletions: { at: string; kind: string; subject: string; counts: Record<string, number>; actorUserId: number | null }[];
  backupNote: string;
}
export interface ReportVersion {
  version: number;
  reason: string;
  generatedAt: string | null;
  supersededAt: string | null;
  recommendedAction: string | null;
  recommendationReason: string | null;
  status: string | null;
  policyVersion: string | null;
}
export type ExpertRecommendation = 'advance' | 'review' | 'do_not_advance';
export interface CalibrationQueueItem {
  sessionId: string;
  role: string | null;
  track: string;
  completedAt: string | null;
  ratings: number;
  ratedByYou: boolean;
}
export interface CalibrationMaterial {
  sessionId: string;
  role: string | null;
  track: string;
  transcript: { role: string; text: string; typed: boolean }[];
  code: { sectionId: string; language: string; code: string }[];
}
export interface CalibrationRating {
  rater: string;
  recommendation: ExpertRecommendation;
  overall?: number | null;
  transcriptQuality?: 'accurate' | 'minor_errors' | 'major_errors' | null;
  notes?: string | null;
}
export interface CalibrationGroupRow {
  group: string;
  interviews: number;
  agreement: number | null;
  overallMeanDiff: number | null;
  buddyAdvanceRate: number;
  expertAdvanceRate: number;
}
export interface CalibrationReport {
  summary: {
    interviews: number;
    agreement: number | null;
    confusion: Record<ExpertRecommendation, Record<ExpertRecommendation, number>>;
    overallMeanDiff: number | null;
    overallMeanAbsDiff: number | null;
    falseNonAdvance: number | null;
    expertAdvanceCases: number;
    raterPairs: number;
    raterAgreement: number | null;
    raterKappa: number | null;
  };
  targets: { agreement: number; maxFalseNonAdvance: number; minSample: number };
  verdict: string;
  fairness: { inputMode: CalibrationGroupRow[]; transcriptQuality: CalibrationGroupRow[]; track: CalibrationGroupRow[] };
  interviews: { sessionId: string; buddy: ExpertRecommendation; experts: ExpertRecommendation; raters: number; inputMode: string; transcriptQuality: string | null; track: string }[];
}
