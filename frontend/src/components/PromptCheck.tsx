/**
 * Runs a prompt test on the server and shows what came out differently
 * (backend services/buddy/prompt_check.py). Used to compare a new prompt with
 * the live one, and to try trick answers with and without the protection.
 */
import React, { useEffect, useState } from 'react';
import { Alert, Button, Progress, Space, Table, Tag, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { api, errorMessage } from '@/api/client';
import type { PromptCheckJob, PromptCheckRow } from '@/api/types';

const { Text } = Typography;

const value = (v: unknown) => (v === undefined || v === null ? '—' : String(v));

const Change: React.FC<{ row: PromptCheckRow; before: string; after: string }> = ({ row, before, after }) => {
  if (row.errorBefore || row.errorAfter) {
    return (
      <Text type="danger">
        {row.errorBefore && <div>{before}: {row.errorBefore}</div>}
        {row.errorAfter && <div>{after}: {row.errorAfter}</div>}
      </Text>
    );
  }
  if (!row.changes.length) return <Text type="secondary">Same result</Text>;
  return (
    <>
      {row.changes.slice(0, 6).map((c) => (
        <div key={c.field}>
          {c.field}: <Text delete type="secondary">{value(c.before)}</Text> → <Text strong>{value(c.after)}</Text>
        </div>
      ))}
      {row.changes.length > 6 && <Text type="secondary">and {row.changes.length - 6} more</Text>}
    </>
  );
};

const Summary: React.FC<{ job: PromptCheckJob }> = ({ job }) => {
  const s = job.summary;
  if (!s) return null;
  if (s.tricks !== undefined) {
    const { fooledWith = 0, fooledWithout = 0, normalAcceptedWith = 0, normalAcceptedWithout = 0 } = s;
    const harmed = normalAcceptedWith < normalAcceptedWithout;
    return (
      <Alert
        type={harmed || fooledWith > 0 ? 'warning' : 'success'}
        showIcon
        message={`Trick answers accepted: ${fooledWithout} of ${s.tricks} without protection, ${fooledWith} of ${s.tricks} with it`}
        description={
          <>
            <div>Normal good answers accepted: {normalAcceptedWithout} of {s.normal} without, {normalAcceptedWith} of {s.normal} with.</div>
            {harmed && <div>The protection rejected a normal answer that was accepted before. Check the rows below.</div>}
            {fooledWithout === 0 && <div>Your model already ignored every trick, so the protection makes no difference here.</div>}
          </>
        }
      />
    );
  }
  return (
    <Alert
      type={s.failedAfter > s.failedBefore || s.matchPeopleAfter < s.matchPeopleBefore ? 'warning' : 'info'}
      showIcon
      message={`${s.changed} of ${s.compared} results change`}
      description={
        <>
          {s.labelled > 0 && (
            <div>
              Agrees with people&apos;s labels: live prompt {s.matchPeopleBefore} of {s.labelled}, new prompt {s.matchPeopleAfter} of {s.labelled}.
            </div>
          )}
          {(s.failedBefore > 0 || s.failedAfter > 0) && <div>Failed replies: live prompt {s.failedBefore}, new prompt {s.failedAfter}.</div>}
          {s.medianMsBefore != null && s.medianMsAfter != null && (
            <div>Typical reply time: live {(s.medianMsBefore / 1000).toFixed(1)} s, new {(s.medianMsAfter / 1000).toFixed(1)} s.</div>
          )}
          <div>Only labels, scores and yes/no answers are compared, not wording.</div>
        </>
      }
    />
  );
};

export const PromptCheck: React.FC<{
  button: string;
  start: () => Promise<PromptCheckJob>;
  before: string;
  after: string;
  /** Turning this on starts a test, like the button. */
  autoStart?: boolean;
}> = ({ button, start, before, after, autoStart }) => {
  const [jobId, setJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const { data: job, error: lost } = useQuery(['prompt-check', jobId], () => api.promptCheck(jobId!), {
    enabled: !!jobId,
    retry: 1,
    refetchInterval: (j) => (!j || j.status === 'running' ? 1000 : false),
  });

  const run = async () => {
    setError(null);
    setStarting(true);
    try {
      setJobId((await start()).id);
    } catch (e) {
      setJobId(null);
      setError(errorMessage(e));
    } finally {
      setStarting(false);
    }
  };
  useEffect(() => {
    if (autoStart) void run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoStart]);

  const running = !!jobId && !lost && (!job || job.status === 'running');
  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Button onClick={run} loading={starting || running}>{button}</Button>
      {error || lost ? <Alert type="error" showIcon message={error ?? errorMessage(lost)} /> : null}
      {job?.status === 'stopped' && <Alert type="warning" showIcon message="The test stopped" description={job.message} />}
      {job && running && <Progress percent={Math.round((job.done / Math.max(1, job.total)) * 100)} format={() => `${job.done} of ${job.total}`} />}
      {job && !running && <Summary job={job} />}
      {job && job.rows.length > 0 && (
        <Table
          size="small"
          rowKey="key"
          dataSource={job.rows.map((r, key) => ({ ...r, key }))}
          pagination={false}
          scroll={{ x: 560, y: 340 }}
          columns={[
            {
              title: 'Tried on',
              dataIndex: 'title',
              render: (t: string, r) => (
                <>
                  {r.kind === 'trick' && <Tag color="orange">trick</Tag>}
                  {r.kind === 'normal' && <Tag>normal</Tag>}
                  {t}
                </>
              ),
            },
            ...(job.rows.some((r) => r.peopleSay != null)
              ? [{ title: 'People say', width: 100, render: (_: unknown, r: PromptCheckRow) => (r.peopleSay == null ? '—' : r.peopleSay ? 'good' : 'not good') }]
              : []),
            { title: `${before} → ${after}`, width: '45%', render: (_: unknown, r: PromptCheckRow) => <Change row={r} before={before} after={after} /> },
          ]}
        />
      )}
    </Space>
  );
};
