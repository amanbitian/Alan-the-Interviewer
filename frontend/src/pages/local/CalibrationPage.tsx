/**
 * Expert ratings (local addition; backend buddy/assessment/calibration.py).
 * "Rate interviews": people rate finished interviews BLIND — transcript and
 * code only, no Buddy result. "Agreement": how often Buddy agrees with them,
 * how harsh it is, and whether that differs by group (fairness).
 */
import React, { useEffect, useMemo, useState } from 'react';
import {
  Alert, App, Button, Card, Col, Descriptions, Empty, Input, Radio, Row, Space, Statistic, Table, Tabs, Tag, Typography,
} from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, errorMessage } from '@/api/client';
import { useFeature } from '@/lib/features';
import { ReviewerDecisionsTab } from './ReviewerDecisionsTab';
import type { CalibrationGroupRow, CalibrationRating, ExpertRecommendation } from '@/api/types';

const { Title, Text, Paragraph } = Typography;
const RATER_KEY = 'alan.calibration.rater';
const REC_LABEL: Record<ExpertRecommendation, string> = { advance: 'Advance', review: 'Review', do_not_advance: 'Do not advance' };
const pct = (v: number | null | undefined) => (v == null ? '—' : `${Math.round(v * 100)}%`);
const shortTrack = (t: string) => t.replace('non_technical_authenticity_screen', 'general').replace('domain_expertise_screen', 'domain').replace('technical_interview', 'technical');

function loadRater(): string {
  try {
    return localStorage.getItem(RATER_KEY) ?? '';
  } catch {
    return '';
  }
}

