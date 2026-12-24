import React, { useState, useRef, useEffect } from 'react';
import { useRouter } from '@/lib/router';
import {
  Tabs,
  Card,
  Tag,
  Space,
  Typography,
  Button,
  Alert,
  Spin,
  Form,
  Select,
  Input,
  List,
  Row,
  Col,
  message,
  Descriptions,
  Collapse,
  Statistic,
  Table,
  Tooltip,
  Image,
  Modal,
} from 'antd';
import {
  ArrowLeftOutlined,
  BugOutlined,
  CopyOutlined,
  DownloadOutlined,
  PlayCircleOutlined,
  PauseCircleOutlined,
  WarningOutlined,
  CheckCircleOutlined,
  ClockCircleOutlined,
} from '@ant-design/icons';
import { useQuery } from '@tanstack/react-query';
import { techApi } from '@/api/tech';
import { TechReviewTab } from './TechReviewTab';
import {
  useGetApiBuddyReviewSessionsSessionIdReport,
  useGetApiBuddyReviewSessionsSessionIdTranscript,
  useGetApiBuddyReviewSessionsSessionIdSummary,
  useGetApiBuddyReviewSessionsSessionIdDispositions,
  usePostApiBuddyReviewSessionsSessionIdDispositions,
  useGetApiBuddyReviewSessionIdCost,
  useGetApiBuddyReviewSessionsSessionIdFacesnapshots,
  usePostApiBuddyReviewRescore,
} from '@/api/compat';
import { customInstance } from '@/api/compat';
import { AudioTimingCard } from './AudioTimingCard';
import { AssessmentStatus } from './AssessmentStatus';
import { TechnicalProblems } from './TechnicalProblems';
import { DoubtfulAnswer, TranscriptCheckNote, useTranscriptCheck } from './TranscriptCheck';
import PageConstant from '@/lib/pageConstant';

const { Title, Text, Paragraph } = Typography;
const { TextArea } = Input;

const STATUS_TAG_COLOR: Record<string, string> = {
  verified: 'green',
  likely_true: 'cyan',
  unclear: 'orange',
  inconsistent: 'red',
  high_risk: 'error',
};

/**
 * Render an identifier as words. Handles both wire formats in play: the SC-3.0
 * report blob is camelCase (`roleCredibility`, `refusalOrEvasion`) while
 * alan_track_scores rows are snake_case (`role_credibility`).
 */
const humanise = (raw: string): string =>
  raw
    .replace(/_/g, ' ')
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/\s+/g, ' ')
    .trim();

// M5 SC-3.0 per-dimension verdict. This is the reviewer-facing signal; the 0-5
// score is a legacy projection kept for the numeric readers and is not shown.
const LABEL_TAG_COLOR: Record<string, string> = {
  PASS: 'green',
  UNCERTAIN: 'orange',
  CONCERNING: 'red',
};

// SC-3.0 fraud verdict → tag colour, mirroring the routing severity.
const VERDICT_TAG_COLOR: Record<string, string> = {
  REAL: 'green',
  UNCERTAIN: 'orange',
  FAKE: 'red',
  // Domain-expertise track (schema_version 'domain-1.0'): a competency
  // hire/no-hire, not a fraud verdict.
  PASS: 'green',
  FAIL: 'red',
};

/**
 * One dimension card: the SC-3.0 label, its reason bullets, and the verbatim
 * Buddy question that probed it. Pre-SC-3.0 rows have no label and fall back to
 * the numeric score + status badge they were written with.
 */
const DimensionCard: React.FC<{
  name: string;
  label?: string | null;
  reasonBullets?: string[] | null;
  evidenceQuestion?: string | null;
  /** Legacy fallback for rows scored before SC-3.0. */
  score?: number | null;
  status?: string | null;
  /** Marks jobDescriptionScore, which never affects the verdict. */
  informational?: boolean;
}> = ({
  name,
  label,
  reasonBullets,
  evidenceQuestion,
  score,
  status,
  informational,
}) => {
  const bullets = reasonBullets ?? [];
  return (
    <Card size="small">
      <Space direction="vertical" style={{ width: '100%' }} size={6}>
        <Space style={{ justifyContent: 'space-between', width: '100%' }}>
          <Space size={4}>
            <Text strong style={{ textTransform: 'capitalize' }}>
              {humanise(name)}
            </Text>
            {informational && (
              <Tooltip title="Informational only — never affects the verdict or routing.">
                <Tag style={{ fontSize: 10, margin: 0 }}>info</Tag>
              </Tooltip>
            )}
          </Space>
          {label ? (
            <Tag color={LABEL_TAG_COLOR[label] ?? 'default'}>{label}</Tag>
          ) : (
            <Space size={4}>
              {status && (
                <Tag color={STATUS_TAG_COLOR[status] ?? 'default'}>
                  {status.replace(/_/g, ' ')}
                </Tag>
              )}
              <Text strong>
                {score ?? '—'}
                <Text type="secondary">/5</Text>
              </Text>
            </Space>
          )}
        </Space>
        {bullets.length > 0 && (
          <ul style={{ margin: 0, paddingLeft: 18 }}>
            {bullets.map((b, i) => (
              <li key={i}>
                <Text style={{ fontSize: 12 }}>{b}</Text>
              </li>
            ))}
          </ul>
        )}
        {evidenceQuestion && (
          <div
            style={{
              borderLeft: '3px solid #d9d9d9',
              paddingLeft: 8,
              marginTop: 2,
            }}
          >
            <Text type="secondary" style={{ fontSize: 10, display: 'block' }}>
              PRIMARY PROBE
            </Text>
            <Text type="secondary" style={{ fontSize: 12 }}>
              {evidenceQuestion}
            </Text>
          </div>
        )}
      </Space>
    </Card>
  );
};

const SESSION_STATUS_COLOR: Record<string, string> = {
  created: 'default',
  consent_pending: 'default',
  device_check: 'default',
  ready: 'cyan',
  completed: 'green',
  processing: 'blue',
  in_progress: 'gold',
  failed: 'red',
  abandoned: 'default',
};

const ACTION_COLOR: Record<string, string> = {
  manual_trust_review: 'orange',
  fraud_ops_review: 'red',
  recruiter_review: 'blue',
  proceed_to_next_stage: 'green',
  followup_interview: 'purple',
  request_additional_documentation: 'default',
};

const CLASSIFICATION_COLOR: Record<string, string> = {
  specific: 'green',
  generic: 'default',
  contradictory: 'red',
  evasive: 'orange',
};

const DISPOSITION_ACTIONS = [
  { value: 'approve_proceed', label: 'Approve — proceed to next stage' },
  { value: 'recruiter_review', label: 'Route to recruiter review' },
  { value: 'manual_trust_review', label: 'Escalate to trust review' },
  { value: 'fraud_ops_review', label: 'Escalate to fraud ops' },
  { value: 'request_reinterview', label: 'Request re-interview' },
  { value: 'request_additional_documentation', label: 'Request documentation' },
  { value: 'reject', label: 'Reject candidate' },
  { value: 'add_note', label: 'Add note only' },
];

const formatDuration = (secs: number | null) => {
  if (secs == null) return '—';
  return `${Math.floor(secs / 60)}m ${secs % 60}s`;
};

const formatDate = (iso: string | null) => {
  if (!iso) return '—';
  return new Date(iso).toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
};

// ─── Session Overview Card ─────────────────────────────────────────────────

const SessionOverview: React.FC<{ sessionId: string }> = ({ sessionId }) => {
  const { data, isLoading } = useQuery(
    ['buddy-review-session', sessionId],
    () =>
      customInstance<any>({
        url: `/api/buddy/review/sessions/${sessionId}`,
        method: 'get',
      }),
    { retry: false }
  );
  const s = (data as any)?.data;

  if (isLoading) return <Spin size="small" />;
  if (!s) return null;

  return (
    <Card size="small" style={{ marginBottom: 16 }}>
      <Descriptions column={{ xs: 1, sm: 2, md: 3 }} size="small">
        <Descriptions.Item label="Candidate">
          <Text strong>{s.candidateName ?? `User #${s.userId}`}</Text>
        </Descriptions.Item>
        <Descriptions.Item label="Status">
          <Tag color={SESSION_STATUS_COLOR[s.status] ?? 'default'}>
            {s.status?.replace(/_/g, ' ')}
          </Tag>
        </Descriptions.Item>
        <Descriptions.Item label="Recommended Action">
          {s.recommendedAction ? (
            <Tag color={ACTION_COLOR[s.recommendedAction] ?? 'default'}>
              {s.recommendedAction.replace(/_/g, ' ')}
            </Tag>
          ) : (
            <Text type="secondary">—</Text>
          )}
        </Descriptions.Item>
        <Descriptions.Item label="Role">
          {s.roleApplied ?? <Text type="secondary">—</Text>}
        </Descriptions.Item>
        <Descriptions.Item label="Duration">
          <ClockCircleOutlined style={{ marginRight: 4 }} />
          {formatDuration(s.durationSeconds)}
        </Descriptions.Item>
        <Descriptions.Item label="Risk Flags">
          {s.riskFlagCount > 0 ? (
            <>
              <WarningOutlined style={{ color: '#ff4d4f', marginRight: 4 }} />
              {s.riskFlagCount}
            </>
          ) : (
            <Text type="secondary">0</Text>
          )}
        </Descriptions.Item>
        <Descriptions.Item label="Created">
          {formatDate(s.createdAt)}
        </Descriptions.Item>
        <Descriptions.Item label="Completed">
          {formatDate(s.completedAt)}
        </Descriptions.Item>
        {s.recommendationReason && (
          <Descriptions.Item label="Reason" span={3}>
            <Text type="secondary">{s.recommendationReason}</Text>
          </Descriptions.Item>
        )}
      </Descriptions>
    </Card>
  );
};

// ─── Report Tab ────────────────────────────────────────────────────────────

