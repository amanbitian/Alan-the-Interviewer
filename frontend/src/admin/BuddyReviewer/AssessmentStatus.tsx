/**
 * Assessment V2-lite status (local addition): is the result complete, what was
 * not assessed, which policy rule decided the recommendation, what may make
 * the evidence less reliable, and what the interview ran with (the manifest).
 * Reads `report.assessment` from the reviewer report (backend
 * buddy/assessment/outcome.py). Renders nothing for reports written before it.
 */
import React from 'react';
import { Alert, Card, Collapse, Descriptions, Space, Table, Tag, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { useGetApiBuddyReviewSessionsSessionIdReport } from '@/api/compat';
import { api } from '@/api/client';

const { Text } = Typography;

interface Unassessed { id: string; label: string; reason: string }
interface AssessmentBlock {
  policyVersion: string;
  reportVersion?: number;
  earlierVersions?: number;
  status: 'complete' | 'incomplete' | 'review';
  completeness: { required: number; assessed: number; unassessed: Unassessed[] };
  reliability: { notes: string[] };
  recommendation: {
    rule: string; text: string; action: string | null; trackAction: string | null;
    trackRule: string | null; overridden: boolean;
  };
  manifest?: {
    start?: Record<string, any>;
    evaluation?: { models?: string[]; inputModes?: { voice: number; typed: number }; calls?: Array<Record<string, any>> } & Record<string, any>;
  } | null;
}

const STATUS: Record<AssessmentBlock['status'], { color: string; label: string; alert: 'success' | 'warning' | 'info' }> = {
  complete: { color: 'green', label: 'Complete', alert: 'success' },
  incomplete: { color: 'orange', label: 'Incomplete', alert: 'warning' },
  review: { color: 'gold', label: 'Needs review', alert: 'info' },
};

const words = (s?: string | null) => (s ? s.replace(/_/g, ' ') : '—');

export const AssessmentStatus: React.FC<{ sessionId: string }> = ({ sessionId }) => {
  const { data } = useGetApiBuddyReviewSessionsSessionIdReport(sessionId);
  const block: AssessmentBlock | undefined = (data as any)?.data?.report?.assessment;
  const earlier = block?.earlierVersions ?? 0;
  const versions = useQuery(['report-versions', sessionId], () => api.reportVersions(sessionId), { enabled: earlier > 0 });
  if (!block) return null;
  const st = STATUS[block.status] ?? STATUS.review;
  const rec = block.recommendation;
  const start = block.manifest?.start;
  const evaluation = block.manifest?.evaluation;
  return (
    <Card size="small" style={{ marginBottom: 16 }}
      title={<Space wrap><span>Assessment</span><Tag color={st.color}>{st.label}</Tag>
        <Text type="secondary" style={{ fontSize: 12 }}>policy {block.policyVersion}</Text>
        {block.reportVersion ? <Text type="secondary" style={{ fontSize: 12 }}>· report v{block.reportVersion}{earlier ? ` (replaces ${earlier} earlier)` : ''}</Text> : null}</Space>}>
      <Space direction="vertical" style={{ width: '100%' }}>
        {block.status !== 'complete' && (
          <Alert type={st.alert} showIcon message={rec.text}
            description={rec.overridden
              ? `The interview track recommended "${words(rec.trackAction)}"; the assessment policy changed it to "${words(rec.action)}". Missing evidence is never counted as a low score.`
              : undefined} />
        )}
        <Descriptions size="small" column={{ xs: 1, sm: 2, md: 3 }}>
          <Descriptions.Item label="Required parts assessed">
            {block.completeness.assessed} of {block.completeness.required}
          </Descriptions.Item>
          <Descriptions.Item label="Rule that decided">{words(rec.rule)}</Descriptions.Item>
          <Descriptions.Item label="Track's own rule">{words(rec.trackRule)}</Descriptions.Item>
        </Descriptions>
        {block.completeness.unassessed.length > 0 && (
          <div>
            <Text strong>Not assessed</Text>
            <ul style={{ margin: '4px 0 0', paddingLeft: 18 }}>
              {block.completeness.unassessed.map((u) => (
                <li key={u.id}><Text>{u.label}</Text> <Text type="secondary">— {u.reason}</Text></li>
              ))}
            </ul>
          </div>
        )}
        {block.reliability.notes.length > 0 && (
          <div>
            <Text strong>Reliability notes</Text>
            <ul style={{ margin: '4px 0 0', paddingLeft: 18 }}>
              {block.reliability.notes.map((n) => <li key={n}><Text>{n}</Text></li>)}
            </ul>
          </div>
        )}
        {earlier > 0 && (
          <Collapse size="small" items={[{
            key: 'history',
            label: `Earlier reports (${earlier}) — kept when the interview was rescored`,
            children: (
              <Table size="small" rowKey="version" pagination={false} loading={versions.isLoading} dataSource={versions.data ?? []}
                columns={[
                  { title: 'Version', dataIndex: 'version', width: 80, render: (v) => `v${v}` },
                  { title: 'Status', dataIndex: 'status', render: (v) => v ?? '—' },
                  { title: 'Recommendation', dataIndex: 'recommendedAction', render: (v) => words(v) },
                  { title: 'Made', dataIndex: 'generatedAt', render: (v) => (v ? new Date(v).toLocaleString() : '—') },
                  { title: 'Replaced', dataIndex: 'supersededAt', render: (v) => (v ? new Date(v).toLocaleString() : '—') },
                ]} />
            ),
          }]} />
        )}
        {block.manifest && (
          <Collapse size="small" items={[{
            key: 'manifest',
            label: (
              <Space wrap>
                <span>What this interview ran with</span>
                {(evaluation?.models ?? []).map((m) => <Tag key={m}>{m}</Tag>)}
                {evaluation?.inputModes && (
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {evaluation.inputModes.voice} spoken · {evaluation.inputModes.typed} typed answers
                  </Text>
                )}
              </Space>
            ),
            children: (
              <Space direction="vertical" style={{ width: '100%' }}>
                {start && (
                  <Descriptions size="small" column={{ xs: 1, md: 2 }} bordered>
                    <Descriptions.Item label="Recorded at start">{start.recordedAt ?? '—'}{start.reconstructedAtScoring ? ' (reconstructed at scoring)' : ''}</Descriptions.Item>
                    <Descriptions.Item label="Runtime">{start.runtime?.llmRuntime ?? '—'}{start.runtime?.strictOffline ? ' · strict offline' : ''}</Descriptions.Item>
                    <Descriptions.Item label="Plan">{start.plan?.promptVersion ?? '—'} · {start.plan?.digest ?? ''}</Descriptions.Item>
                    <Descriptions.Item label="Challenge config">{start.challenge?.configDigest ?? '—'}</Descriptions.Item>
                    <Descriptions.Item label="Speech to text">{start.runtime?.speechToText?.whisperModel ?? '—'} on {start.runtime?.speechToText?.whisperDevice ?? '—'}</Descriptions.Item>
                    <Descriptions.Item label="Voice">{start.voice ? `cloned (${start.voice.profileId?.slice(0, 8)})` : start.runtime?.textToSpeech?.provider ?? '—'}</Descriptions.Item>
                  </Descriptions>
                )}
                <pre className="buddy-tech-example" style={{ maxHeight: 320, overflow: 'auto', fontSize: 11 }}>
                  {JSON.stringify(block.manifest, null, 2)}
                </pre>
              </Space>
            ),
          }]} />
        )}
      </Space>
    </Card>
  );
};