const RateTab: React.FC = () => {
  const { message } = App.useApp();
  const qc = useQueryClient();
  const [rater, setRater] = useState(loadRater);
  const [selected, setSelected] = useState<string | null>(null);
  const [form, setForm] = useState<Partial<CalibrationRating>>({});
  const queue = useQuery(['calibration-queue', rater], () => api.calibrationQueue(rater || undefined));
  const material = useQuery(['calibration-material', selected], () => api.calibrationMaterial(selected!), { enabled: !!selected });

  useEffect(() => {
    try {
      localStorage.setItem(RATER_KEY, rater);
    } catch {
      /* storage unavailable */
    }
  }, [rater]);
  useEffect(() => setForm({}), [selected]);

  const save = useMutation(() => api.calibrationRate(selected!, { ...(form as CalibrationRating), rater }), {
    onSuccess: () => {
      message.success('Rating saved');
      qc.invalidateQueries(['calibration-queue']);
      qc.invalidateQueries(['calibration-report']);
      const next = (queue.data ?? []).find((q) => q.sessionId !== selected && !q.ratedByYou);
      setSelected(next ? next.sessionId : null);
    },
    onError: (e) => message.error(errorMessage(e)),
  });

  return (
    <Row gutter={[16, 16]}>
      <Col xs={24} lg={9}>
        <Card size="small" title="Interviews to rate">
          <Space direction="vertical" style={{ width: '100%' }}>
            <Input addonBefore="Your name or initials" value={rater} maxLength={80} onChange={(e) => setRater(e.target.value)} />
            <Text type="secondary" style={{ fontSize: 12 }}>
              Rate without opening Buddy&apos;s report first. Two people rating the same interview shows whether the standard is clear.
            </Text>
            <Table
              size="small"
              rowKey="sessionId"
              loading={queue.isLoading}
              dataSource={queue.data ?? []}
              pagination={{ pageSize: 12 }}
              onRow={(r) => ({ onClick: () => setSelected(r.sessionId), style: { cursor: 'pointer' } })}
              rowClassName={(r) => (r.sessionId === selected ? 'ant-table-row-selected' : '')}
              columns={[
                { title: 'Role', dataIndex: 'role', render: (v, r) => <Space direction="vertical" size={0}><Text>{v || '—'}</Text><Text type="secondary" style={{ fontSize: 12 }}>{shortTrack(r.track)}</Text></Space> },
                { title: 'Ratings', dataIndex: 'ratings', width: 80 },
                { title: '', key: 'you', width: 70, render: (_, r) => (r.ratedByYou ? <Tag color="green">done</Tag> : null) },
              ]}
            />
          </Space>
        </Card>
      </Col>
      <Col xs={24} lg={15}>
        {!selected ? (
          <Card><Empty description="Pick an interview to rate" /></Card>
        ) : material.isLoading ? (
          <Card loading />
        ) : material.data ? (
          <Space direction="vertical" style={{ width: '100%' }}>
            <Card size="small" title={`${material.data.role || 'Interview'} · ${shortTrack(material.data.track)}`}>
              <div style={{ maxHeight: 420, overflow: 'auto' }}>
                {material.data.transcript.map((t, i) => (
                  <Paragraph key={i} style={{ marginBottom: 8 }}>
                    <Tag color={t.role === 'interviewer' ? 'blue' : 'green'}>{t.role === 'interviewer' ? 'Buddy' : 'Candidate'}</Tag>
                    {t.typed && <Tag>typed</Tag>}
                    {t.text || <Text type="secondary">(no answer)</Text>}
                  </Paragraph>
                ))}
              </div>
              {material.data.code.map((c) => (
                <div key={c.sectionId}>
                  <Text strong>Final code · {c.sectionId} · {c.language}</Text>
                  <pre className="buddy-tech-example" style={{ maxHeight: 260, overflow: 'auto' }}>{c.code}</pre>
                </div>
              ))}
            </Card>
            <Card size="small" title="Your rating">
              <Space direction="vertical" style={{ width: '100%' }}>
                <div>
                  <Text strong>Recommendation </Text>
                  <Radio.Group value={form.recommendation} onChange={(e) => setForm({ ...form, recommendation: e.target.value })}
                    options={(Object.keys(REC_LABEL) as ExpertRecommendation[]).map((k) => ({ value: k, label: REC_LABEL[k] }))} />
                </div>
                <div>
                  <Text strong>Overall against the role and level (1–5) </Text>
                  <Radio.Group value={form.overall} onChange={(e) => setForm({ ...form, overall: e.target.value })}
                    options={[1, 2, 3, 4, 5].map((n) => ({ value: n, label: String(n) }))} />
                </div>
                <div>
                  <Text strong>Transcript matches what was said </Text>
                  <Radio.Group value={form.transcriptQuality} onChange={(e) => setForm({ ...form, transcriptQuality: e.target.value })}
                    options={[{ value: 'accurate', label: 'Accurate' }, { value: 'minor_errors', label: 'Minor errors' }, { value: 'major_errors', label: 'Major errors' }]} />
                </div>
                <Input.TextArea rows={2} maxLength={4000} placeholder="Notes (optional)" value={form.notes ?? ''}
                  onChange={(e) => setForm({ ...form, notes: e.target.value })} />
                <Button type="primary" disabled={!rater.trim() || !form.recommendation} loading={save.isLoading} onClick={() => save.mutate()}>
                  Save and next
                </Button>
              </Space>
            </Card>
          </Space>
        ) : (
          <Alert type="error" showIcon message={errorMessage(material.error)} />
        )}
      </Col>
    </Row>
  );
};

const GroupTable: React.FC<{ title: string; rows: CalibrationGroupRow[] }> = ({ title, rows }) => (
  <Card size="small" title={title}>
    <Table size="small" rowKey="group" pagination={false} dataSource={rows} columns={[
      { title: 'Group', dataIndex: 'group', render: (v) => String(v).replace(/_/g, ' ') },
      { title: 'Interviews', dataIndex: 'interviews', width: 100 },
      { title: 'Agreement', dataIndex: 'agreement', render: pct, width: 110 },
      { title: 'Buddy advances', dataIndex: 'buddyAdvanceRate', render: pct, width: 130 },
      { title: 'People advance', dataIndex: 'expertAdvanceRate', render: pct, width: 140 },
      { title: 'Buddy − people (1–5)', dataIndex: 'overallMeanDiff', render: (v) => (v == null ? '—' : v > 0 ? `+${v}` : v), width: 160 },
    ]} />
  </Card>
);