const ReportTab: React.FC<{ sessionId: string }> = ({ sessionId }) => {
  const { data, isLoading, isError } =
    useGetApiBuddyReviewSessionsSessionIdReport(sessionId, {
      query: { refetchInterval: (result) => result?.data?.status === 'processing' ? 3000 : false },
    });
  // Response: { success, data: { sessionId, status, recommendedAction, report: <JSON blob>, claims: BuddyClaim[], timeline: { nodes, issues } } }
  const respData = (data as any)?.data;
  // alan_final_reports.report, returned verbatim. SC-3.0 (schema_version 2.0)
  // is camelCase: { dims, fraudSignalsFound, evidencePerSignal,
  // candidateCorrectionsOfResume, finalVerdict, finalVerdictConfidence,
  // finalVerdictReasonBullets, routingDecision, flaggedConcerns,
  // candidateExperience, counterRulesApplied }.
  const reportBlob = respData?.report ?? {};
  // Pre-SC-3.0 blobs carry snake_case `track_scores` on the 0-5 rubric; the
  // DimensionCard falls back to score/status when there's no label.
  const trackScores = reportBlob?.trackScores ?? reportBlob?.track_scores ?? {};
  // Prompt's declared order, so the list reads the same across sessions;
  // anything unrecognised (a newer prompt revision) is appended.
  const FRAUD_SIGNAL_ORDER = [
    'refusalOrEvasion',
    'internalContradiction',
    'ownershipDenialOrAiUsage',
    'wildlyWrongDomain',
    'impossibleTimeline',
    'systematicIncoherence',
  ];
  const fraudSignals: string[] = [
    ...(reportBlob?.fraudSignalsFound ?? []),
  ].sort((a: string, b: string) => {
    const ia = FRAUD_SIGNAL_ORDER.indexOf(a);
    const ib = FRAUD_SIGNAL_ORDER.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
  });
  const evidencePerSignal: Record<string, string> =
    reportBlob?.evidencePerSignal ?? {};
  const resumeCorrections: string[] =
    reportBlob?.candidateCorrectionsOfResume ?? [];
  const verdictBullets: string[] = reportBlob?.finalVerdictReasonBullets ?? [];
  const counterRules: Array<{ rule: string; effect: string }> =
    reportBlob?.counterRulesApplied ?? [];
  const riskFlags = reportBlob?.risk_flags ?? [];
  // Domain-expertise track. The generic envelope above (verdict, routing,
  // dimension cards, concerns) renders unchanged for these sessions; this is
  // the rubric-specific block that has no equivalent on the fraud track.
  const domainAssessment = reportBlob?.domainAssessment ?? null;
  const domainAudit = reportBlob?.decisionAudit ?? null;
  const claimsItems = respData?.claims ?? [];
  const contradictions = respData?.timeline?.issues ?? [];

  if (isLoading) return <Spin />;
  if (isError)
    return (
      <Alert
        type="error"
        message="Report not yet available. Pipeline may still be processing."
      />
    );
  if (!respData) return <Text type="secondary">No report data yet.</Text>;

  return (
    <Space direction="vertical" style={{ width: '100%' }} size="large">
      {/* Final verdict + routing */}
      <Card>
        <Descriptions column={3} size="small">
          <Descriptions.Item label="Verdict">
            {reportBlob?.finalVerdict ? (
              <Tag
                color={VERDICT_TAG_COLOR[reportBlob.finalVerdict] ?? 'default'}
              >
                {reportBlob.finalVerdict}
              </Tag>
            ) : (
              <Text type="secondary">—</Text>
            )}
          </Descriptions.Item>
          <Descriptions.Item label="Routing">
            {respData.recommendedAction ? (
              <Tag color={ACTION_COLOR[respData.recommendedAction] ?? 'orange'}>
                {String(respData.recommendedAction).replace(/_/g, ' ')}
              </Tag>
            ) : (
              <Text type="secondary">—</Text>
            )}
          </Descriptions.Item>
          <Descriptions.Item label="Confidence">
            {typeof reportBlob?.finalVerdictConfidence === 'number' ? (
              `${(reportBlob.finalVerdictConfidence * 100).toFixed(0)}%`
            ) : (
              <Text type="secondary">—</Text>
            )}
          </Descriptions.Item>
        </Descriptions>
        {verdictBullets.length > 0 && (
          <ul style={{ margin: '8px 0 0', paddingLeft: 18 }}>
            {verdictBullets.map((b, i) => (
              <li key={i}>
                <Text style={{ fontSize: 13 }}>{b}</Text>
              </li>
            ))}
          </ul>
        )}
        {counterRules.length > 0 && (
          <div style={{ marginTop: 8 }}>
            <Text type="secondary" style={{ fontSize: 10, display: 'block' }}>
              DETERMINISTIC OVERRIDES
            </Text>
            {counterRules.map((r, i) => (
              <Text
                key={i}
                type="secondary"
                style={{ fontSize: 11, display: 'block' }}
              >
                {r.rule} — {r.effect}
              </Text>
            ))}
          </div>
        )}
      </Card>

      {/* Domain-expertise rubric: the gates that decide the verdict before any
          dimension rating is consulted, plus the scorer's own bullets. */}
      {domainAssessment && (
        <Card
          title={
            <Space>
              <Text strong>Domain expertise</Text>
              {reportBlob?.domain && reportBlob?.application ? (
                <Text type="secondary" style={{ fontSize: 12 }}>
                  {reportBlob.domain} · {reportBlob.application}
                </Text>
              ) : null}
            </Space>
          }
        >
          <Descriptions column={2} size="small">
            <Descriptions.Item label="Auto-disqualifiers">
              {domainAssessment.autoDisqualifiers?.anyTriggered ? (
                <Tag color="red">TRIGGERED</Tag>
              ) : (
                <Tag color="green">none</Tag>
              )}
            </Descriptions.Item>
            <Descriptions.Item label="Must-have signals">
              {domainAssessment.mustHaveSignals?.allPresent ? (
                <Tag color="green">all present</Tag>
              ) : (
                <Tag color="red">missing</Tag>
              )}
            </Descriptions.Item>
          </Descriptions>

          {(
            [
              ['under_five_years_experience', 'underFiveYearsExperience'],
              ['never_used_domain_application', 'neverUsedDomainApplication'],
              ['background_unrelated_to_domain', 'backgroundUnrelatedToDomain'],
            ] as Array<[string, string]>
          ).some(([, key]) => domainAssessment.autoDisqualifiers?.[key]) && (
            <Alert
              type="error"
              showIcon
              style={{ marginTop: 8 }}
              message={
                <Text strong>
                  {(
                    [
                      [
                        'under_five_years_experience',
                        'underFiveYearsExperience',
                      ],
                      [
                        'never_used_domain_application',
                        'neverUsedDomainApplication',
                      ],
                      [
                        'background_unrelated_to_domain',
                        'backgroundUnrelatedToDomain',
                      ],
                    ] as Array<[string, string]>
                  )
                    .filter(
                      ([, key]) => domainAssessment.autoDisqualifiers?.[key]
                    )
                    .map(([label]) => label)
                    .join(', ')}
                </Text>
              }
              description={
                domainAssessment.autoDisqualifiers?.explanation ? (
                  <Text style={{ fontSize: 12 }}>
                    {domainAssessment.autoDisqualifiers.explanation}
                  </Text>
                ) : undefined
              }
            />
          )}

          {!domainAssessment.mustHaveSignals?.allPresent && (
            <Alert
              type="warning"
              showIcon
              style={{ marginTop: 8 }}
              message={
                <Text strong>
                  {(
                    [
                      [
                        'background_related_to_domain',
                        'backgroundRelatedToDomain',
                      ],
                      [
                        'hands_on_familiarity_with_application',
                        'handsOnFamiliarityWithApplication',
                      ],
                      [
                        'described_complete_workflow_from_experience',
                        'describedCompleteWorkflowFromExperience',
                      ],
                    ] as Array<[string, string]>
                  )
                    .filter(
                      ([, key]) => !domainAssessment.mustHaveSignals?.[key]
                    )
                    .map(([label]) => label)
                    .join(', ')}
                </Text>
              }
              description={
                domainAssessment.mustHaveSignals?.explanation ? (
                  <Text style={{ fontSize: 12 }}>
                    {domainAssessment.mustHaveSignals.explanation}
                  </Text>
                ) : undefined
              }
            />
          )}

          {(domainAssessment.topStrengths ?? []).length > 0 && (
            <div style={{ marginTop: 12 }}>
              <Text type="secondary" style={{ fontSize: 10, display: 'block' }}>
                STRENGTHS
              </Text>
              <ul style={{ margin: '4px 0 0', paddingLeft: 18 }}>
                {(domainAssessment.topStrengths as string[]).map((b, i) => (
                  <li key={i}>
                    <Text style={{ fontSize: 13 }}>{b}</Text>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {(domainAssessment.notableTranscriptQuotes ?? []).length > 0 && (
            <div style={{ marginTop: 12 }}>
              <Text type="secondary" style={{ fontSize: 10, display: 'block' }}>
                EVIDENCE QUOTES
              </Text>
              <Space direction="vertical" size={2} style={{ width: '100%' }}>
                {(
                  domainAssessment.notableTranscriptQuotes as Array<{
                    stage: string;
                    stageLabel?: string;
                    quote: string;
                  }>
                ).map((q, i) => (
                  <Text key={i} style={{ fontSize: 12 }}>
                    <Text type="secondary">[{q.stageLabel || q.stage}]</Text> “
                    {q.quote}”
                  </Text>
                ))}
              </Space>
            </div>
          )}

          {domainAudit && domainAudit.agreed === false && (
            <Text
              type="secondary"
              style={{ fontSize: 11, display: 'block', marginTop: 12 }}
            >
              Scorer proposed “{domainAudit.llmDecision}”; the deterministic
              rule returned “{domainAudit.deterministicDecision}” and is what
              shipped.
            </Text>
          )}
        </Card>
      )}

      {/* Fraud signals found, with the scorer's quoted evidence */}
      {fraudSignals.length > 0 && (
        <div>
          <Title level={5}>Fraud Signals ({fraudSignals.length})</Title>
          <Space direction="vertical" style={{ width: '100%' }}>
            {fraudSignals.map((sig) => (
              <Alert
                key={sig}
                type="error"
                showIcon
                message={
                  <Text strong style={{ textTransform: 'capitalize' }}>
                    {humanise(sig)}
                  </Text>
                }
                description={
                  evidencePerSignal[sig] ? (
                    <Text style={{ fontSize: 12 }}>
                      {evidencePerSignal[sig]}
                    </Text>
                  ) : undefined
                }
              />
            ))}
          </Space>
        </div>
      )}

      {/* Candidate corrections of parser artifacts in the resume */}
      {resumeCorrections.length > 0 && (
        <div>
          <Title level={5}>Candidate Corrections of Resume</Title>
          <Space direction="vertical" style={{ width: '100%' }} size={2}>
            {resumeCorrections.map((c, i) => (
              <Text key={i} type="secondary" style={{ fontSize: 12 }}>
                • {c}
              </Text>
            ))}
          </Space>
        </div>
      )}

      {/* Per-dimension verdicts. SC-3.0 persists an object keyed by dimension;
          older blobs persisted an array of {dimension, score, ...}. Normalise
          to [key, dim] pairs so both render. */}
      {(Array.isArray(trackScores)
        ? trackScores.length
        : Object.keys(trackScores).length) > 0 && (
        <div>
          <Title level={5}>Dimensions</Title>
          <Row gutter={[12, 12]}>
            {(Array.isArray(trackScores)
              ? trackScores.map(
                  (d: any) => [d.dimension ?? '—', d] as [string, any]
                )
              : (Object.entries(trackScores) as [string, any][])
            ).map(([key, dim]: [string, any]) => (
              <Col xs={24} sm={12} key={key}>
                <DimensionCard
                  name={key}
                  label={dim.label}
                  reasonBullets={dim.reasonBullets ?? dim.reason_bullets}
                  evidenceQuestion={
                    dim.evidenceQuestion ?? dim.evidence_question
                  }
                  score={dim.score}
                  status={dim.status}
                  informational={
                    key === 'jobDescriptionScore' ||
                    key === 'job_description_score'
                  }
                />
              </Col>
            ))}
          </Row>
        </div>
      )}

      {/* Risk flags */}
      {riskFlags.length > 0 && (
        <div>
          <Title level={5}>Risk Flags ({riskFlags.length})</Title>
          <Space direction="vertical" style={{ width: '100%' }}>
            {riskFlags.map((flag: any, i: number) => (
              <Alert
                key={i}
                type={flag.severity === 'high' ? 'error' : 'warning'}
                message={
                  <>
                    <Text strong style={{ textTransform: 'capitalize' }}>
                      {(flag.flag ?? flag.type ?? 'risk flag').replace(
                        /_/g,
                        ' '
                      )}
                      :
                    </Text>{' '}
                    {flag.detail ?? flag.description ?? ''}
                  </>
                }
                showIcon
              />
            ))}
          </Space>
        </div>
      )}

      {/* Timeline issues (contradictions) */}
      {contradictions.length > 0 && (
        <div>
          <Title level={5}>
            Issues / Contradictions ({contradictions.length})
          </Title>
          <Space direction="vertical" style={{ width: '100%' }}>
            {contradictions.map((c: any, i: number) => (
              <Alert
                key={i}
                type="warning"
                message={
                  <>
                    <Text strong>{c.type?.replace(/_/g, ' ')}: </Text>
                    {c.description}
                  </>
                }
                description={c.severity ? `Severity: ${c.severity}` : undefined}
                showIcon
              />
            ))}
          </Space>
        </div>
      )}

      {/* Claims — grouped by category in accordions */}
      {claimsItems.length > 0 &&
        (() => {
          // Group by category, falling back to 'uncategorised'.
          const groups: Record<string, any[]> = {};
          claimsItems.forEach((claim: any) => {
            const cat =
              claim.category ?? claim.claimCategory ?? 'uncategorised';
            // eslint-disable-next-line security/detect-object-injection
            if (!groups[cat]) groups[cat] = [];
            // eslint-disable-next-line security/detect-object-injection
            groups[cat].push(claim);
          });
          const panels = Object.entries(groups).map(([cat, items]) => ({
            key: cat,
            label: (
              <Space>
                <Text strong style={{ textTransform: 'capitalize' }}>
                  {cat.replace(/_/g, ' ')}
                </Text>
                <Tag>{items.length}</Tag>
              </Space>
            ),
            children: (
              <List
                size="small"
                dataSource={items}
                renderItem={(claim: any) => (
                  <List.Item
                    extra={
                      claim.status && (
                        <Tag
                          color={STATUS_TAG_COLOR[claim.status] ?? 'default'}
                        >
                          {claim.status.replace(/_/g, ' ')}
                        </Tag>
                      )
                    }
                  >
                    <Space
                      direction="vertical"
                      size={0}
                      style={{ width: '100%' }}
                    >
                      <Text>
                        {claim.claimText ??
                          claim.text ??
                          claim.claim_text ??
                          '—'}
                      </Text>
                      {claim.subtype && (
                        <Text type="secondary" style={{ fontSize: 11 }}>
                          {claim.subtype.replace(/_/g, ' ')}
                          {claim.importance
                            ? ` · ${claim.importance} importance`
                            : ''}
                        </Text>
                      )}
                    </Space>
                  </List.Item>
                )}
              />
            ),
          }));

          return (
            <div>
              <Title level={5}>Claims ({claimsItems.length})</Title>
              <Collapse
                defaultActiveKey={panels.length === 1 ? [panels[0].key] : []}
              >
                {panels.map((panel) => (
                  <Collapse.Panel key={panel.key} header={panel.label}>
                    {panel.children}
                  </Collapse.Panel>
                ))}
              </Collapse>
            </div>
          );
        })()}
    </Space>
  );
};

// ─── Transcript Tab ────────────────────────────────────────────────────────

const TranscriptTab: React.FC<{ sessionId: string }> = ({ sessionId }) => {
  const { data, isLoading } =
    useGetApiBuddyReviewSessionsSessionIdTranscript(sessionId);
  const turns = (data as any)?.data?.turns ?? [];

  // Fetch cloud recording URL from the new /recording endpoint.
  const { data: recData } = useQuery(
    ['buddy-review-recording', sessionId],
    () =>
      customInstance<any>({
        url: `/api/buddy/review/sessions/${sessionId}/recording`,
        method: 'get',
      }),
    { retry: false }
  );
  const rec = (recData as any)?.data;
  const recordingUrl: string | null = rec?.recordingUrl ?? null;
  const recordingId: string | null = rec?.recordingId ?? null;
  const recordingStatus: string | null = rec?.recordingStatus ?? null;
  const dyteMeetingId: string | null = rec?.dyteMeetingId ?? null;
  const dyteRoomName: string | null = rec?.dyteRoomName ?? null;

  const videoRef = useRef<HTMLVideoElement>(null);
  const audioRef = useRef<HTMLAudioElement>(null);
  const [playingAudioUrl, setPlayingAudioUrl] = useState<string | null>(null);

  /** Seek the main video to `offsetMs` and play. */
  const seekTo = (offsetMs: number | null) => {
    if (!videoRef.current || offsetMs == null) return;
    videoRef.current.currentTime = offsetMs / 1000;
    // eslint-disable-next-line @typescript-eslint/no-empty-function
    videoRef.current.play().catch(() => {});
  };

  const toggleAudio = (url: string) => {
    if (!url) return;
    if (playingAudioUrl === url) {
      audioRef.current?.pause();
      setPlayingAudioUrl(null);
    } else {
      if (audioRef.current) {
        audioRef.current.src = url;
        // eslint-disable-next-line @typescript-eslint/no-empty-function
        audioRef.current.play().catch(() => {});
      }
      setPlayingAudioUrl(url);
    }
  };

  const fmtOffset = (ms: number) => {
    const s = Math.floor(ms / 1000);
    return `${Math.floor(s / 60)
      .toString()
      .padStart(2, '0')}:${(s % 60).toString().padStart(2, '0')}`;
  };

  const check = useTranscriptCheck(sessionId);

  if (isLoading) return <Spin />;
  if (!turns.length)
    return <Text type="secondary">No transcript available yet.</Text>;

  return (
    <Space direction="vertical" style={{ width: '100%' }} size="large">
      {/* ── Dyte meeting / recording info ── */}
      <Card
        title="Dyte Recording Info"
        size="small"
        extra={
          dyteMeetingId && (
            <Button
              type="link"
              size="small"
              href={`https://app.dyte.io/o/meetings/${dyteMeetingId}`}
              target="_blank"
            >
              Open in Dyte →
            </Button>
          )
        }
      >
        <Descriptions size="small" column={{ xs: 1, sm: 2 }}>
          <Descriptions.Item label="Meeting ID">
            {dyteMeetingId ? (
              <Text copyable code style={{ fontSize: 12 }}>
                {dyteMeetingId}
              </Text>
            ) : (
              <Text type="secondary">—</Text>
            )}
          </Descriptions.Item>
          <Descriptions.Item label="Room Name">
            {dyteRoomName ? (
              <Text copyable code style={{ fontSize: 12 }}>
                {dyteRoomName}
              </Text>
            ) : (
              <Text type="secondary">—</Text>
            )}
          </Descriptions.Item>
          <Descriptions.Item label="Recording ID">
            {recordingId ? (
              <Text copyable code style={{ fontSize: 12 }}>
                {recordingId}
              </Text>
            ) : (
              <Text type="secondary">—</Text>
            )}
          </Descriptions.Item>
          <Descriptions.Item label="Recording Status">
            {recordingStatus ? (
              <Tag
                color={
                  recordingStatus === 'UPLOADED'
                    ? 'green'
                    : recordingStatus === 'RECORDING'
                    ? 'blue'
                    : recordingStatus === 'UPLOADING'
                    ? 'orange'
                    : 'default'
                }
              >
                {recordingStatus}
              </Tag>
            ) : (
              <Text type="secondary">No recording row found</Text>
            )}
          </Descriptions.Item>
        </Descriptions>
      </Card>

      {/* ── Cloud recording player ── */}
      {recordingUrl ? (
        <Card title="Interview Recording" size="small">
          <video
            ref={videoRef}
            src={recordingUrl}
            controls
            style={{ width: '100%', borderRadius: 8, maxHeight: 480 }}
          />
        </Card>
      ) : (
        <Alert
          type="warning"
          message="Video not yet available"
          description={
            recordingId
              ? `Recording ID ${recordingId} found (status: ${
                  recordingStatus ?? 'unknown'
                }) but no playback URL yet. Dyte uploads asynchronously — check back shortly.`
              : 'No recording row found in vetting_video_recording. The Dyte meeting may not have been created or the recording webhook has not fired yet.'
          }
          showIcon
        />
      )}

      <TranscriptCheckNote check={check} />

      {/* ── Q&A pairs with video clip links ── */}
      <audio
        ref={audioRef}
        onEnded={() => setPlayingAudioUrl(null)}
        style={{ display: 'none' }}
      />
      <List
        dataSource={turns}
        renderItem={(turn: any) => {
          const isInterviewer = turn.role === 'interviewer';
          const contentText = isInterviewer
            ? turn.questionText ?? turn.contentText
            : turn.answerText ?? turn.contentText;
          const hasOffset = turn.episodeVideoOffsetMs != null;

          return (
            <List.Item
              style={{
                background: isInterviewer ? 'var(--buddy-subtle)' : 'var(--buddy-surface)',
                borderRadius: 8,
                marginBottom: 4,
                padding: '8px 16px',
              }}
            >
              <List.Item.Meta
                avatar={
                  <div
                    style={{
                      width: 32,
                      height: 32,
                      borderRadius: '50%',
                      background: isInterviewer ? '#262626' : '#1677ff',
                      color: '#fff',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      fontWeight: 700,
                      fontSize: 12,
                    }}
                  >
                    {isInterviewer ? 'B' : 'C'}
                  </div>
                }
                title={
                  <Space wrap>
                    <Text strong>{isInterviewer ? 'Buddy' : 'Candidate'}</Text>
                    {turn.episodeLabel && (
                      <Text type="secondary" style={{ fontSize: 11 }}>
                        · {turn.episodeLabel}
                      </Text>
                    )}
                    {turn.classification && (
                      <Tag
                        color={
                          CLASSIFICATION_COLOR[turn.classification] ?? 'default'
                        }
                        style={{ fontSize: 11 }}
                      >
                        {turn.classification}
                      </Tag>
                    )}
                    {/* Video clip seek button */}
                    {hasOffset && recordingUrl && (
                      <Button
                        type="link"
                        size="small"
                        icon={<PlayCircleOutlined />}
                        onClick={() => seekTo(turn.episodeVideoOffsetMs)}
                        style={{ padding: 0, height: 'auto', fontSize: 11 }}
                      >
                        {fmtOffset(turn.episodeVideoOffsetMs)}
                      </Button>
                    )}
                    {hasOffset && !recordingUrl && (
                      <Text type="secondary" style={{ fontSize: 11 }}>
                        ⏱ {fmtOffset(turn.episodeVideoOffsetMs)}
                      </Text>
                    )}
                  </Space>
                }
                description={
                  <Space direction="vertical" size={2}>
                    <Text>{contentText}</Text>
                    {!isInterviewer && <DoubtfulAnswer check={check} turnId={turn.turnId} />}
                    {turn.audioPlaybackUrl && (
                      <Button
                        type="link"
                        size="small"
                        icon={
                          playingAudioUrl === turn.audioPlaybackUrl ? (
                            <PauseCircleOutlined />
                          ) : (
                            <PlayCircleOutlined />
                          )
                        }
                        onClick={() => toggleAudio(turn.audioPlaybackUrl)}
                        style={{ padding: 0, height: 'auto', fontSize: 12 }}
                      >
                        {playingAudioUrl === turn.audioPlaybackUrl
                          ? 'Pause audio'
                          : 'Play audio'}
                      </Button>
                    )}
                  </Space>
                }
              />
            </List.Item>
          );
        }}
      />

      {/* VE-5037 — face snapshots grid below the Q&A transcript. */}
      <FaceSnapshotsSection sessionId={sessionId} />
    </Space>
  );
};

// ─── Cost Panel ────────────────────────────────────────────────────────────

function fmtUsd(n: number | null | undefined): string {
  if (n == null) return '—';
  if (n < 0.01) return `$${n.toFixed(4)}`;
  if (n < 100) return `$${n.toFixed(2)}`;
  return `$${n.toFixed(0)}`;
}

const CostPanel: React.FC<{ sessionId: string }> = ({ sessionId }) => {
  const { data, isLoading } = useGetApiBuddyReviewSessionIdCost(sessionId);
  const cost = (data as any)?.data;
  if (isLoading || !cost) return null;
  const breakdown = (cost.breakdown ?? []) as Array<{
    surface: string;
    callsOrUnits: number;
    inputTokens: number | null;
    cachedTokens: number | null;
    outputTokens: number | null;
    totalCostUsd: number;
  }>;
  return (
    <Card title="Cost breakdown (this session)" size="small">
      <Row gutter={16} style={{ marginBottom: 16 }}>
        {/* `formatter` bypasses antd Statistic's Intl.NumberFormat path;
            pre-formatted strings like "$0.0042" can crash it. */}
        <Col xs={12} md={6}>
          <Statistic
            title="Total"
            value={0}
            formatter={() => fmtUsd(cost.totalCostUsd)}
          />
        </Col>
        <Col xs={12} md={6}>
          <Statistic
            title="Brain LLM"
            value={0}
            formatter={() => fmtUsd(cost.brainCostUsd)}
          />
        </Col>
        <Col xs={12} md={6}>
          <Statistic
            title="Voice (STT + TTS)"
            value={0}
            formatter={() => fmtUsd(cost.voiceCostUsd)}
          />
        </Col>
        <Col xs={12} md={6}>
          <Statistic
            title="Recording (RTK)"
            value={0}
            formatter={() => fmtUsd(cost.recordingCostUsd)}
          />
        </Col>
      </Row>
      <Table
        size="small"
        rowKey="surface"
        pagination={false}
        dataSource={breakdown}
        columns={[
          {
            title: (
              <Tooltip title="Surface = which billable line generated the cost. brain:* are LLM calls by call_type. voice:* and recording:* are session-duration based (STT/TTS/RTK).">
                <span>Surface</span>
              </Tooltip>
            ),
            dataIndex: 'surface',
          },
          {
            title: 'Calls / Units',
            dataIndex: 'callsOrUnits',
            align: 'right',
            render: (v: number) => (v == null ? '—' : v.toLocaleString()),
          },
          {
            title: 'Input tok',
            dataIndex: 'inputTokens',
            align: 'right',
            render: (v: number | null) =>
              v == null ? '—' : v.toLocaleString(),
          },
          {
            title: 'Cached tok',
            dataIndex: 'cachedTokens',
            align: 'right',
            render: (v: number | null) =>
              v == null ? '—' : v.toLocaleString(),
          },
          {
            title: 'Output tok',
            dataIndex: 'outputTokens',
            align: 'right',
            render: (v: number | null) =>
              v == null ? '—' : v.toLocaleString(),
          },
          {
            title: 'Cost',
            dataIndex: 'totalCostUsd',
            align: 'right',
            render: (v: number) => <Text strong>{fmtUsd(v)}</Text>,
          },
        ]}
      />
    </Card>
  );
};

// ─── Scorecard Tab (M5 v4 fraud stack) ─────────────────────────────────────
// Local addition: the hosted build leaves the M5 v2.x scorecard to the brain
// team's own reviewer UI. Here it is rendered from the persisted report blob
// (`report.scorecard`, plus the `tier4` / `locationV2` blocks it was written
// from), so the fraud-stack output is visible without a second tool.

const SCORECARD_VERDICT_COLOR: Record<string, string> = {
  REAL: 'green',
  UNCERTAIN: 'gold',
  FAKE: 'red',
  INCOMPLETE: 'default',
  FRAUD: 'red',
  SUSPICIOUS: 'gold',
};

const TIER4_CHECK_NAMES: Record<string, string> = {
  identity: 'Face verification',
  curtain: 'Background analysis',
  video: 'Screen recording analysis',
  audio: 'Voice analysis',
};

function evidenceRefText(ref: any): string {
  if (typeof ref === 'string') return ref;
  if (!ref || typeof ref !== 'object') return '';
  const q = typeof ref.q === 'string' ? ref.q : '';
  const excerpt = typeof ref.excerpt === 'string' ? ref.excerpt : '';
  return [q, excerpt ? `“${excerpt}”` : ''].filter(Boolean).join(' — ');
}

function EvidenceRefs({ refs }: { refs: any }) {
  const items = (Array.isArray(refs) ? refs : []).map(evidenceRefText).filter(Boolean);
  if (items.length === 0) return null;
  return (
    <div style={{ marginTop: 4 }}>
      {items.map((t, i) => (
        <div key={i}>
          <Text type="secondary" style={{ fontSize: 12 }}>
            {t}
          </Text>
        </div>
      ))}
    </div>
  );
}

const ScorecardTab: React.FC<{ sessionId: string }> = ({ sessionId }) => {
  const { data, isLoading } = useGetApiBuddyReviewSessionsSessionIdReport(sessionId, {
    query: { refetchInterval: (result) => {
      const report = result?.data;
      return report?.status === 'processing' || report?.report?.narrativeStatus === 'generating' ? 3000 : false;
    } },
  });
  const report = (data as any)?.data?.report ?? null;

  if (isLoading) return <Spin />;
  if (!report) return <Text type="secondary">Report not available yet.</Text>;

  const card = report.scorecard ?? null;
  const tier4 = report.tier4 ?? null;
  const locationV2 = report.locationV2 ?? null;
  const shortCircuit = report.tiered?.shortCircuit ?? null;
  const pendingRescore = report.narrativeStatus === 'pending_rescore';
  const generating = report.narrativeStatus === 'generating';

  const generatingNotice = generating && (
    <Alert type="info" showIcon message="The decision is ready. Buddy is preparing the written scorecard." />
  );

  if (!card && !tier4 && !locationV2) {
    if (generating) return generatingNotice;
    return (
      <Alert
        type="info"
        showIcon
        message="No scorecard for this session"
        description={
          <>
            The scorecard, the deep-media checks and the location check run on the tiered scoring path when
            their prompts are active (<Text code>m5_scorer_summary</Text>, <Text code>m5_location_extractor</Text>,{' '}
            <Text code>m5_tier4_face</Text>, <Text code>m5_tier4_curtain</Text>, <Text code>m5_tier4_video</Text>).
            Domain-expertise sessions use their own scoring and never produce one.
            {pendingRescore ? ' The scorecard call failed for this run — use Rescore to try again.' : ''}
          </>
        }
      />
    );
  }

  const overview = card?.overview ?? {};
  const fraud = card?.top_cards?.fraud_assessment ?? {};
  const concerns: any[] = Array.isArray(card?.concerns_list) ? card.concerns_list : [];
  const assessments: any[] = Array.isArray(card?.interview_assessments) ? card.interview_assessments : [];
  const bullets: string[] = Array.isArray(overview.candidate_summary_bullets)
    ? overview.candidate_summary_bullets
    : [];
  const provenance = card?._provenance ?? null;
  const pipelines = tier4?.pipelines ?? {};

  return (
    <Space direction="vertical" style={{ width: '100%' }} size="large">
      {generatingNotice}
      {pendingRescore && (
        <Alert
          type="warning"
          showIcon
          message="Scorecard pending rescore"
          description="The scorecard call failed for this run. The verdict is unaffected; the report shows claim-derived text until a rescore succeeds."
        />
      )}
      {shortCircuit && (
        <Alert
          type="info"
          showIcon
          message={`Interview incomplete (${shortCircuit}) — later scoring steps, media checks and the location check were skipped.`}
        />
      )}

      {card && (
        <Card
          title="Scorecard"
          size="small"
          extra={
            provenance ? (
              <Text type="secondary" style={{ fontSize: 12 }}>
                {provenance.model} · prompt {provenance.promptVersion}
              </Text>
            ) : null
          }
        >
          <Descriptions column={{ xs: 1, sm: 2, md: 4 }} size="small">
            <Descriptions.Item label="Result">
              <Tag color={SCORECARD_VERDICT_COLOR[overview.result] ?? 'default'}>{overview.result ?? '—'}</Tag>
            </Descriptions.Item>
            <Descriptions.Item label="Recommended action">{overview.recommended_action ?? '—'}</Descriptions.Item>
            <Descriptions.Item label="Fraud severity">{overview.fraud_severity ?? '—'}</Descriptions.Item>
            <Descriptions.Item label="Mean score">
              {overview.mean_score != null ? `${overview.mean_score}/5` : '—'}
            </Descriptions.Item>
          </Descriptions>
          {overview.headline_reason ? (
            <Paragraph style={{ marginTop: 8, marginBottom: 8 }}>
              <Text strong>{overview.headline_reason}</Text>
            </Paragraph>
          ) : null}
          {bullets.length > 0 && (
            <ul style={{ margin: '8px 0 0', paddingLeft: 20 }}>
              {bullets.map((b, i) => (
                <li key={i}>{b}</li>
              ))}
            </ul>
          )}
          {overview.candidate_summary ? (
            <Paragraph type="secondary" style={{ marginTop: 8, marginBottom: 0 }}>
              {overview.candidate_summary}
            </Paragraph>
          ) : null}
          {Array.isArray(provenance?.verdictFieldsSnapped) && provenance.verdictFieldsSnapped.length > 0 && (
            <Alert
              style={{ marginTop: 8 }}
              type="warning"
              showIcon
              message={`The model disagreed with the locked verdict; corrected: ${provenance.verdictFieldsSnapped.join(', ')}`}
            />
          )}
        </Card>
      )}

      {card && (fraud.one_line || (Array.isArray(fraud.concerns) && fraud.concerns.length > 0)) && (
        <Card
          title={
            <>
              Fraud assessment{' '}
              {fraud.severity_label ? (
                <Tag color={SCORECARD_VERDICT_COLOR[fraud.severity_label] ?? 'default'}>{fraud.severity_label}</Tag>
              ) : null}
            </>
          }
          size="small"
        >
          {fraud.one_line ? <Paragraph>{fraud.one_line}</Paragraph> : null}
          <List
            size="small"
            dataSource={Array.isArray(fraud.concerns) ? fraud.concerns : []}
            locale={{ emptyText: 'No fraud concerns' }}
            renderItem={(c: any) => (
              <List.Item style={{ display: 'block' }}>
                <Space size={6} wrap>
                  {c?.pattern ? <Tag>{c.pattern}</Tag> : null}
                  {c?.signal_type ? (
                    <Tag color={c.signal_type === 'hard' ? 'red' : 'blue'}>{c.signal_type}</Tag>
                  ) : null}
                  <Text>{c?.observation}</Text>
                </Space>
                {c?.why_concerning ? (
                  <div>
                    <Text type="secondary">{c.why_concerning}</Text>
                  </div>
                ) : null}
                <EvidenceRefs refs={c?.evidence_refs} />
              </List.Item>
            )}
          />
        </Card>
      )}

      {concerns.length > 0 && (
        <Card title="Concerns" size="small">
          <List
            size="small"
            dataSource={concerns}
            renderItem={(c: any) => (
              <List.Item style={{ display: 'block' }}>
                <Space size={6} wrap>
                  <Tag
                    color={
                      c?.severity_icon === 'high'
                        ? 'red'
                        : c?.severity_icon === 'medium'
                        ? 'gold'
                        : c?.severity_icon === 'info'
                        ? 'blue'
                        : 'default'
                    }
                  >
                    {c?.severity_icon ?? 'note'}
                  </Tag>
                  <Text strong>{c?.title}</Text>
                  {c?.related_dimension ? <Text type="secondary">({c.related_dimension})</Text> : null}
                </Space>
                {c?.description ? <div>{c.description}</div> : null}
                <EvidenceRefs refs={c?.evidence_refs} />
              </List.Item>
            )}
          />
        </Card>
      )}

      {assessments.length > 0 && (
        <Card title="Interview assessments" size="small">
          <Table
            size="small"
            pagination={false}
            rowKey={(r: any, i) => `${r?.category_key ?? 'row'}-${i}`}
            dataSource={assessments}
            columns={[
              { title: 'Category', dataIndex: 'category_key', width: 180 },
              {
                title: 'Label',
                dataIndex: 'label',
                width: 120,
                render: (v: string) =>
                  v ? <Tag color={v === 'PASS' ? 'green' : v === 'CONCERNING' ? 'red' : 'gold'}>{v}</Tag> : '—',
              },
              { title: 'Score', dataIndex: 'score', width: 70 },
              {
                title: 'Assessment',
                render: (_: unknown, r: any) => (
                  <>
                    <div>{r?.summary_bullet}</div>
                    {r?.why_concerning_bullet ? <Text type="secondary">{r.why_concerning_bullet}</Text> : null}
                    <EvidenceRefs refs={r?.evidence_refs} />
                  </>
                ),
              },
            ]}
          />
        </Card>
      )}

      {tier4 && (
        <Card
          title={
            <>
              Deep-media checks{' '}
              <Tag color={SCORECARD_VERDICT_COLOR[tier4.overallVerdict] ?? 'default'}>{tier4.overallVerdict}</Tag>
            </>
          }
          size="small"
        >
          {tier4.overallReason ? <Paragraph type="secondary">{tier4.overallReason}</Paragraph> : null}
          <Table
            size="small"
            pagination={false}
            rowKey="key"
            dataSource={Object.keys(TIER4_CHECK_NAMES).map((key) => ({ key, ...(pipelines[key] ?? {}) }))}
            columns={[
              { title: 'Check', dataIndex: 'key', width: 220, render: (k: string) => TIER4_CHECK_NAMES[k] ?? k },
              { title: 'Verdict', dataIndex: 'verdict', width: 200, render: (v: string) => <Tag>{v ?? '—'}</Tag> },
              {
                title: 'Evidence',
                render: (_: unknown, r: any) => (
                  <>
                    <div>{r?.evidence}</div>
                    {typeof r?.framesFlagged === 'number' && typeof r?.framesTotal === 'number' ? (
                      <Text type="secondary">
                        {r.framesFlagged} of {r.framesTotal} frames flagged
                      </Text>
                    ) : null}
                    {r?.adaFaceSim != null ? (
                      <Text type="secondary"> Face similarity {Number(r.adaFaceSim).toFixed(3)}</Text>
                    ) : null}
                    {r?.gptReasoning ? (
                      <div>
                        <Text type="secondary">{r.gptReasoning}</Text>
                      </div>
                    ) : null}
                  </>
                ),
              },
            ]}
          />
        </Card>
      )}

      {locationV2 && (
        <Card
          title={
            <>
              Location check{' '}
              <Tag color={locationV2.problem ? 'gold' : 'green'}>{locationV2.problem ?? 'CLEAN'}</Tag>
            </>
          }
          size="small"
        >
          {locationV2.narrative ? <Paragraph>{locationV2.narrative}</Paragraph> : null}
          <Descriptions column={{ xs: 1, sm: 2, md: 4 }} size="small">
            <Descriptions.Item label="Profile country">{locationV2.profileCountry ?? '—'}</Descriptions.Item>
            <Descriptions.Item label="Candidate said">
              {locationV2.candidateSaidCountry ?? '—'}
              {locationV2.candidateSaidCity ? ` (${locationV2.candidateSaidCity})` : ''}
            </Descriptions.Item>
            <Descriptions.Item label="Device country">{locationV2.deviceCountry ?? '—'}</Descriptions.Item>
            <Descriptions.Item label="Browser timezone">{locationV2.browserTimezone ?? '—'}</Descriptions.Item>
          </Descriptions>
          {locationV2.candidateSaidVerbatim ? (
            <Text type="secondary">“{locationV2.candidateSaidVerbatim}”</Text>
          ) : null}
        </Card>
      )}

      {card?.reviewer_notes ? (
        <Card title="Reviewer notes" size="small">
          <Paragraph style={{ marginBottom: 0 }}>{card.reviewer_notes}</Paragraph>
        </Card>
      ) : null}
    </Space>
  );
};

// ─── Summary Tab ───────────────────────────────────────────────────────────

const SummaryTab: React.FC<{ sessionId: string }> = ({ sessionId }) => {
  const { data, isLoading } =
    useGetApiBuddyReviewSessionsSessionIdSummary(sessionId);
  // Response: { success, data: { sessionId, summaryData: { overview, risk_flags, track_scores,
  //   contradictions, qa_breakdown, key_concerns, key_highlights, integrity_signals (object),
  //   claims_assessment, reviewer_followups, timeline_issues }, generatedAt } }
  const s = (data as any)?.data?.summaryData;

  if (isLoading) return <Spin />;
  if (!s) return <Text type="secondary">Summary not available yet.</Text>;

  const overview = s.overview ?? {};
  const intSig = s.integrity_signals ?? {}; // object, not array
  const riskFlags = s.risk_flags ?? [];
  const contradictions = s.contradictions ?? [];
  const trackScores = s.track_scores ?? [];
  const qaBreakdown = s.qa_breakdown ?? [];
  const keyConcerns = s.key_concerns ?? [];
  const keyHighlights = s.key_highlights ?? [];
  const claimsAssmt = s.claims_assessment ?? [];
  const followups = s.reviewer_followups ?? [];

  return (
    <Space direction="vertical" style={{ width: '100%' }} size="large">
      {/* Key Highlights — surfaced early so reviewer sees positives upfront */}
      {keyHighlights.length > 0 && (
        <Card
          title={
            <>
              <CheckCircleOutlined
                style={{ color: '#52c41a', marginRight: 6 }}
              />
              Key Highlights
            </>
          }
          size="small"
          style={{ borderColor: '#b7eb8f' }}
        >
          <List
            size="small"
            dataSource={keyHighlights}
            renderItem={(h: string) => (
              <List.Item style={{ padding: '4px 0' }}>
                <Text type="success">
                  <CheckCircleOutlined /> {h}
                </Text>
              </List.Item>
            )}
          />
        </Card>
      )}

      {/* Cost breakdown for this session */}
      <CostPanel sessionId={sessionId} />

      {/* Overview */}
      {Object.keys(overview).length > 0 && (
        <Card title="Overview" size="small">
          <Descriptions column={{ xs: 1, sm: 2, md: 3 }} size="small">
            {overview.result && (
              <Descriptions.Item label="Result">
                <Tag color={overview.result === 'pass' ? 'green' : 'red'}>
                  {overview.result.toUpperCase()}
                </Tag>
              </Descriptions.Item>
            )}
            {overview.mean_score != null && (
              <Descriptions.Item label="Mean Score">
                <Text strong>{overview.mean_score}</Text>
                <Text type="secondary">/5</Text>
              </Descriptions.Item>
            )}
            {overview.recommended_action && (
              <Descriptions.Item label="Recommendation">
                <Tag
                  color={ACTION_COLOR[overview.recommended_action] ?? 'orange'}
                >
                  {String(overview.recommended_action).replace(/_/g, ' ')}
                </Tag>
              </Descriptions.Item>
            )}
            {overview.duration_seconds != null && (
              <Descriptions.Item label="Duration">
                {formatDuration(overview.duration_seconds)}
              </Descriptions.Item>
            )}
            {overview.interview_type && (
              <Descriptions.Item label="Type">
                {overview.interview_type.replace(/_/g, ' ')}
              </Descriptions.Item>
            )}
            {overview.interview_date && (
              <Descriptions.Item label="Date">
                {formatDate(overview.interview_date)}
              </Descriptions.Item>
            )}
            {overview.recommendation_reason && (
              <Descriptions.Item label="Reason" span={3}>
                <Text type="secondary">{overview.recommendation_reason}</Text>
              </Descriptions.Item>
            )}
          </Descriptions>
        </Card>
      )}

      {/* Integrity signals (object shape) */}
      {(intSig.high_severity_contradictions > 0 ||
        intSig.high_severity_timeline_issues > 0) && (
        <Card title="Integrity Signals" size="small">
          <Descriptions column={3} size="small">
            <Descriptions.Item label="High Contradictions">
              <Text
                type={
                  intSig.high_severity_contradictions > 0
                    ? 'danger'
                    : 'secondary'
                }
              >
                {intSig.high_severity_contradictions ?? 0}
              </Text>
            </Descriptions.Item>
            <Descriptions.Item label="High Timeline Issues">
              <Text
                type={
                  intSig.high_severity_timeline_issues > 0
                    ? 'danger'
                    : 'secondary'
                }
              >
                {intSig.high_severity_timeline_issues ?? 0}
              </Text>
            </Descriptions.Item>
            {intSig.avg_response_delay_seconds != null && (
              <Descriptions.Item label="Avg Response Delay">
                {intSig.avg_response_delay_seconds}s
              </Descriptions.Item>
            )}
          </Descriptions>
        </Card>
      )}

      {/* Risk flags */}
      {riskFlags.length > 0 && (
        <div>
          <Title level={5}>Risk Flags ({riskFlags.length})</Title>
          <Space direction="vertical" style={{ width: '100%' }}>
            {riskFlags.map((f: any, i: number) => (
              <Alert
                key={i}
                type={
                  f.severity === 'high'
                    ? 'error'
                    : f.severity === 'medium'
                    ? 'warning'
                    : 'info'
                }
                message={
                  <>
                    <Text strong>{f.flag?.replace(/_/g, ' ')}: </Text>
                    {f.detail}
                  </>
                }
                showIcon
              />
            ))}
          </Space>
        </div>
      )}

      {/* Contradictions */}
      {contradictions.length > 0 && (
        <div>
          <Title level={5}>Contradictions ({contradictions.length})</Title>
          <Space direction="vertical" style={{ width: '100%' }}>
            {contradictions.map((c: any, i: number) => (
              <Alert
                key={i}
                type={c.severity === 'high' ? 'error' : 'warning'}
                message={
                  <>
                    <Text strong>{c.type?.replace(/_/g, ' ')}: </Text>
                    {c.description}
                  </>
                }
                showIcon
              />
            ))}
          </Space>
        </div>
      )}

      {/* Per-dimension verdicts, from alan_track_scores rows. */}
      {trackScores.length > 0 && (
        <div>
          <Title level={5}>Dimensions</Title>
          <Row gutter={[12, 12]}>
            {trackScores.map((t: any, i: number) => (
              <Col xs={24} sm={12} key={i}>
                <DimensionCard
                  name={t.dimension ?? '—'}
                  label={t.label}
                  reasonBullets={t.reason_bullets}
                  evidenceQuestion={t.evidence_question}
                  score={t.score}
                  status={t.status}
                  informational={t.dimension === 'job_description_score'}
                />
              </Col>
            ))}
          </Row>
        </div>
      )}

      {/* Key Concerns */}
      {keyConcerns.length > 0 && (
        <div>
          <Title level={5}>Key Concerns</Title>
          <List
            size="small"
            dataSource={keyConcerns}
            renderItem={(c: string) => (
              <List.Item style={{ padding: '4px 0' }}>
                <Text type="danger">
                  <WarningOutlined /> {c}
                </Text>
              </List.Item>
            )}
          />
        </div>
      )}

      {/* Claims assessment */}
      {claimsAssmt.length > 0 && (
        <div>
          <Title level={5}>Claims Assessment</Title>
          <List
            size="small"
            bordered
            dataSource={claimsAssmt}
            renderItem={(c: any) => (
              <List.Item
                extra={
                  c.status && (
                    <Tag color={STATUS_TAG_COLOR[c.status] ?? 'default'}>
                      {c.status.replace(/_/g, ' ')}
                    </Tag>
                  )
                }
              >
                <Space>
                  {c.category && <Tag>{c.category}</Tag>}
                  <Text>{c.claim_text}</Text>
                </Space>
              </List.Item>
            )}
          />
        </div>
      )}

      {/* Reviewer followups */}
      {followups.length > 0 && (
        <Card title="Recommended Follow-ups" size="small">
          <List
            size="small"
            dataSource={followups}
            renderItem={(f: string, i: number) => (
              <List.Item>
                <Text>
                  {i + 1}. {f}
                </Text>
              </List.Item>
            )}
          />
        </Card>
      )}
    </Space>
  );
};

// ─── Q&A Tab ──────────────────────────────────────────────────────────────

const QATab: React.FC<{ sessionId: string }> = ({ sessionId }) => {
  const { data, isLoading } =
    useGetApiBuddyReviewSessionsSessionIdSummary(sessionId);
  const s = (data as any)?.data?.summaryData;
  const qaBreakdown = s?.qa_breakdown ?? [];

  if (isLoading) return <Spin />;
  if (!qaBreakdown.length)
    return <Text type="secondary">Q&A breakdown not yet available.</Text>;

  return (
    <Space direction="vertical" style={{ width: '100%' }} size="small">
      {qaBreakdown.map((qa: any, i: number) => (
        <Card key={i} size="small">
          <Space direction="vertical" style={{ width: '100%' }} size={4}>
            <Space style={{ justifyContent: 'space-between', width: '100%' }}>
              <Text type="secondary" style={{ fontSize: 11 }}>
                Q{qa.question_number ?? i + 1}
                {qa.duration_ms != null &&
                  ` · ${Math.round(qa.duration_ms / 1000)}s`}
              </Text>
              {qa.classification && (
                <Tag
                  color={CLASSIFICATION_COLOR[qa.classification] ?? 'default'}
                  style={{ fontSize: 11 }}
                >
                  {qa.classification}
                </Tag>
              )}
            </Space>
            <Paragraph strong style={{ marginBottom: 4, marginTop: 2 }}>
              {qa.question_text}
            </Paragraph>
            <Paragraph type="secondary" style={{ marginBottom: 0 }}>
              {qa.answer_summary}
            </Paragraph>
          </Space>
        </Card>
      ))}
    </Space>
  );
};

// ─── Disposition Tab ───────────────────────────────────────────────────────

const DispositionTab: React.FC<{ sessionId: string }> = ({ sessionId }) => {
  const { data: dispositionsData, isLoading } =
    useGetApiBuddyReviewSessionsSessionIdDispositions(sessionId);
  // Response: { success, data: { sessionId, dispositions: [...] } }
  const dispositions = (dispositionsData as any)?.data?.dispositions ?? [];
  const [form] = Form.useForm();

  const mutation = usePostApiBuddyReviewSessionsSessionIdDispositions({
    mutation: {
      onSuccess: () => {
        message.success('Disposition recorded.');
        form.resetFields();
      },
      onError: () => {
        void message.error('Failed to submit disposition.');
      },
    },
  });

  const handleSubmit = (values: any) => {
    mutation.mutate({
      sessionId,
      data: {
        action: values.action,
        notes: values.notes,
        escalatedTo: values.escalated_to,
      },
    });
  };

  return (
    <Row gutter={24}>
      {/* Form */}
      <Col xs={24} md={10}>
        <Card title="Submit Disposition" size="small">
          <Form form={form} layout="vertical" onFinish={handleSubmit}>
            <Form.Item
              name="action"
              label="Action"
              rules={[{ required: true, message: 'Select an action' }]}
            >
              <Select
                placeholder="Select an action…"
                options={DISPOSITION_ACTIONS}
              />
            </Form.Item>
            <Form.Item
              noStyle
              shouldUpdate={(prev, cur) => prev.action !== cur.action}
            >
              {({ getFieldValue }) =>
                [
                  'escalate',
                  'fraud_ops_review',
                  'manual_trust_review',
                ].includes(getFieldValue('action')) ? (
                  <Form.Item name="escalated_to" label="Escalate to">
                    <Select
                      options={[
                        { value: 'fraud_ops_team', label: 'Fraud Ops' },
                        { value: 'trust_team', label: 'Trust Team' },
                        { value: 'recruiter_team', label: 'Recruiter Team' },
                      ]}
                    />
                  </Form.Item>
                ) : null
              }
            </Form.Item>
            <Form.Item name="notes" label="Notes (optional)">
              <TextArea rows={3} placeholder="Add context or observations…" />
            </Form.Item>
            <Button
              type="primary"
              htmlType="submit"
              loading={mutation.isLoading}
              block
            >
              Submit Disposition
            </Button>
          </Form>
        </Card>
      </Col>

      {/* History */}
      <Col xs={24} md={14}>
        <Title level={5}>History</Title>
        {isLoading ? (
          <Spin />
        ) : dispositions.length === 0 ? (
          <Text type="secondary">No dispositions yet.</Text>
        ) : (
          <List
            dataSource={[...dispositions].reverse()}
            renderItem={(d: any) => (
              <List.Item>
                <List.Item.Meta
                  avatar={
                    <CheckCircleOutlined
                      style={{ color: '#52c41a', fontSize: 18, marginTop: 4 }}
                    />
                  }
                  title={
                    <Space>
                      <Tag>{d.action?.replace(/_/g, ' ')}</Tag>
                      <Text type="secondary" style={{ fontSize: 11 }}>
                        {d.createdAt
                          ? new Date(d.createdAt).toLocaleString()
                          : ''}
                      </Text>
                    </Space>
                  }
                  description={
                    <Space direction="vertical" size={0}>
                      {d.notes && <Text>{d.notes}</Text>}
                      {d.escalatedTo && (
                        <Text type="secondary">→ {d.escalatedTo}</Text>
                      )}
                    </Space>
                  }
                />
              </List.Item>
            )}
          />
        )}
      </Col>
    </Row>
  );
};

// ─── Debug Tab ─────────────────────────────────────────────────────────────

const CLF_COLOR: Record<string, string> = {
  specific: 'green',
  tooGeneric: 'orange',
  scopeMismatch: 'orange',
  ownershipUnclear: 'orange',
  metricUnverified: 'orange',
  knowledgeThin: 'orange',
  departureVague: 'orange',
  dateConflict: 'red',
  gapOrOverlap: 'red',
  inconsistent: 'red',
  evasive: 'red',
  unclear: 'default',
  generic: 'orange',
  contradictory: 'red',
};

const CLF_LABEL: Record<string, string> = {
  specific: 'Specific',
  tooGeneric: 'Too Generic',
  scopeMismatch: 'Scope Mismatch',
  ownershipUnclear: 'Ownership Unclear',
  metricUnverified: 'Metric Unverified',
  knowledgeThin: 'Knowledge Thin',
  departureVague: 'Departure Vague',
  dateConflict: 'Date Conflict',
  gapOrOverlap: 'Gap / Overlap',
  inconsistent: 'Inconsistent',
  evasive: 'Evasive',
  unclear: 'Unclear',
  generic: 'Generic',
  contradictory: 'Contradictory',
};

function copyJson(obj: unknown) {
  navigator.clipboard?.writeText(JSON.stringify(obj, null, 2)).catch(() => {});
}

function JsonBlock({
  data,
  label,
  maxHeight = 400,
}: {
  data: unknown;
  label?: string;
  maxHeight?: number;
}) {
  return (
    <div style={{ position: 'relative' }}>
      {label && (
        <Typography.Text
          type="secondary"
          style={{ fontSize: 11, display: 'block', marginBottom: 4 }}
        >
          {label}
        </Typography.Text>
      )}
      <pre
        style={{
          background: '#141414',
          color: '#d4d4d4',
          padding: '10px 12px',
          borderRadius: 6,
          fontSize: 11,
          lineHeight: 1.6,
          overflow: 'auto',
          maxHeight,
          margin: 0,
          border: '1px solid #303030',
        }}
      >
        {JSON.stringify(data, null, 2)}
      </pre>
      <Button
        size="small"
        icon={<CopyOutlined />}
        onClick={() => copyJson(data)}
        style={{
          position: 'absolute',
          top: label ? 22 : 6,
          right: 6,
          fontSize: 10,
          opacity: 0.7,
        }}
      />
    </div>
  );
}

function ms(val: number | null | undefined, fallback = '—') {
  return val != null ? `${val}ms` : fallback;
}
function fmt(iso: string | null | undefined) {
  return iso ? new Date(iso).toLocaleTimeString() : '—';
}

// ── Turn Timeline ────────────────────────────────────────────────────────────

function TurnTimeline({ turns, planJson }: { turns: any[]; planJson: any }) {
  const stageMap: Record<string, any> = {};
  if (planJson?.stages) {
    for (const s of planJson.stages) stageMap[s.stage_id] = s;
  }

  // Group paired: each interviewer turn followed by the candidate turn
  const pairs: Array<{ interviewer: any; candidate: any | null }> = [];
  let i = 0;
  while (i < turns.length) {
    const t = turns[i];
    if (t.role === 'interviewer') {
      const next = turns[i + 1];
      pairs.push({
        interviewer: t,
        candidate: next?.role === 'candidate' ? next : null,
      });
      i += next?.role === 'candidate' ? 2 : 1;
    } else {
      pairs.push({ interviewer: null, candidate: t });
      i++;
    }
  }

  return (
    <Space direction="vertical" style={{ width: '100%' }} size={12}>
      {pairs.map((pair, idx) => {
        const { interviewer: q, candidate: a } = pair;
        const eval_ = a?.evaluation;
        const clf = eval_?.classification ?? a?.answerClassification;
        const stage =
          stageMap[
            eval_?.stageId ?? q?.promptId?.split('_').slice(1, 3).join('_')
          ];
        const stageLabel =
          eval_?.stageId ?? q?.episodeLabel ?? `Turn ${idx + 1}`;

        return (
          <Card
            key={idx}
            size="small"
            style={{ borderRadius: 8 }}
            title={
              <Space style={{ width: '100%', justifyContent: 'space-between' }}>
                <Space>
                  <Typography.Text strong style={{ fontSize: 12 }}>
                    Exchange {idx + 1}
                  </Typography.Text>
                  {stageLabel && (
                    <Tag style={{ fontSize: 10 }}>{stageLabel}</Tag>
                  )}
                  {eval_?.branchFired && (
                    <Tag color="purple" style={{ fontSize: 10 }}>
                      {eval_.branchFired}
                    </Tag>
                  )}
                </Space>
                {clf && (
                  <Tag
                    color={CLF_COLOR[clf] ?? 'default'}
                    style={{ fontWeight: 600 }}
                  >
                    {CLF_LABEL[clf] ?? clf}
                  </Tag>
                )}
              </Space>
            }
          >
            <Space direction="vertical" style={{ width: '100%' }} size={8}>
              {/* Question */}
              {q && (
                <div
                  style={{
                    background: 'var(--buddy-subtle)',
                    borderRadius: 6,
                    padding: '8px 12px',
                    borderLeft: '3px solid #595959',
                  }}
                >
                  <Typography.Text
                    type="secondary"
                    style={{ fontSize: 10, display: 'block', marginBottom: 2 }}
                  >
                    BUDDY · seq {q.sequenceNum} · TTS {ms(q.ttsGeneratedMs)} gen
                    · {ms(q.ttsDeliveryMs)} delivery
                    {q.promptId && ` · prompt: ${q.promptId}`}
                  </Typography.Text>
                  <Typography.Text>
                    {q.contentText ?? <i style={{ color: '#999' }}>No text</i>}
                  </Typography.Text>
                  {stage && (
                    <div style={{ marginTop: 4 }}>
                      <Typography.Text
                        type="secondary"
                        style={{ fontSize: 10 }}
                      >
                        Stage type: {stage.stage_type} · Target claim:{' '}
                        {stage.target_claim ?? 'none'}
                      </Typography.Text>
                    </div>
                  )}
                </div>
              )}

              {/* Answer */}
              {a && (
                <div
                  style={{
                    background: 'var(--buddy-tint-info)',
                    borderRadius: 6,
                    padding: '8px 12px',
                    borderLeft: '3px solid #1677ff',
                  }}
                >
                  <Typography.Text
                    type="secondary"
                    style={{ fontSize: 10, display: 'block', marginBottom: 2 }}
                  >
                    CANDIDATE · seq {a.sequenceNum}
                    {a.responseStartLatencyMs != null &&
                      ` · response latency: ${ms(a.responseStartLatencyMs)}`}
                    {a.answerDurationMs != null &&
                      ` · spoke: ${ms(a.answerDurationMs)}`}
                  </Typography.Text>
                  <Typography.Text>
                    {a.contentText ?? (
                      <i style={{ color: '#999' }}>No transcript</i>
                    )}
                  </Typography.Text>
                </div>
              )}

              {/* Evaluation */}
              {eval_ && (
                <div
                  style={{
                    background: 'var(--buddy-tint-warn)',
                    border: '1px solid #ffe58f',
                    borderRadius: 6,
                    padding: '8px 12px',
                  }}
                >
                  <Row gutter={16}>
                    <Col span={12}>
                      <Typography.Text
                        type="secondary"
                        style={{ fontSize: 10, display: 'block' }}
                      >
                        M4 EVALUATOR
                      </Typography.Text>
                      <Space direction="vertical" size={2}>
                        <Space>
                          <Tag
                            color={CLF_COLOR[eval_.classification] ?? 'default'}
                          >
                            {CLF_LABEL[eval_.classification] ??
                              eval_.classification}
                          </Tag>
                          <Typography.Text style={{ fontSize: 11 }}>
                            conf{' '}
                            {(parseFloat(eval_.confidence) * 100).toFixed(0)}%
                          </Typography.Text>
                        </Space>
                        <Typography.Text
                          type="secondary"
                          style={{ fontSize: 10 }}
                        >
                          {ms(eval_.latencyMs)} · {eval_.inputTokens ?? 0} in /{' '}
                          {eval_.outputTokens ?? 0} out tokens
                          {eval_.repaired ? ' · JSON repaired' : ''}
                        </Typography.Text>
                        {eval_.needsFollowup ? (
                          <Tag color="orange" style={{ fontSize: 10 }}>
                            Needs follow-up
                          </Tag>
                        ) : (
                          <Tag color="green" style={{ fontSize: 10 }}>
                            Advance
                          </Tag>
                        )}
                      </Space>
                    </Col>
                    <Col span={12}>
                      <Typography.Text
                        type="secondary"
                        style={{ fontSize: 10, display: 'block' }}
                      >
                        STAGE
                      </Typography.Text>
                      <Typography.Text style={{ fontSize: 11 }}>
                        {eval_.stageId}
                        {eval_.branchFired ? ` · ${eval_.branchFired}` : ''}
                      </Typography.Text>
                    </Col>
                  </Row>
                  {eval_.followupHint && (
                    <div
                      style={{
                        marginTop: 6,
                        padding: '4px 8px',
                        background: 'var(--buddy-tint-orange)',
                        borderRadius: 4,
                      }}
                    >
                      <Typography.Text
                        type="secondary"
                        style={{ fontSize: 10 }}
                      >
                        Follow-up hint:{' '}
                      </Typography.Text>
                      <Typography.Text italic style={{ fontSize: 11 }}>
                        {eval_.followupHint}
                      </Typography.Text>
                    </div>
                  )}
                </div>
              )}

              {/* If candidate turn has classification payload but no evaluation row */}
              {!eval_ && a?.classificationPayload && (
                <div
                  style={{
                    background: 'var(--buddy-tint-ok)',
                    border: '1px solid #b7eb8f',
                    borderRadius: 6,
                    padding: '6px 10px',
                  }}
                >
                  <Typography.Text type="secondary" style={{ fontSize: 10 }}>
                    LEGACY CLASSIFICATION
                  </Typography.Text>
                  <Space style={{ marginLeft: 8 }}>
                    <Tag
                      color={
                        CLF_COLOR[
                          a.classificationPayload.classification as string
                        ] ?? 'default'
                      }
                    >
                      {a.classificationPayload.classification as string}
                    </Tag>
                    <Typography.Text type="secondary" style={{ fontSize: 10 }}>
                      {ms(a.classificationPayload.latencyMs as number)}
                    </Typography.Text>
                  </Space>
                </div>
              )}
            </Space>
          </Card>
        );
      })}
    </Space>
  );
}

// ── Plan Stages ───────────────────────────────────────────────────────────────

function PlanStages({
  planJson,
  brainState,
}: {
  planJson: any;
  brainState: any;
}) {
  if (!planJson?.stages)
    return <Typography.Text type="secondary">No plan stages</Typography.Text>;
  const currentIdx = brainState?.stageIdx ?? -1;
  return (
    <Space direction="vertical" style={{ width: '100%' }} size={6}>
      <Typography.Text type="secondary" style={{ fontSize: 11 }}>
        {planJson.candidate_name && `Candidate: ${planJson.candidate_name} · `}
        {planJson.role && `Role: ${planJson.role} · `}
        {planJson.stages.length} stages
      </Typography.Text>
      {planJson.stages.map((s: any, i: number) => (
        <Card
          key={i}
          size="small"
          style={{
            borderLeft: `3px solid ${
              i < currentIdx
                ? '#52c41a'
                : i === currentIdx
                ? '#1677ff'
                : '#d9d9d9'
            }`,
            opacity: i > currentIdx && currentIdx >= 0 ? 0.6 : 1,
          }}
        >
          <Row gutter={12} align="top">
            <Col span={1}>
              <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                {i + 1}
              </Typography.Text>
            </Col>
            <Col span={5}>
              <Tag
                color={s.stage_type === 'substantive' ? 'blue' : 'default'}
                style={{ fontSize: 10 }}
              >
                {s.stage_id}
              </Tag>
              {i === currentIdx && (
                <Tag color="blue" style={{ fontSize: 10 }}>
                  current
                </Tag>
              )}
              <div style={{ fontSize: 10, color: '#888', marginTop: 2 }}>
                {s.stage_label}
              </div>
              {s.target_claim && (
                <div style={{ fontSize: 10, color: '#666' }}>
                  claim: {s.target_claim}
                </div>
              )}
            </Col>
            <Col span={10}>
              <Typography.Text style={{ fontSize: 12 }}>
                <Typography.Text type="secondary" style={{ fontSize: 10 }}>
                  Primary:{' '}
                </Typography.Text>
                {s.primary_question}
              </Typography.Text>
            </Col>
            <Col span={8}>
              {s.branches && Object.keys(s.branches).length > 0 && (
                <>
                  <Typography.Text
                    type="secondary"
                    style={{ fontSize: 10, display: 'block' }}
                  >
                    Branches:
                  </Typography.Text>
                  {Object.entries(s.branches).map(
                    ([key, val]: [string, any]) =>
                      val && (
                        <div
                          key={key}
                          style={{ fontSize: 10, marginBottom: 2 }}
                        >
                          <Tag style={{ fontSize: 9 }}>
                            {key.replace('if_', '')}
                          </Tag>
                          <Typography.Text style={{ fontSize: 10 }}>
                            {String(val).slice(0, 60)}
                            {String(val).length > 60 ? '…' : ''}
                          </Typography.Text>
                        </div>
                      )
                  )}
                </>
              )}
            </Col>
          </Row>
        </Card>
      ))}
    </Space>
  );
}

// ── Profile Resume ────────────────────────────────────────────────────────────

function ProfileResume({
  rawProfile,
  claimsJson,
}: {
  rawProfile: any;
  claimsJson: any;
}) {
  if (!rawProfile)
    return (
      <Typography.Text type="secondary">No profile snapshot</Typography.Text>
    );

  const education: any[] = rawProfile.education ?? claimsJson?.education ?? [];
  const employment: any[] =
    rawProfile.employment ??
    rawProfile.work_experience ??
    claimsJson?.employment ??
    [];
  const identity = rawProfile.identity ?? claimsJson?.identity ?? {};
  const credentials: any[] =
    rawProfile.credentials ?? claimsJson?.credentials ?? [];
  const timeline: any[] = claimsJson?.timeline_flags ?? [];

  return (
    <Space direction="vertical" style={{ width: '100%' }} size={12}>
      {/* Identity */}
      <Card size="small" title="Identity">
        <Descriptions size="small" column={3}>
          {rawProfile.candidate_name && (
            <Descriptions.Item label="Name">
              {rawProfile.candidate_name}
            </Descriptions.Item>
          )}
          {rawProfile.applied_role && (
            <Descriptions.Item label="Applied Role">
              {rawProfile.applied_role}
            </Descriptions.Item>
          )}
          {identity.current_location && (
            <Descriptions.Item label="Location">
              {identity.current_location}
            </Descriptions.Item>
          )}
          {identity.years_experience != null && (
            <Descriptions.Item label="YoE">
              {identity.years_experience}
            </Descriptions.Item>
          )}
        </Descriptions>
      </Card>

      {/* Employment */}
      {employment.length > 0 && (
        <Card size="small" title={`Employment (${employment.length})`}>
          {employment.map((e: any, i: number) => (
            <div
              key={i}
              style={{
                borderBottom:
                  i < employment.length - 1 ? '1px solid #f0f0f0' : 'none',
                paddingBottom: 8,
                marginBottom: 8,
              }}
            >
              <Space style={{ justifyContent: 'space-between', width: '100%' }}>
                <Space>
                  <Typography.Text strong style={{ fontSize: 13 }}>
                    {e.title ?? e.role ?? '—'}
                  </Typography.Text>
                  <Typography.Text type="secondary">
                    @ {e.company ?? e.employer ?? '—'}
                  </Typography.Text>
                </Space>
                <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                  {e.start_date ?? e.start} — {e.end_date ?? e.end ?? 'Present'}
                </Typography.Text>
              </Space>
              {e.description && (
                <Typography.Text
                  type="secondary"
                  style={{ fontSize: 11, display: 'block', marginTop: 2 }}
                >
                  {e.description?.slice(0, 200)}
                </Typography.Text>
              )}
            </div>
          ))}
        </Card>
      )}

      {/* Education */}
      {education.length > 0 && (
        <Card size="small" title={`Education (${education.length})`}>
          {education.map((e: any, i: number) => (
            <div key={i} style={{ marginBottom: 4 }}>
              <Typography.Text strong>
                {e.degree ?? e.level ?? '—'}
              </Typography.Text>
              <Typography.Text type="secondary">
                {' '}
                · {e.institution ?? e.school ?? '—'}
              </Typography.Text>
              {e.graduation_year && (
                <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                  {' '}
                  · {e.graduation_year}
                </Typography.Text>
              )}
            </div>
          ))}
        </Card>
      )}

      {/* Credentials */}
      {credentials.length > 0 && (
        <Card size="small" title="Credentials">
          <Space wrap>
            {credentials.map((c: any, i: number) => (
              <Tag key={i}>
                {typeof c === 'string' ? c : c.name ?? JSON.stringify(c)}
              </Tag>
            ))}
          </Space>
        </Card>
      )}

      {/* Timeline flags from M0 */}
      {timeline.length > 0 && (
        <Card size="small" title="M0 Timeline Flags">
          {timeline.map((f: any, i: number) => (
            <Alert
              key={i}
              type="warning"
              style={{ marginBottom: 4, fontSize: 11 }}
              message={
                typeof f === 'string' ? f : f.description ?? JSON.stringify(f)
              }
              showIcon
            />
          ))}
        </Card>
      )}

      {/* Raw fallback */}
      <Collapse ghost>
        <Collapse.Panel
          key="raw"
          header={
            <Typography.Text type="secondary" style={{ fontSize: 11 }}>
              Raw profile JSON
            </Typography.Text>
          }
        >
          <JsonBlock data={rawProfile} maxHeight={300} />
        </Collapse.Panel>
        {claimsJson && (
          <Collapse.Panel
            key="claims_raw"
            header={
              <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                Raw M0 claimsJson
              </Typography.Text>
            }
          >
            <JsonBlock data={claimsJson} maxHeight={300} />
          </Collapse.Panel>
        )}
      </Collapse>
    </Space>
  );
}

// ── Network Telemetry ────────────────────────────────────────────────────────

interface NetworkTelemetryReading {
  timestamp: string;
  uploadSpeed: number | null;
  downloadSpeed: number | null;
  ping: number | null;
  packetLoss: number | null;
}

interface NetworkTelemetryData {
  ipAddress: string | null;
  macAddress: string | null;
  isVpnDetected: boolean | null;
  networkType: string | null;
  readings: NetworkTelemetryReading[];
}

function avg(values: Array<number | null | undefined>): number | null {
  const nums = values.filter((v): v is number => typeof v === 'number');
  if (!nums.length) return null;
  return nums.reduce((a, b) => a + b, 0) / nums.length;
}

function NetworkTelemetryPanel({
  networkTelemetry,
}: {
  networkTelemetry: NetworkTelemetryData | null;
}) {
  if (!networkTelemetry) {
    return (
      <Typography.Text type="secondary">
        No network telemetry recorded for this session.
      </Typography.Text>
    );
  }
  const readings = networkTelemetry.readings ?? [];
  const avgDownload = avg(readings.map((r) => r.downloadSpeed));
  const avgUpload = avg(readings.map((r) => r.uploadSpeed));
  const avgPing = avg(readings.map((r) => r.ping));
  const avgLoss = avg(readings.map((r) => r.packetLoss));

  return (
    <Space direction="vertical" style={{ width: '100%' }} size={12}>
      <Descriptions size="small" column={3} bordered>
        <Descriptions.Item label="IP Address">
          <Typography.Text code>
            {networkTelemetry.ipAddress ?? '—'}
          </Typography.Text>
        </Descriptions.Item>
        <Descriptions.Item label="Network Type">
          {networkTelemetry.networkType ? (
            <Tag>{networkTelemetry.networkType}</Tag>
          ) : (
            <Typography.Text type="secondary">
              unknown (non-Chromium browser)
            </Typography.Text>
          )}
        </Descriptions.Item>
        <Descriptions.Item label="VPN Detected">
          {networkTelemetry.isVpnDetected == null ? (
            <Typography.Text type="secondary">not evaluated</Typography.Text>
          ) : (
            <Tag color={networkTelemetry.isVpnDetected ? 'red' : 'green'}>
              {networkTelemetry.isVpnDetected ? 'Yes' : 'No'}
            </Tag>
          )}
        </Descriptions.Item>
        <Descriptions.Item label="Device Fingerprint" span={3}>
          <Typography.Text
            code
            copyable={!!networkTelemetry.macAddress}
            style={{ fontSize: 11 }}
          >
            {networkTelemetry.macAddress ?? '—'}
          </Typography.Text>
          <Typography.Text
            type="secondary"
            style={{ fontSize: 10, display: 'block', marginTop: 2 }}
          >
            Browser fingerprint hash (canvas/WebGL/hardware) — a "same device"
            proxy signal, not a real MAC address.
          </Typography.Text>
        </Descriptions.Item>
      </Descriptions>

      <Row gutter={12}>
        {[
          {
            label: 'Avg Download',
            value: avgDownload != null ? `${avgDownload.toFixed(0)} kbps` : '—',
          },
          {
            label: 'Avg Upload',
            value: avgUpload != null ? `${avgUpload.toFixed(0)} kbps` : '—',
          },
          {
            label: 'Avg Ping',
            value: avgPing != null ? `${avgPing.toFixed(0)} ms` : '—',
            color: avgPing != null && avgPing > 500 ? '#ff4d4f' : undefined,
          },
          {
            label: 'Avg Packet Loss',
            value: avgLoss != null ? `${avgLoss.toFixed(1)}%` : '—',
            color: avgLoss != null && avgLoss > 5 ? '#ff4d4f' : undefined,
          },
          {
            label: 'Readings',
            value: `${readings.length}`,
          },
        ].map(({ label, value, color }) => (
          <Col key={label} span={4}>
            <Card size="small" style={{ textAlign: 'center' }}>
              <div style={{ fontSize: 20, fontWeight: 700, color }}>
                {value}
              </div>
              <div style={{ fontSize: 11, fontWeight: 600, marginTop: 2 }}>
                {label}
              </div>
            </Card>
          </Col>
        ))}
      </Row>

      {readings.length > 0 && (
        <Table
          size="small"
          rowKey={(r: NetworkTelemetryReading, i?: number) =>
            `${r.timestamp}-${i}`
          }
          pagination={false}
          dataSource={readings}
          columns={[
            {
              title: 'Time',
              dataIndex: 'timestamp',
              render: (v: string) => fmt(v),
            },
            {
              title: 'Download',
              dataIndex: 'downloadSpeed',
              align: 'right',
              render: (v: number | null) => (v != null ? `${v} kbps` : '—'),
            },
            {
              title: 'Upload',
              dataIndex: 'uploadSpeed',
              align: 'right',
              render: (v: number | null) => (v != null ? `${v} kbps` : '—'),
            },
            {
              title: 'Ping',
              dataIndex: 'ping',
              align: 'right',
              render: (v: number | null) => (v != null ? `${v} ms` : '—'),
            },
            {
              title: 'Packet Loss',
              dataIndex: 'packetLoss',
              align: 'right',
              render: (v: number | null) => (v != null ? `${v}%` : '—'),
            },
          ]}
        />
      )}
    </Space>
  );
}

// ── Latency Dashboard ────────────────────────────────────────────────────────

function LatencyDashboard({
  turns,
  session,
  liveness,
  proctoringCounts,
}: {
  turns: any[];
  session: any;
  liveness: any[];
  proctoringCounts: Record<string, number>;
}) {
  const interviewerTurns = turns.filter((t: any) => t.role === 'interviewer');
  const candidateTurns = turns.filter((t: any) => t.role === 'candidate');
  const evalTurns = candidateTurns.filter((t: any) => t.evaluation);

  const avgTts = interviewerTurns.length
    ? Math.round(
        interviewerTurns.reduce(
          (s: number, t: any) => s + (t.ttsGeneratedMs ?? 0),
          0
        ) / interviewerTurns.length
      )
    : null;
  const avgEval = evalTurns.length
    ? Math.round(
        evalTurns.reduce(
          (s: number, t: any) => s + (t.evaluation?.latencyMs ?? 0),
          0
        ) / evalTurns.length
      )
    : null;
  const avgRespLatency = candidateTurns.filter(
    (t: any) => t.responseStartLatencyMs != null
  ).length
    ? Math.round(
        candidateTurns
          .filter((t: any) => t.responseStartLatencyMs != null)
          .reduce(
            (s: number, t: any) => s + (t.responseStartLatencyMs ?? 0),
            0
          ) /
          candidateTurns.filter((t: any) => t.responseStartLatencyMs != null)
            .length
      )
    : null;
  const totalTokens = turns.reduce(
    (s: number, t: any) =>
      s + (t.evaluation?.inputTokens ?? 0) + (t.evaluation?.outputTokens ?? 0),
    0
  );

  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Row gutter={12}>
        {[
          {
            label: 'Avg TTS Generation',
            value: ms(avgTts),
            sub: `${interviewerTurns.length} questions`,
            color: avgTts != null && avgTts > 3000 ? '#ff4d4f' : '#52c41a',
          },
          {
            label: 'Avg M4 Eval Latency',
            value: ms(avgEval),
            sub: `${evalTurns.length} evaluated turns`,
            color: avgEval != null && avgEval > 2000 ? '#ff4d4f' : '#52c41a',
          },
          {
            label: 'Avg Response Latency',
            value: ms(avgRespLatency),
            sub: 'TTS end → candidate speaks',
            color: '#1677ff',
          },
          {
            label: 'Total Tokens Used',
            value: totalTokens > 0 ? totalTokens.toLocaleString() : '—',
            sub: 'M4 evaluator (haiku)',
            color: '#722ed1',
          },
          {
            label: 'Interview Duration',
            value:
              session?.durationSeconds != null
                ? `${session.durationSeconds}s`
                : '—',
            sub: `${Math.round((session?.durationSeconds ?? 0) / 60)}m`,
            color: '#1677ff',
          },
          ...(() => {
            // 3-tier color for counter-style proctoring metrics:
            //   0 → green  (clean)
            //   1–2 → amber (mild)
            //   3+ → red   (serious pattern)
            // Higher-stakes metrics (camera/mic/screen-share termination,
            // device switches) jump straight to red on any occurrence
            // because even one incident is a clear violation.
            const tier = (n: number) =>
              n === 0 ? '#52c41a' : n <= 2 ? '#faad14' : '#ff4d4f';
            const strict = (n: number) => (n > 0 ? '#ff4d4f' : '#52c41a');

            const tabSwitch =
              proctoringCounts?.tabSwitch ?? session?.tabSwitchCount ?? 0;
            const fullscreenExit =
              proctoringCounts?.fullscreenExit ??
              session?.fullscreenExitCount ??
              0;
            const externalScreen =
              proctoringCounts?.externalScreen ??
              session?.externalScreenCount ??
              0;
            const connectionLost = proctoringCounts?.connectionLost ?? 0;
            const cameraDisabled = proctoringCounts?.cameraDisabled ?? 0;
            const micDisabled = proctoringCounts?.micDisabled ?? 0;
            const screenShareDisabled =
              proctoringCounts?.screenShareDisabled ?? 0;
            const cameraDeviceChanged =
              proctoringCounts?.cameraDeviceChanged ?? 0;
            const micDeviceChanged = proctoringCounts?.micDeviceChanged ?? 0;
            const reconnected = proctoringCounts?.reconnected ?? 0;

            const samples = liveness ?? [];
            const total = samples.length;
            const notDetected = samples.filter(
              (l: any) => l.detected === false || l.outcome === 'not_detected'
            ).length;
            const facePct = total > 0 ? notDetected / total : null;
            let faceColor: string;
            if (total === 0) faceColor = '#8c8c8c';
            // grey — no data captured
            else if (facePct === 0) faceColor = '#52c41a';
            else if (facePct! < 0.15) faceColor = '#faad14';
            else faceColor = '#ff4d4f';

            return [
              {
                label: 'Tab Switches',
                value: `${tabSwitch}`,
                sub: 'window/tab changes',
                color: tier(tabSwitch),
              },
              {
                label: 'External Screens',
                value: `${externalScreen}`,
                sub: 'extra displays detected',
                color: tier(externalScreen),
              },
              {
                label: 'Fullscreen Exits',
                value: `${fullscreenExit}`,
                sub: 'left fullscreen mode',
                color: tier(fullscreenExit),
              },
              {
                label: 'Face Not Detected',
                value: total > 0 ? `${notDetected} / ${total}` : '—',
                sub: total > 0 ? 'liveness samples' : 'no liveness data',
                color: faceColor,
              },
              {
                label: 'Connection Lost',
                value: `${connectionLost}`,
                sub: 'network drops',
                color: tier(connectionLost),
              },
              {
                label: 'Reconnects',
                value: `${reconnected}`,
                sub: `${Math.ceil((session?.pausedSeconds ?? 0) / 60)} min away in total`,
                color: tier(reconnected),
              },
              {
                label: 'Camera Disabled',
                value: `${cameraDisabled}`,
                sub: 'paused/terminated',
                color: strict(cameraDisabled),
              },
              {
                label: 'Mic Disabled',
                value: `${micDisabled}`,
                sub: 'paused/terminated',
                color: strict(micDisabled),
              },
              {
                label: 'Screen Share Disabled',
                value: `${screenShareDisabled}`,
                sub: 'paused/terminated',
                color: strict(screenShareDisabled),
              },
              {
                label: 'Camera Device Changed',
                value: `${cameraDeviceChanged}`,
                sub: 'switched cameras',
                color: strict(cameraDeviceChanged),
              },
              {
                label: 'Mic Device Changed',
                value: `${micDeviceChanged}`,
                sub: 'switched microphones',
                color: strict(micDeviceChanged),
              },
            ];
          })(),
        ].map(({ label, value, sub, color }) => (
          <Col key={label} span={4}>
            <Card size="small" style={{ textAlign: 'center' }}>
              <div style={{ fontSize: 22, fontWeight: 700, color }}>
                {value}
              </div>
              <div style={{ fontSize: 11, fontWeight: 600, marginTop: 2 }}>
                {label}
              </div>
              <div style={{ fontSize: 10, color: '#888' }}>{sub}</div>
            </Card>
          </Col>
        ))}
      </Row>

      {/* Local-only: silence before each reply, and where it went */}
      <AudioTimingCard sessionId={session?.id} />

      {/* Per-turn latency table */}
      {candidateTurns.length > 0 && (
        <div style={{ overflowX: 'auto' }}>
          <table
            style={{ width: '100%', fontSize: 11, borderCollapse: 'collapse' }}
          >
            <thead>
              <tr style={{ background: 'var(--buddy-subtle)' }}>
                {[
                  'Turn',
                  'Answer Duration',
                  'Response Latency',
                  'Eval Latency',
                  'TTS Gen (prev Q)',
                  'Classification',
                  'Tokens In/Out',
                ].map((h) => (
                  <th
                    key={h}
                    style={{
                      padding: '6px 10px',
                      textAlign: 'left',
                      borderBottom: '1px solid #f0f0f0',
                      color: '#666',
                      fontWeight: 600,
                    }}
                  >
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {candidateTurns.map((t: any, i: number) => {
                const prevQ = interviewerTurns[i];
                const clf =
                  t.evaluation?.classification ?? t.answerClassification;
                return (
                  <tr key={t.id} style={{ borderBottom: '1px solid var(--buddy-border)' }}>
                    <td style={{ padding: '5px 10px' }}>{t.sequenceNum}</td>
                    <td style={{ padding: '5px 10px' }}>
                      {ms(t.answerDurationMs)}
                    </td>
                    <td
                      style={{
                        padding: '5px 10px',
                        color:
                          t.responseStartLatencyMs > 5000
                            ? '#ff4d4f'
                            : undefined,
                      }}
                    >
                      {ms(t.responseStartLatencyMs)}
                    </td>
                    <td
                      style={{
                        padding: '5px 10px',
                        color:
                          t.evaluation?.latencyMs > 2000
                            ? '#ff4d4f'
                            : undefined,
                      }}
                    >
                      {ms(t.evaluation?.latencyMs)}
                    </td>
                    <td
                      style={{
                        padding: '5px 10px',
                        color:
                          prevQ?.ttsGeneratedMs > 3000 ? '#ff4d4f' : undefined,
                      }}
                    >
                      {ms(prevQ?.ttsGeneratedMs)}
                    </td>
                    <td style={{ padding: '5px 10px' }}>
                      {clf ? (
                        <Tag
                          color={CLF_COLOR[clf] ?? 'default'}
                          style={{ fontSize: 10 }}
                        >
                          {CLF_LABEL[clf] ?? clf}
                        </Tag>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td style={{ padding: '5px 10px' }}>
                      {t.evaluation
                        ? `${t.evaluation.inputTokens ?? 0} / ${
                            t.evaluation.outputTokens ?? 0
                          }`
                        : '—'}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Space>
  );
}

// ── What's Missing Banner ────────────────────────────────────────────────────

function MissingDataBanner() {
  const items = [
    {
      label: 'LLM system prompts',
      detail:
        'The exact system prompt sent to Claude M4/M1/M0 per call — loaded from PromptStore but never persisted to DB. Add buddy_llm_traces table and instrument AnthropicClient.call().',
    },
    {
      label: 'LLM user messages (compactContext)',
      detail:
        'The full user message sent per evaluator call: compactContext (claims + recent turns) + question + answer. Reconstructable but not stored.',
    },
    {
      label: 'Raw LLM response text',
      detail:
        'The unparsed JSON string returned by Claude before JsonRepair runs. Critical for debugging misclassifications.',
    },
    {
      label: 'Whisper transcript confidence',
      detail:
        'OpenAI Whisper returns word-level timestamps and confidence scores — we only store the text. Useful for flagging low-confidence transcriptions.',
    },
    {
      label: 'Audio GCS signed URLs',
      detail:
        'alan_interview_turns.audioGcsPath and ttsAudioGcsPath are stored but not signed for reviewer playback. MediaService.signed() needs to be called at review time.',
    },
    {
      label: 'Branch decision trace',
      detail:
        'When brain fires a branch (evasive/metric_unverified/etc.), only branchFired is stored. The full decision tree (why branch A over B) is not captured.',
    },
    {
      label: 'Score breakdown per track',
      detail:
        'alan_track_scores stores final scores but not the intermediate signals that produced them — no per-dimension reasoning visible.',
    },
    {
      label: 'Plan generation error details',
      detail:
        'planGenerationError is a text column but M1 Sonnet call inputs/outputs are not stored when generation fails.',
    },
  ];

  return (
    <Space direction="vertical" style={{ width: '100%' }} size={4}>
      <Alert
        type="info"
        showIcon
        message="Data not currently captured — add these for complete LLM tracing"
        style={{ marginBottom: 8 }}
      />
      {items.map((item, i) => (
        <div
          key={i}
          style={{
            padding: '8px 12px',
            border: '1px solid #f0f0f0',
            borderRadius: 6,
            background: 'var(--buddy-subtle)',
          }}
        >
          <Space>
            <Tag color="orange" style={{ fontSize: 10 }}>
              MISSING
            </Tag>
            <Typography.Text strong style={{ fontSize: 12 }}>
              {item.label}
            </Typography.Text>
          </Space>
          <Typography.Text
            type="secondary"
            style={{ fontSize: 11, display: 'block', marginTop: 2 }}
          >
            {item.detail}
          </Typography.Text>
        </div>
      ))}
    </Space>
  );
}

const DebugTab: React.FC<{ sessionId: string }> = ({ sessionId }) => {
  const { data, isLoading, isError, refetch } = useQuery(
    ['buddy-debug', sessionId],
    () =>
      customInstance<any>({
        url: `/api/buddy/review/sessions/${sessionId}/debug`,
        method: 'get',
      }),
    { retry: false, staleTime: 30_000 }
  );
  const d = (data as any)?.data;

  if (isLoading)
    return (
      <div style={{ padding: 32, textAlign: 'center' }}>
        <Spin size="large" />
      </div>
    );
  if (isError || !d)
    return (
      <Alert
        type="error"
        message="Failed to load debug data"
        description="The debug endpoint may not be available."
        showIcon
      />
    );

  const {
    session,
    profileSnapshot,
    plan,
    brainState,
    turns,
    riskFlags,
    claims,
    liveness,
    auditLog,
    proctoringCounts,
    meta,
  } = d;

  const sections = [
    {
      key: 'latency',
      label: `Latency & Metrics`,
      children: (
        <LatencyDashboard
          turns={turns ?? []}
          session={session}
          liveness={liveness ?? []}
          proctoringCounts={proctoringCounts ?? {}}
        />
      ),
    },
    {
      key: 'timeline',
      label: `Interview Timeline (${meta?.turnCount ?? 0} turns, ${
        meta?.evaluatedTurnCount ?? 0
      } evaluated)`,
      children: <TurnTimeline turns={turns ?? []} planJson={plan?.planJson} />,
    },
    {
      key: 'plan',
      label: `Interview Plan${
        meta?.isScaffoldPlan
          ? ' — SCAFFOLD FALLBACK'
          : meta?.planModel
          ? ` (M1 ${meta.planModel})`
          : ''
      }`,
      children: (
        <PlanStages planJson={plan?.planJson} brainState={brainState} />
      ),
    },
    {
      key: 'profile',
      label: `Candidate Profile & Resume`,
      children: (
        <ProfileResume
          rawProfile={profileSnapshot?.rawProfile}
          claimsJson={profileSnapshot?.claimsJson}
        />
      ),
    },
    {
      key: 'claims',
      label: `Extracted Claims (${meta?.claimCount ?? 0})`,
      children:
        (claims?.length ?? 0) === 0 ? (
          <Typography.Text type="secondary">
            No claims extracted
          </Typography.Text>
        ) : (
          <List
            size="small"
            bordered
            dataSource={claims}
            renderItem={(c: any) => (
              <List.Item
                extra={
                  <Space>
                    <Tag>{c.category}</Tag>
                    <Tag>{c.subtype}</Tag>
                    {c.status && (
                      <Tag
                        color={
                          c.status === 'verified'
                            ? 'green'
                            : c.status === 'inconsistent'
                            ? 'red'
                            : 'orange'
                        }
                      >
                        {c.status}
                      </Tag>
                    )}
                    {c.importance && <Tag>{c.importance}</Tag>}
                    {c.score != null && (
                      <Typography.Text style={{ fontSize: 11 }}>
                        {c.score}/5
                      </Typography.Text>
                    )}
                  </Space>
                }
              >
                <Space direction="vertical" size={0}>
                  <Typography.Text style={{ fontSize: 12 }}>
                    {c.claimText}
                  </Typography.Text>
                  <Typography.Text type="secondary" style={{ fontSize: 10 }}>
                    source: {c.sourceOrigin}{' '}
                    {c.sourceField ? `· ${c.sourceField}` : ''}
                  </Typography.Text>
                </Space>
              </List.Item>
            )}
          />
        ),
    },
    {
      key: 'brain',
      label: `Brain State`,
      children: brainState ? (
        <Space direction="vertical" style={{ width: '100%' }}>
          <Descriptions size="small" column={4} bordered>
            <Descriptions.Item label="Stage Index">
              {brainState.stageIdx}
            </Descriptions.Item>
            <Descriptions.Item label="Stage State">
              <Tag>{brainState.stageState}</Tag>
            </Descriptions.Item>
            <Descriptions.Item label="Pending Branch">
              {brainState.pendingBranch ?? '—'}
            </Descriptions.Item>
            <Descriptions.Item label="Global Followup Count">
              {brainState.globalFollowupCount ?? 0}
            </Descriptions.Item>
          </Descriptions>
          {Array.isArray(brainState.concerns) &&
            brainState.concerns.length > 0 && (
              <div>
                <Typography.Text
                  strong
                  style={{ display: 'block', marginBottom: 6 }}
                >
                  Accumulated Concerns ({brainState.concerns.length})
                </Typography.Text>
                {brainState.concerns.map((c: any, i: number) => (
                  <Alert
                    key={i}
                    type="warning"
                    style={{ marginBottom: 4 }}
                    showIcon={false}
                    message={
                      <Space>
                        <Tag>{c.stageId}</Tag>
                        <Tag color={CLF_COLOR[c.classification] ?? 'orange'}>
                          {c.classification}
                        </Tag>
                        <Tag>{c.importance}</Tag>
                        <Typography.Text style={{ fontSize: 11 }}>
                          {c.text}
                        </Typography.Text>
                      </Space>
                    }
                  />
                ))}
              </div>
            )}
          {brainState.processLog && (
            <Collapse ghost>
              <Collapse.Panel
                key="log"
                header={
                  <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                    Process Log
                  </Typography.Text>
                }
              >
                <JsonBlock data={brainState.processLog} maxHeight={300} />
              </Collapse.Panel>
            </Collapse>
          )}
        </Space>
      ) : (
        <Typography.Text type="secondary">
          No brain state (pre-brain session)
        </Typography.Text>
      ),
    },
    {
      key: 'risk',
      label: `Risk Flags (${meta?.riskFlagCount ?? 0})`,
      children:
        (riskFlags?.length ?? 0) === 0 ? (
          <Typography.Text type="secondary">No risk flags</Typography.Text>
        ) : (
          <List
            size="small"
            bordered
            dataSource={riskFlags}
            renderItem={(f: any) => (
              <List.Item
                extra={
                  <Tag
                    color={
                      f.severity === 'high'
                        ? 'red'
                        : f.severity === 'medium'
                        ? 'orange'
                        : 'default'
                    }
                  >
                    {f.severity}
                  </Tag>
                }
              >
                <Space direction="vertical" size={0}>
                  <Space>
                    <Tag>{f.type ?? f.flag}</Tag>
                    <Typography.Text style={{ fontSize: 12 }}>
                      {f.description ?? f.detail}
                    </Typography.Text>
                  </Space>
                  {f.evidence && (
                    <Typography.Text type="secondary" style={{ fontSize: 10 }}>
                      {f.evidence}
                    </Typography.Text>
                  )}
                </Space>
              </List.Item>
            )}
          />
        ),
    },
    {
      key: 'liveness',
      label: `Liveness Checks (${liveness?.length ?? 0})`,
      children:
        (liveness?.length ?? 0) === 0 ? (
          <Typography.Text type="secondary">
            No liveness signals recorded
          </Typography.Text>
        ) : (
          <List
            size="small"
            bordered
            dataSource={liveness}
            renderItem={(l: any) => (
              <List.Item>
                <Space
                  style={{ width: '100%', justifyContent: 'space-between' }}
                >
                  <Space>
                    <Tag color={l.detected ? 'green' : 'red'}>
                      {l.detected ? 'Detected' : 'Not Detected'}
                    </Tag>
                    <Typography.Text style={{ fontSize: 11 }}>
                      {l.challengeType}
                    </Typography.Text>
                  </Space>
                  <Space>
                    {l.confidence != null && (
                      <Tag>{(l.confidence * 100).toFixed(0)}% conf</Tag>
                    )}
                    <Typography.Text type="secondary" style={{ fontSize: 10 }}>
                      {fmt(l.createdAt)}
                    </Typography.Text>
                  </Space>
                </Space>
              </List.Item>
            )}
          />
        ),
    },
    {
      key: 'network_telemetry',
      label: `Network Telemetry (${
        session?.networkTelemetry?.readings?.length ?? 0
      } readings)`,
      children: (
        <NetworkTelemetryPanel
          networkTelemetry={session?.networkTelemetry ?? null}
        />
      ),
    },
    {
      key: 'session_meta',
      label: `Session Internals`,
      children: (
        <Descriptions size="small" column={2} bordered>
          <Descriptions.Item label="Session ID">
            <Typography.Text code copyable style={{ fontSize: 11 }}>
              {session?.id}
            </Typography.Text>
          </Descriptions.Item>
          <Descriptions.Item label="Status">
            <Tag
              color={
                session?.status === 'completed'
                  ? 'green'
                  : session?.status === 'failed'
                  ? 'red'
                  : 'blue'
              }
            >
              {session?.status}
            </Tag>
          </Descriptions.Item>
          <Descriptions.Item label="Model Version">
            <Typography.Text code>
              {session?.modelVersion ?? '—'}
            </Typography.Text>
          </Descriptions.Item>
          <Descriptions.Item label="Prompt Version">
            <Typography.Text code>
              {session?.promptVersion ?? '—'}
            </Typography.Text>
          </Descriptions.Item>
          <Descriptions.Item label="Scorer Prompt Version">
            <Typography.Text code>
              {session?.scorerPromptVersion ?? '—'}
            </Typography.Text>
          </Descriptions.Item>
          <Descriptions.Item label="Orchestrator Version">
            <Typography.Text code>
              {session?.orchestratorVersion ?? '—'}
            </Typography.Text>
          </Descriptions.Item>
          <Descriptions.Item label="Plan Status">
            <Tag>{session?.planGenerationStatus ?? '—'}</Tag>
          </Descriptions.Item>
          <Descriptions.Item label="Scaffold Plan">
            <Tag color={meta?.isScaffoldPlan ? 'red' : 'green'}>
              {meta?.isScaffoldPlan ? 'YES — FALLBACK' : 'No'}
            </Tag>
          </Descriptions.Item>
          <Descriptions.Item label="Brain Models" span={2}>
            {/* Which model served each brain call type (from alan_llm_calls).
                A cross-provider fallback reads as the configured model with
                failures plus the paired model with the successes. */}
            {meta?.brainModels?.length ? (
              <Space wrap>
                {meta.brainModels.map(
                  (m: {
                    callType: string;
                    model: string;
                    ok: number;
                    failed: number;
                  }) => (
                    <Tag
                      key={`${m.callType}:${m.model}`}
                      color={
                        m.ok === 0 ? 'red' : m.failed > 0 ? 'orange' : 'blue'
                      }
                    >
                      {m.callType}: {m.model} · {m.ok} ok
                      {m.failed ? `, ${m.failed} failed` : ''}
                    </Tag>
                  )
                )}
              </Space>
            ) : (
              '—'
            )}
          </Descriptions.Item>
          <Descriptions.Item label="Policy Ruleset">
            {session?.policyRulesetId ?? '—'}
          </Descriptions.Item>
          <Descriptions.Item label="Dyte Meeting ID">
            <Typography.Text code copyable style={{ fontSize: 11 }}>
              {session?.dyteMeetingId ?? '—'}
            </Typography.Text>
          </Descriptions.Item>
          <Descriptions.Item label="Track Challenge ID">
            <Typography.Text code>{session?.trackChallengeId}</Typography.Text>
          </Descriptions.Item>
          <Descriptions.Item label="Submit ID">
            <Typography.Text code>{session?.submitId}</Typography.Text>
          </Descriptions.Item>
          <Descriptions.Item
            label="Tab Switches"
            style={{
              color: (session?.tabSwitchCount ?? 0) > 3 ? '#ff4d4f' : undefined,
            }}
          >
            {session?.tabSwitchCount ?? 0}
          </Descriptions.Item>
          <Descriptions.Item label="Fullscreen Exits">
            {session?.fullscreenExitCount ?? 0}
          </Descriptions.Item>
          <Descriptions.Item label="External Screens">
            {session?.externalScreenCount ?? 0}
          </Descriptions.Item>
          <Descriptions.Item label="Network Unstable">
            {session?.networkUnstable ? <Tag color="orange">Yes</Tag> : 'No'}
          </Descriptions.Item>
          <Descriptions.Item label="Duration">
            {session?.durationSeconds != null
              ? `${session.durationSeconds}s`
              : '—'}
          </Descriptions.Item>
          <Descriptions.Item label="Created">
            {session?.createdAt
              ? new Date(session.createdAt).toLocaleString()
              : '—'}
          </Descriptions.Item>
          <Descriptions.Item label="Completed">
            {session?.completedAt
              ? new Date(session.completedAt).toLocaleString()
              : '—'}
          </Descriptions.Item>
          {session?.planGenerationError && (
            <Descriptions.Item label="Plan Error" span={2}>
              <Typography.Text type="danger">
                {session.planGenerationError}
              </Typography.Text>
            </Descriptions.Item>
          )}
        </Descriptions>
      ),
    },
    {
      key: 'audit',
      label: `Audit Log (${meta?.auditEventCount ?? 0} events)`,
      children:
        (auditLog?.length ?? 0) === 0 ? (
          <Typography.Text type="secondary">No audit events</Typography.Text>
        ) : (
          <List
            size="small"
            bordered
            dataSource={auditLog}
            renderItem={(e: any) => (
              <List.Item>
                <Space direction="vertical" size={2} style={{ width: '100%' }}>
                  <Space>
                    <Typography.Text
                      type="secondary"
                      style={{
                        fontSize: 10,
                        fontFamily: 'monospace',
                        minWidth: 70,
                      }}
                    >
                      {fmt(e.createdAt)}
                    </Typography.Text>
                    <Tag color="blue" style={{ fontSize: 10 }}>
                      {e.action}
                    </Tag>
                    <Tag style={{ fontSize: 10 }}>{e.actorType}</Tag>
                    {e.actorId && (
                      <Typography.Text
                        type="secondary"
                        style={{ fontSize: 10 }}
                      >
                        id: {e.actorId}
                      </Typography.Text>
                    )}
                  </Space>
                  {e.payload && Object.keys(e.payload).length > 0 && (
                    <Typography.Text
                      type="secondary"
                      style={{
                        fontSize: 10,
                        fontFamily: 'monospace',
                        paddingLeft: 80,
                      }}
                    >
                      {JSON.stringify(e.payload)}
                    </Typography.Text>
                  )}
                </Space>
              </List.Item>
            )}
          />
        ),
    },
    {
      key: 'missing',
      label: `What Should Be Added for Better Debugging`,
      children: <MissingDataBanner />,
    },
  ];

  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Space style={{ justifyContent: 'space-between', width: '100%' }}>
        <Space>
          <Tag color="blue">{meta?.turnCount ?? 0} turns</Tag>
          <Tag color="green">{meta?.evaluatedTurnCount ?? 0} evaluated</Tag>
          <Tag color="red">{meta?.riskFlagCount ?? 0} flags</Tag>
          <Tag>{meta?.claimCount ?? 0} claims</Tag>
          {meta?.isScaffoldPlan && <Tag color="red">⚠ Scaffold Plan</Tag>}
        </Space>
        <Space>
          <Typography.Text type="secondary" style={{ fontSize: 10 }}>
            {meta?.generatedAt
              ? new Date(meta.generatedAt).toLocaleString()
              : ''}
          </Typography.Text>
          <Button size="small" onClick={() => void refetch()}>
            Refresh
          </Button>
        </Space>
      </Space>
      <Collapse defaultActiveKey={['latency', 'timeline']} bordered={false}>
        {sections.map((s) => (
          <Collapse.Panel
            key={s.key}
            header={
              <Typography.Text strong style={{ fontSize: 13 }}>
                {s.label}
              </Typography.Text>
            }
            style={{ marginBottom: 4 }}
          >
            {s.children}
          </Collapse.Panel>
        ))}
      </Collapse>
    </Space>
  );
};

// ─── Face Snapshots section (VE-5037) ──────────────────────────────────────
// Rendered at the bottom of the Transcript tab, below the Q&A turns.
// One webcam still per liveness check — the identity check on the consent
// screen, then a presence check each minute — for identity verification.
// `capturedAt` is the in-browser capture wallclock recovered from the GCS
// object key. Image links are v4 signed URLs with a 1h TTL — Refresh
// re-signs them.
/**
 * Snapshots ride the liveness-check cadence, so the useful label is the
 * offset into the interview, not the wallclock. The identity check happens
 * on the consent screen — before the interview starts — hence the negative
 * case. Legacy snapshots taken on the old fixed 1/3/5/10/15-min schedule
 * have no linked check; they still get an offset from their upload time.
 */
function snapshotOffsetLabel(snap: any): string {
  const secs = snap.secondsFromStart;
  if (secs == null)
    return `Taken ${formatDate(snap.capturedAt ?? snap.uploadedAt)}`;
  if (secs < 0) return 'Before interview start';
  if (secs < 60) return `${secs}s after start`;
  return `${Math.floor(secs / 60)}m ${secs % 60}s after start`;
}

/** Which liveness check this frame backs, and what that check reported. */
function faceCheckLabel(snap: any): string {
  if (!snap.livenessResultId) return 'No linked liveness check';
  const check =
    snap.challengeType === 'identity_check_face'
      ? 'Identity check'
      : snap.challengeType === 'periodic_presence_check'
      ? 'Presence check'
      : String(snap.challengeType ?? 'Liveness check');
  if (snap.faceDetected == null) return check;
  return `${check} · ${snap.faceDetected ? 'face visible' : 'no face'}`;
}

// Pixel dimensions aren't stored server-side, so each card probes them
// client-side. NOTE: antd's <Image> does not forward onLoad to the real
// <img> (rc-image spreads unknown props onto the wrapper div), so a
// detached element is used instead — the browser serves it from cache
// alongside the visible thumbnail, no second download.
const FaceSnapshotCard: React.FC<{ snap: any }> = ({ snap }) => {
  const [pixelDims, setPixelDims] = useState<string | null>(null);
  useEffect(() => {
    if (!snap.imageUrl) return undefined;
    let cancelled = false;
    const probe = document.createElement('img');
    probe.onload = () => {
      if (!cancelled && probe.naturalWidth) {
        setPixelDims(`${probe.naturalWidth}×${probe.naturalHeight}`);
      }
    };
    probe.src = snap.imageUrl;
    return () => {
      cancelled = true;
    };
  }, [snap.imageUrl]);
  const metaLine = [
    pixelDims,
    snap.mimeType
      ? String(snap.mimeType).replace('image/', '').toUpperCase()
      : null,
    snap.sizeBytes != null ? `${Math.round(snap.sizeBytes / 1024)} KB` : null,
  ]
    .filter(Boolean)
    .join(' · ');
  return (
    <Card
      size="small"
      cover={
        snap.imageUrl ? (
          <Image
            src={snap.imageUrl}
            alt={`Face snapshot #${snap.sequenceNum ?? '?'}`}
            style={{ width: '100%', objectFit: 'cover' }}
          />
        ) : (
          <Alert
            type="warning"
            showIcon
            message="Image URL unavailable"
            style={{ margin: 8 }}
          />
        )
      }
    >
      <Space direction="vertical" size={0}>
        <Text strong>
          #{snap.sequenceNum ?? '—'} · {snapshotOffsetLabel(snap)}
        </Text>
        <Text type="secondary" style={{ fontSize: 12 }}>
          {faceCheckLabel(snap)}
        </Text>
        <Text type="secondary" style={{ fontSize: 12 }}>
          {formatDate(snap.capturedAt ?? snap.uploadedAt)}
        </Text>
        <Text type="secondary" style={{ fontSize: 12 }}>
          {metaLine || '—'}
        </Text>
      </Space>
    </Card>
  );
};

const FaceSnapshotsSection: React.FC<{ sessionId: string }> = ({
  sessionId,
}) => {
  const { data, isLoading, isError, refetch, isFetching } =
    useGetApiBuddyReviewSessionsSessionIdFacesnapshots(sessionId);
  const d = (data as any)?.data;
  const snapshots = d?.snapshots ?? [];

  if (isLoading) return <Spin />;
  if (isError)
    return (
      <Alert
        type="error"
        showIcon
        message="Failed to load face snapshots"
        action={
          <Button size="small" onClick={() => refetch()}>
            Retry
          </Button>
        }
      />
    );
  if (!snapshots.length)
    return (
      <Alert
        type="info"
        showIcon
        message="No face snapshots for this session"
        description="One frame is captured on every liveness check — the identity check on the consent screen, then a presence check each minute of the interview. Sessions recorded before this feature shipped, or that ended before the first check, have none."
      />
    );

  return (
    <Card
      size="small"
      title={`Face Snapshots (${snapshots.length})`}
      extra={
        <Tooltip title="Image links are signed URLs valid for 1 hour — reload if images stop loading.">
          <Button size="small" loading={isFetching} onClick={() => refetch()}>
            Reload Broken Images
          </Button>
        </Tooltip>
      }
    >
      <Image.PreviewGroup>
        <Row gutter={[16, 16]}>
          {snapshots.map((snap: any) => (
            <Col key={snap.artifactId} xs={24} sm={12} lg={8} xl={6}>
              <FaceSnapshotCard snap={snap} />
            </Col>
          ))}
        </Row>
      </Image.PreviewGroup>
    </Card>
  );
};

// ─── Rescore (local addition) ───────────────────────────────────────────────
// The hosted admin never surfaced POST /api/buddy/review/rescore in the UI; the
// local port adds a small dialog for it. The route is keyed by submitIds
// and/or challengeId (not sessionId), so the reviewer enters them here
// (prefilled when the session payload carries them).
const RescoreButton: React.FC<{ sessionId: string }> = ({ sessionId }) => {
  const [open, setOpen] = useState(false);
  const [submitIdsText, setSubmitIdsText] = useState('');
  const [challengeIdText, setChallengeIdText] = useState('');
  const { data } = useQuery(
    ['buddy-review-session', sessionId],
    () =>
      customInstance<any>({
        url: `/api/buddy/review/sessions/${sessionId}`,
        method: 'get',
      }),
    { retry: false }
  );
  const s = (data as any)?.data;
  useEffect(() => {
    if (s?.submitId && !submitIdsText) setSubmitIdsText(String(s.submitId));
    if (s?.challengeId && !challengeIdText)
      setChallengeIdText(String(s.challengeId));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [s?.submitId, s?.challengeId]);
  const mutation = usePostApiBuddyReviewRescore({
    mutation: {
      onSuccess: (res: any) => {
        message.success(
          `Rescore enqueued for ${res?.data?.enqueued ?? 0} session(s)`
        );
        setOpen(false);
      },
      onError: (err: any) => {
        message.error(err?.message ?? 'Rescore failed');
      },
    },
  });
  const submitIds = submitIdsText
    .split(/[\s,]+/)
    .map((x) => Number(x))
    .filter((n) => Number.isInteger(n) && n > 0);
  const challengeId = Number(challengeIdText) || undefined;
  return (
    <>
      <Button size="small" onClick={() => setOpen(true)}>
        Rescore…
      </Button>
      <Modal
        open={open}
        title="Re-run post-session scoring"
        onCancel={() => setOpen(false)}
        okText="Enqueue rescore"
        okButtonProps={{
          disabled: !submitIds.length && !challengeId,
          loading: mutation.isLoading,
        }}
        onOk={() =>
          mutation.mutate({
            data: {
              ...(submitIds.length ? { submitIds } : {}),
              ...(challengeId ? { challengeId } : {}),
            },
          })
        }
      >
        <Space direction="vertical" style={{ width: '100%' }}>
          <Text type="secondary">
            POST /api/buddy/review/rescore — provide submit ids and/or a
            challenge id.
          </Text>
          <Input
            addonBefore="Submit IDs"
            placeholder="e.g. 123, 456"
            value={submitIdsText}
            onChange={(e) => setSubmitIdsText(e.target.value)}
          />
          <Input
            addonBefore="Challenge ID"
            placeholder="optional — rescores every session of the challenge"
            value={challengeIdText}
            onChange={(e) => setChallengeIdText(e.target.value)}
          />
        </Space>
      </Modal>
    </>
  );
};

// ─── Main Detail Component ─────────────────────────────────────────────────

export const BuddyReviewerSessionDetail: React.FC<{ sessionId: string }> = ({
  sessionId,
}) => {
  const router = useRouter();
  // Buddy Tech sessions get their own score card; the endpoint answers 400 for
  // other tracks, which simply leaves the tab out.
  const { data: techReview } = useQuery(['buddy-tech-review', sessionId], () => techApi.review(sessionId), {
    retry: false,
    refetchInterval: (d) => (d && !d.report ? 5000 : false),
  });

  return (
    <Space direction="vertical" style={{ width: '100%' }} size="large">
      <Space>
        <Button
          icon={<ArrowLeftOutlined />}
          type="text"
          onClick={() => router.push(PageConstant.BUDDY_REVIEWER_SESSIONS)}
        >
          Back to Sessions
        </Button>
        <RescoreButton sessionId={sessionId} />
      </Space>

      <div>
        <Title level={4} style={{ margin: 0, marginBottom: 12 }}>
          Session:{' '}
          <Text code style={{ fontSize: 14 }}>
            {sessionId}
          </Text>
        </Title>
        <SessionOverview sessionId={sessionId} />
        <AssessmentStatus sessionId={sessionId} />
        <TechnicalProblems sessionId={sessionId} />
      </div>

      <Tabs
        key={techReview ? 'tech' : 'general'}
        defaultActiveKey={techReview ? 'tech' : 'report'}
        items={[
          ...(techReview ? [{ key: 'tech', label: 'Technical interview', children: <TechReviewTab data={techReview} /> }] : []),
          { key: 'report', label: 'Report', children: <ReportTab sessionId={sessionId} /> },
          { key: 'transcript', label: 'Transcript', children: <TranscriptTab sessionId={sessionId} /> },
          { key: 'summary', label: 'Summary', children: <SummaryTab sessionId={sessionId} /> },
          { key: 'scorecard', label: 'Scorecard', children: <ScorecardTab sessionId={sessionId} /> },
          { key: 'qa', label: 'Q&A', children: <QATab sessionId={sessionId} /> },
          { key: 'disposition', label: 'Disposition', children: <DispositionTab sessionId={sessionId} /> },
          {
            key: 'debug',
            label: (
              <span>
                <BugOutlined /> Debug
              </span>
            ),
            children: <DebugTab sessionId={sessionId} />,
          },
        ]}
      />
    </Space>
  );
};
