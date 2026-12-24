/**
 * Local-only: turn features on and off, and see whether each one helps
 * (backend services/buddy/feature_switches.py).
 */
import React from 'react';
import { Alert, App, Card, Skeleton, Space, Switch, Table, Tag, Typography } from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, errorMessage } from '@/api/client';
import type { FeatureGroupResult, FeatureSwitch } from '@/api/types';
import { PromptCheck } from '@/components/PromptCheck';
import { FEATURES_KEY } from '@/lib/features';

const { Title, Text, Paragraph } = Typography;
/** Below this many interviews on each side, a difference is mostly chance. */
const ENOUGH = 10;

type Measure = [label: string, read: (g: FeatureGroupResult) => React.ReactNode];
const interviews: Measure = ['Interviews', (g) => g.interviews];
const score: Measure = ['Average score', (g) => (g.averageScore == null ? '—' : `${g.averageScore} (${g.scored} scored)`)];
const doubtful: Measure = ['Answers marked as doubtful', (g) => (g.answersChecked ? `${g.answersDoubtful} of ${g.answersChecked}` : '—')];
const MEASURES: Partial<Record<FeatureSwitch['key'], Measure[]>> = {
  answer_guard: [interviews, score],
  prepare_at_invite: [interviews, ['Typical wait for the questions', (g) => (g.medianWaitSeconds == null ? '—' : `${g.medianWaitSeconds} s`)]],
  problem_reports: [interviews, ['With a problem on record', (g) => g.withProblems]],
  larger_speech_model: [interviews, doubtful],
};

const Results: React.FC<{ f: FeatureSwitch }> = ({ f }) => {
  const measures = MEASURES[f.key];
  if (!f.results || !measures) return null;
  const { on, off } = f.results;
  return (
    <>
      <Table
        size="small"
        pagination={false}
        rowKey="label"
        style={{ maxWidth: 560 }}
        dataSource={measures.map(([label, read]) => ({ label, on: read(on), off: read(off) }))}
        columns={[
          { title: 'Interviews so far', dataIndex: 'label' },
          { title: 'With it on', dataIndex: 'on' },
          { title: 'With it off', dataIndex: 'off' },
        ]}
      />
      {Math.min(on.interviews, off.interviews) < ENOUGH && (
        <Text type="secondary">Wait for about {ENOUGH} interviews on each side before you trust a difference.</Text>
      )}
    </>
  );
};

export const FeatureSwitchesPage: React.FC = () => {
  const { message } = App.useApp();
  const qc = useQueryClient();
  const { data, error, isLoading } = useQuery(['features'], api.features);
  const set = useMutation((v: { f: FeatureSwitch; on: boolean }) => api.setFeature(v.f.key, v.on), {
    onSuccess: (_, v) => {
      void message.success(`${v.f.title}: ${v.on ? 'on' : 'off'}`);
      void qc.invalidateQueries(['features']);
      void qc.invalidateQueries(FEATURES_KEY);
    },
    onError: (e) => void message.error(errorMessage(e)),
  });

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <div>
        <Title level={4} style={{ marginBottom: 4 }}>Feature switches</Title>
        <Text type="secondary">
          Turn a feature on or off and compare. An interview keeps the switches it started with, so a change only affects interviews that start after it.
        </Text>
      </div>
      {isLoading && <Skeleton active />}
      {error ? <Alert type="error" showIcon message={errorMessage(error)} /> : null}
      {data?.map((f) => (
        <Card
          key={f.key}
          size="small"
          title={<Space>{f.title}<Tag color={f.on ? 'green' : 'default'}>{f.on ? 'On' : 'Off'}</Tag></Space>}
          extra={
            <Switch
              checked={f.on}
              aria-label={f.title}
              loading={set.isLoading && set.variables?.f.key === f.key}
              onChange={(on) => set.mutate({ f, on })}
            />
          }
        >
          <Paragraph style={{ marginBottom: 8 }}>{f.what}</Paragraph>
          <Paragraph type="secondary" style={{ marginBottom: f.results ? 12 : 0 }}><b>Does it work?</b> {f.howToTell}</Paragraph>
          <Results f={f} />
          {f.key === 'answer_guard' && (
            <div style={{ marginTop: 12 }}>
              <PromptCheck button="Run the trick answers" start={api.testAnswerGuard} before="Without" after="With" />
            </div>
          )}
        </Card>
      ))}
    </Space>
  );
};

export default FeatureSwitchesPage;