const AgreementTab: React.FC = () => {
  const report = useQuery(['calibration-report'], api.calibrationReport);
  const r = report.data;
  const matrixRows = useMemo(() => (r ? (Object.keys(REC_LABEL) as ExpertRecommendation[]).map((k) => ({ key: k, ...r.summary.confusion[k] })) : []), [r]);
  if (report.isLoading) return <Card loading />;
  if (!r) return <Alert type="error" showIcon message={errorMessage(report.error)} />;
  const s = r.summary;
  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Alert showIcon type={r.verdict === 'meets the targets' ? 'success' : r.verdict === 'below the targets' ? 'warning' : 'info'}
        message={`Buddy vs people: ${r.verdict}`}
        description={`Targets: at least ${pct(r.targets.agreement)} same recommendation and at most ${pct(r.targets.maxFalseNonAdvance)} false "do not advance", on at least ${r.targets.minSample} rated interviews.`} />
      <Row gutter={16}>
        <Col xs={12} md={6}><Statistic title="Rated interviews" value={s.interviews} /></Col>
        <Col xs={12} md={6}><Statistic title="Same recommendation" value={pct(s.agreement)} /></Col>
        <Col xs={12} md={6}><Statistic title="False do-not-advance" value={pct(s.falseNonAdvance)} suffix={<Text type="secondary" style={{ fontSize: 12 }}>of {s.expertAdvanceCases}</Text>} /></Col>
        <Col xs={12} md={6}><Statistic title="People agree with each other" value={pct(s.raterAgreement)} suffix={s.raterKappa != null ? <Text type="secondary" style={{ fontSize: 12 }}>κ {s.raterKappa}</Text> : undefined} /></Col>
      </Row>
      <Descriptions size="small" bordered column={{ xs: 1, md: 2 }}>
        <Descriptions.Item label="Buddy − people, overall score (1–5)">{s.overallMeanDiff ?? '—'} (+ = Buddy scores higher)</Descriptions.Item>
        <Descriptions.Item label="Average size of the difference">{s.overallMeanAbsDiff ?? '—'}</Descriptions.Item>
      </Descriptions>
      <Card size="small" title="Recommendations: people (rows) vs Buddy (columns)">
        <Table size="small" pagination={false} dataSource={matrixRows} columns={[
          { title: 'People said', dataIndex: 'key', render: (k: ExpertRecommendation) => <Text strong>{REC_LABEL[k]}</Text> },
          ...(Object.keys(REC_LABEL) as ExpertRecommendation[]).map((k) => ({ title: `Buddy: ${REC_LABEL[k]}`, dataIndex: k })),
        ]} />
      </Card>
      <Title level={5} style={{ margin: 0 }}>Fairness: is Buddy harsher than people for any group?</Title>
      <GroupTable title="Spoken vs typed answers" rows={r.fairness.inputMode} />
      <GroupTable title="Transcript quality (as people judged it)" rows={r.fairness.transcriptQuality} />
      <GroupTable title="Interview track" rows={r.fairness.track} />
    </Space>
  );
};

export const CalibrationPage: React.FC = () => {
  const reviewers = useFeature('reviewer_tracking');
  return (
  <Space direction="vertical" size="large" style={{ width: '100%' }}>
    <div>
      <Title level={4} style={{ marginBottom: 4 }}>Expert ratings</Title>
      <Text type="secondary">Check Buddy against people before trusting its recommendations: rate finished interviews blind, then compare.</Text>
    </div>
    <Tabs items={[{ key: 'rate', label: 'Rate interviews', children: <RateTab /> }, { key: 'agreement', label: 'Agreement and fairness', children: <AgreementTab /> },
      ...(reviewers ? [{ key: 'reviewers', label: 'Reviewer decisions', children: <ReviewerDecisionsTab /> }] : [])]} />
  </Space>
  );
};

export default CalibrationPage;
