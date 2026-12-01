/** Monitoring overview types (copied from the Orval-generated client/core/vetting.ts). */
export type MonitoringOverviewResponseDtoDataFeedback = {
  totalResponses: number;
  totalRatings: number;
  avgRating?: number | null;
  distribution: MonitoringOverviewResponseDtoDataFeedbackDistributionItem[];
  topTags: MonitoringOverviewResponseDtoDataFeedbackTopTagsItem[];
  recentComments: MonitoringOverviewResponseDtoDataFeedbackRecentCommentsItem[];
};

export type MonitoringOverviewResponseDtoData = {
  range: MonitoringOverviewResponseDtoDataRange;
  generatedAt: string;
  tiles: MonitoringOverviewResponseDtoDataTiles;
  funnel: MonitoringOverviewResponseDtoDataFunnelItem[];
  costBreakdown: MonitoringOverviewResponseDtoDataCostBreakdownItem[];
  costTrend: MonitoringOverviewResponseDtoDataCostTrendItem[];
  costByJob: MonitoringOverviewResponseDtoDataCostByJobItem[];
  latencyTrendByModel: MonitoringOverviewResponseDtoDataLatencyTrendByModelItem[];
  latencyByCallType: MonitoringOverviewResponseDtoDataLatencyByCallTypeItem[];
  tokenUsage: MonitoringOverviewResponseDtoDataTokenUsageItem[];
  voiceLatency: MonitoringOverviewResponseDtoDataVoiceLatency;
  operationalIssues: MonitoringOverviewResponseDtoDataOperationalIssuesItem[];
  feedback: MonitoringOverviewResponseDtoDataFeedback;
};

export type MonitoringOverviewResponseDtoDataFeedbackRecentCommentsItem = {
  sessionId: string;
  rating?: number | null;
  comment: string;
  createdAt: string;
  matchingScoreDetailUrl: string;
};

export type MonitoringOverviewResponseDtoDataFeedbackTopTagsItem = {
  tag: string;
  count: number;
};

export type MonitoringOverviewResponseDtoDataFeedbackDistributionItem = {
  rating: number;
  count: number;
};

export type MonitoringOverviewResponseDtoDataOperationalIssuesItem = {
  category: string;
  count: number;
  description: string;
};

export type MonitoringOverviewResponseDtoDataVoiceLatencyCandidateAnswerBucketsItem =
  {
    key: string;
    label: string;
    count: number;
    pct: number;
  };

export type MonitoringOverviewResponseDtoDataVoiceLatencyTtsByProviderItem = {
  provider: string;
  turns: number;
  avgTtsGeneratedMs?: number | null;
  ttsCharacters: number;
  estimatedCostUsd: number;
};

export type MonitoringOverviewResponseDtoDataVoiceLatency = {
  avgTtsGeneratedMs?: number | null;
  avgTtsDeliveryMs?: number | null;
  avgAiToHumanMs?: number | null;
  p95AiToHumanMs?: number | null;
  avgHumanToAiMs?: number | null;
  p95HumanToAiMs?: number | null;
  p95TtsGeneratedMs?: number | null;
  ttsByProvider: MonitoringOverviewResponseDtoDataVoiceLatencyTtsByProviderItem[];
  candidateAnswerBuckets: MonitoringOverviewResponseDtoDataVoiceLatencyCandidateAnswerBucketsItem[];
  avgTurnsPerInterview?: number | null;
};

export type MonitoringOverviewResponseDtoDataTokenUsageItem = {
  callType: string;
  callCount: number;
  inputTokens: number;
  cachedTokens: number;
  outputTokens: number;
  inputCostUsd: number;
  outputCostUsd: number;
  totalCostUsd: number;
};

export type MonitoringOverviewResponseDtoDataLatencyByCallTypeItem = {
  callType: string;
  callCount: number;
  errorRate: number;
  cacheHitRate: number;
  p50Ms?: number | null;
  p95Ms?: number | null;
  avgMs?: number | null;
};

export type MonitoringOverviewResponseDtoDataLatencyTrendByModelItem = {
  date: string;
  model: string;
  avgMs: number;
  calls: number;
};

export type MonitoringOverviewResponseDtoDataCostByJobItem = {
  jobId?: number | null;
  sessionsStarted: number;
  sessionsCompleted: number;
  sessionsInProgress: number;
  totalCostUsd: number;
  avgCostPerSession: number;
};

export type MonitoringOverviewResponseDtoDataCostTrendItem = {
  date: string;
  sessions: number;
  totalCostUsd: number;
  avgCostPerSession: number;
};

export type MonitoringOverviewResponseDtoDataCostBreakdownItem = {
  surface: string;
  callsOrUnits: number;
  inputTokens?: number | null;
  cachedTokens?: number | null;
  outputTokens?: number | null;
  totalCostUsd: number;
  avgCostPerSession: number;
};

export type MonitoringOverviewResponseDtoDataFunnelItem = {
  key: string;
  label: string;
  count: number;
  instrumented: boolean;
};

export type MonitoringOverviewResponseDtoDataTiles = {
  sessionsCreated: number;
  sessionsStarted: number;
  sessionsRoomEntered: number;
  sessionsCompleted: number;
  sessionsInProgress: number;
  sessionsProcessing: number;
  sessionsAbandoned: number;
  sessionsFailed: number;
  completionRate: number;
  passCount: number;
  recruiterReviewCount: number;
  fraudOpsCount: number;
  passRate: number;
  avgDurationSeconds?: number | null;
  p75DurationSeconds?: number | null;
  avgCostUsd: number;
  totalCostUsd: number;
  scaffoldFallbackCount: number;
  feedbackSubmittedCount: number;
};

export type MonitoringOverviewResponseDtoDataRange = {
  from: string;
  to: string;
};

