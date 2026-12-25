/** Today's tasks, with one Start button for the next one. */
import React, { useState } from 'react';
import { Alert, App, Button, Card, Dropdown, Empty, Modal, Space, Tag, Typography } from 'antd';
import { CheckCircleFilled, EllipsisOutlined } from '@ant-design/icons';
import { useMutation } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { friendly, prepApi, type Prep, type PrepTask } from '@/api/coach';
import { familyLabel, openStart } from '@/pages/coach/parts';

const { Text } = Typography;

export const TodayView: React.FC<{ prep: Prep; onChanged: () => Promise<unknown>; onAim: () => void }> = ({ prep, onChanged, onAim }) => {
  const navigate = useNavigate();
  const { message } = App.useApp();
  const act = useMutation(({ work }: { id: string; work: () => Promise<unknown> }) => work(), {
    onSuccess: onChanged, onError: (e) => void message.error(friendly(e)),
  });
  const [swapping, setSwapping] = useState<{ task: PrepTask; options: PrepTask[] }>();
  const askSwap = async (task: PrepTask) => {
    const found = await prepApi.swap(task.id);
    if (found?.options?.length) setSwapping({ task, options: found.options });
    else void message.info(found?.message || 'Nothing else fits here. You can skip this task.');
  };
  const { today } = prep;
  const tasks = today?.tasks ?? [];
  const next = tasks.find((t) => t.status === 'open');
  const left = tasks.filter((t) => t.status === 'open').reduce((n, t) => n + t.minutes, 0);

  const start = (task: PrepTask) => {
    if (task.start?.setup) openStart(navigate, { ...task.start.setup, prepTask: task.start.setup.prepTask ?? task.id });
    else if (task.start?.path) navigate(task.start.path);
    else void message.info('Do this one in your own time, then mark it as done.');
  };

  // After three missed days, or when the plan doesn't fit the time. "How did it go?" is asked by the page itself.
  const { question, choices } = prep.plan;
  const running = (today?.daysLeft ?? 1) > 0;
  const asked = !running || question?.id === 'asked' ? null : question ?? (choices?.length ? { text: 'What fits you better?', choices } : null);
  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      {asked && (
        <Card size="small">
          <p style={{ marginTop: 0 }}>{asked.text}</p>
          <Space wrap>
            {asked.choices.map((c) => (
              <Button key={c.key} loading={act.isLoading && act.variables?.id === c.key}
                onClick={() => act.mutate({ id: c.key, work: () => prepApi.answer(c.key) })}>
                {c.label}
              </Button>
            ))}
            <Button type="link" onClick={onAim}>Change the plan myself</Button>
          </Space>
        </Card>
      )}
      <Card title={today?.theme || 'Today'} extra={tasks.length > 0 && <Text type="secondary">{left ? `${left} min left` : 'All done'}</Text>}>
        {today?.change && <p style={{ marginTop: 0 }}>{today.change}</p>}
        {!tasks.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={today?.message || 'Nothing planned for today.'} />}
        {tasks.map((t) => (
          <div key={t.id} className={`co-task${t.status === 'open' ? '' : ' co-task-closed'}`}>
            <div>
              <div className="co-row">
                {t.status === 'done' && <CheckCircleFilled style={{ color: '#2b8a3e' }} aria-label="Done" />}
                <b>{t.title}</b>
                {t.kind !== 'gaps' && t.family && familyLabel(t.family) && <Tag bordered={false}>{familyLabel(t.family)}</Tag>}
                <Text type="secondary">{t.minutes} min</Text>
                {t.status !== 'open' && t.status !== 'done' && <Tag bordered={false}>{t.skipped ? 'Skipped' : t.status === 'moved' ? 'Moved' : 'Missed'}</Tag>}
              </div>
              {t.reason && <Text type="secondary" style={{ fontSize: 13 }}>{t.reason}</Text>}
              {t.note && t.status === 'open' && <div><Text type="secondary" style={{ fontSize: 13 }}>{t.note}</Text></div>}
            </div>
            {t.status === 'open' && (
              <Space>
                {t.id === next?.id && <Button type="primary" onClick={() => start(t)}>Start</Button>}
                <Dropdown trigger={['click']} menu={{
                  items: [
                    ...(t.id === next?.id ? [] : [{ key: 'start', label: 'Start this one', onClick: () => start(t) }]),
                    { key: 'done', label: 'Mark as done', onClick: () => act.mutate({ id: t.id, work: () => prepApi.done(t.id) }) },
                    { key: 'swap', label: 'Swap for another task', onClick: () => act.mutate({ id: t.id, work: () => askSwap(t) }) },
                    { key: 'skip', label: 'Skip', onClick: () => act.mutate({ id: t.id, work: () => prepApi.skip(t.id) }) },
                  ],
                }}>
                  <Button icon={<EllipsisOutlined />} aria-label={`More for ${t.title}`} loading={act.isLoading && act.variables?.id === t.id} />
                </Dropdown>
              </Space>
            )}
          </div>
        ))}
        {tasks.length > 0 && !next && today?.message && <p style={{ marginBottom: 0 }}>{today.message}</p>}
      </Card>
      <Modal open={Boolean(swapping)} title="What would you like instead?" footer={null} onCancel={() => setSwapping(undefined)}>
        {swapping?.options.map((o) => (
          <div key={o.id} className="co-item">
            <div>
              <div>{o.title} <Text type="secondary">{o.minutes} min</Text></div>
              {o.reason && <Text type="secondary" style={{ fontSize: 13 }}>{o.reason}</Text>}
            </div>
            <Button size="small" onClick={() => {
              setSwapping(undefined);
              act.mutate({ id: swapping.task.id, work: () => prepApi.swap(swapping.task.id, o.id) });
            }}>Take this</Button>
          </div>
        ))}
      </Modal>
      {act.isError && <Alert type="warning" showIcon message={friendly(act.error)} />}
      {next && (
        <div className="co-between">
          <Text type="secondary">Only 10 minutes today?</Text>
          <Button loading={act.isLoading && act.variables?.id === 'quick'} onClick={() => act.mutate({ id: 'quick', work: prepApi.quick })}>
            Quick review
          </Button>
        </div>
      )}
    </Space>
  );
};
