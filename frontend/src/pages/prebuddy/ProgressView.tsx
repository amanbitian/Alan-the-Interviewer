/** Are you ready? The assessment, the next step and six measures. On the last day also the readiness report. */
import React from 'react';
import { Button, Card, Skeleton, Space, Typography } from 'antd';
import { CheckCircleFilled, ClockCircleOutlined, MinusCircleOutlined } from '@ant-design/icons';
import { useQuery } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router-dom';
import { prepApi, type Prep, type ReadyMeasure, type ReadyReport } from '@/api/coach';
import { Trouble } from '@/pages/coach/parts';
import { useCandidateId } from '@/pages/local/practiceCandidate';

const { Text, Title } = Typography;

const Measure: React.FC<{ m: ReadyMeasure }> = ({ m }) => {
  // Not measured is grey, never red.
  const measured = m.ok !== null && m.ok !== undefined;
  const icon = !measured ? <MinusCircleOutlined /> : m.ok ? <CheckCircleFilled style={{ color: '#2b8a3e' }} /> : <ClockCircleOutlined style={{ color: '#d9730d' }} />;
  return (
    <div className="co-item" style={measured ? undefined : { color: 'var(--buddy-muted)' }}>
      <div>
        <div className="co-row">{icon}<span>{m.label}</span></div>
        <Text type="secondary" style={{ fontSize: 13 }}>Fine when: {m.need}</Text>
      </div>
      <div style={{ textAlign: 'right' }}>
        <b>{m.text || '–'}</b>
        <div><Text type="secondary" style={{ fontSize: 13 }}>{!measured ? 'Not enough to measure' : m.ok ? 'Fine' : 'Not there yet'}</Text></div>
      </div>
    </div>
  );
};

const Report: React.FC<{ report: ReadyReport }> = ({ report: r }) => {
  const part = (title: string, lines: React.ReactNode[]) => lines.length > 0 && (
    <div>
      <b>{title}</b>
      <ul style={{ margin: '4px 0 0', paddingLeft: 18 }}>{lines.map((line, i) => <li key={i}>{line}</li>)}</ul>
    </div>
  );
  return (
    <Card title="Your readiness report">
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        {part('What is strong', (r.strong ?? []).map((x) => x.label))}
        {part('What to avoid', (r.avoid ?? []).map((x) => <>{x.label}: <Text type="secondary">{x.tip}</Text></>))}
        {part('Three sentences to remember', (r.sentences ?? []).map((x) => <>{x.text} <Text type="secondary">({x.about}. {x.from})</Text></>))}
        {part('Your best stories', (r.stories ?? []).map((x) => <>{x.text} <Text type="secondary">({x.about})</Text></>))}
        {r.message && <Text>{r.message}</Text>}
      </Space>
    </Card>
  );
};

export const ProgressView: React.FC<{ prep: Prep }> = ({ prep }) => {
  const navigate = useNavigate();
  const me = useCandidateId();
  const { data, error, refetch } = useQuery(['coach', me, 'ready'], prepApi.ready, { retry: false });
  if (!data) return error ? <Trouble error={error} onRetry={() => void refetch()} /> : <Skeleton active />;
  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Card>
        <Title level={3}>{data.assessment}</Title>
        {data.next?.text && <p><b>Next:</b> {data.next.text}</p>}
        {prep.progress && <p>{prep.progress.done} of {prep.progress.planned} tasks done.</p>}
        {data.note && <Text type="secondary">{data.note}</Text>}
      </Card>
      {prep.today?.report && data.report && <Report report={data.report} />}
      <Card title="What Buddy looks at" extra={<Button size="small" onClick={() => navigate('/skill-map')}>Skill map</Button>}>
        {(data.measures ?? []).map((m) => <Measure key={m.id} m={m} />)}
      </Card>
      <Link to="/pre-buddy">Go to today’s tasks</Link>
    </Space>
  );
};
