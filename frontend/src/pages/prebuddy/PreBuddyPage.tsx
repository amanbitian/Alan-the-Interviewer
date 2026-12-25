/** Pre Buddy: a plan for every day until the interview. Without a plan this is the setup, else Today, Plan and Progress. */
import React, { useState } from 'react';
import { Alert, App, Button, Card, Dropdown, Empty, Skeleton, Space, Tabs, Typography } from 'antd';
import { SettingOutlined } from '@ant-design/icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import dayjs from 'dayjs';
import { useSearchParams } from 'react-router-dom';
import { friendly, prepApi, type Prep, type PrepAim, type SavedAim } from '@/api/coach';
import { useFeature } from '@/lib/features';
import { showDay, Trouble, whenDue } from '@/pages/coach/parts';
import { useCandidateId } from '@/pages/local/practiceCandidate';
import { AskedModal } from './AskedModal';
import { PlanView } from './PlanView';
import { ProgressView } from './ProgressView';
import { SetupView } from './SetupView';
import { TodayView } from './TodayView';

const { Title, Text } = Typography;
const TABS = ['today', 'plan', 'progress'];
const CHANGES_SHOWN = 5;

const Changes: React.FC<{ changes: Prep['plan']['changes'] }> = ({ changes }) => {
  const [all, setAll] = useState(false);
  if (!changes?.length) return null;
  const newest = [...changes].sort((a, b) => b.at.localeCompare(a.at));
  return (
    <Card size="small" title="What changed and why">
      {(all ? newest : newest.slice(0, CHANGES_SHOWN)).map((c, i) => (
        <div key={i} className="co-item"><div>{c.why}</div><Text type="secondary" style={{ whiteSpace: 'nowrap' }}>{showDay(c.at)}</Text></div>
      ))}
      {!all && newest.length > CHANGES_SHOWN && <Button type="link" onClick={() => setAll(true)}>Show all</Button>}
    </Card>
  );
};

export const PreBuddyPage: React.FC = () => {
  const { message, modal } = App.useApp();
  const qc = useQueryClient();
  const me = useCandidateId();
  const on = useFeature('pre_buddy');
  const [search, setSearch] = useSearchParams();
  const [changing, setChanging] = useState(false);
  const [asking, setAsking] = useState(false);
  /** The start of the next plan, after an interview. */
  const [suggestion, setSuggestion] = useState<SavedAim>();
  const { data: prep, error, isLoading, refetch } = useQuery(['coach', me, 'prep'], prepApi.get, { enabled: on !== false });
  // The Today card and the readiness are made from the same plan.
  const refresh = () => qc.invalidateQueries(['coach']);

  if (on === false) return <Empty description="Pre Buddy is switched off in Feature switches." />;

  const save = async (aim: Partial<PrepAim>) => {
    if (changing) await prepApi.changeAim(aim);
    else await prepApi.create(aim);
    await refresh();
    setSuggestion(undefined);
    setChanging(false);
    setSearch({}, { replace: true });
  };

  const stop = () => modal.confirm({
    title: 'Stop this plan?',
    content: 'The plan goes away. Everything you have shown stays on your skill map.',
    okText: 'Stop the plan',
    okButtonProps: { danger: true },
    cancelText: 'Keep it',
    onOk: async () => {
      try {
        await prepApi.remove();
        await refresh();
      } catch (e) {
        void message.error(friendly(e));
      }
    },
  });

  const plan = prep?.plan;
  const aim = plan?.aim;
  const date = aim?.interviewOn;
  const over = Boolean(date && dayjs(date).isBefore(dayjs(), 'day'));
  const tab = TABS.includes(search.get('tab') ?? '') ? search.get('tab') : 'today';

  return (
    <div className="co-page" style={{ maxWidth: 1200 }}>
      <div className="co-head">
        <div>
          <Title level={3}>Pre Buddy</Title>
          <Text type="secondary">
            {plan && !changing
              ? date ? over ? `Your interview was on ${showDay(date)}.` : `Your interview is ${whenDue(date)}, on ${showDay(date)}.` : 'No date yet. The plan always covers the next two weeks.'
              : 'Tell Buddy where you want to go. You get a plan for every day until then.'}
          </Text>
        </div>
        {plan && !changing && (
          <Space wrap>
            <Button onClick={() => setAsking(true)}>What did they ask?</Button>
            <Dropdown trigger={['click']} menu={{ items: [
              { key: 'change', label: 'Change the date, time or aim', onClick: () => setChanging(true) },
              { key: 'stop', danger: true, label: 'Stop this plan', onClick: () => { stop(); } },
            ] }}>
              <Button icon={<SettingOutlined />} aria-label="Change the plan" />
            </Dropdown>
          </Space>
        )}
      </div>

      {error ? <Trouble error={error} onRetry={() => void refetch()} /> : null}
      {(isLoading || on === undefined) && !error && <Skeleton active paragraph={{ rows: 8 }} />}

      {!isLoading && !error && (!plan || changing) && (
        <SetupView key={changing ? 'change' : suggestion ? 'next' : 'new'} saved={changing ? aim : suggestion} changing={changing} onSave={save} onCancel={changing ? () => setChanging(false) : undefined} />
      )}

      {plan && !changing && (
        <>
          {over && (
            <Alert type="info" showIcon message="How did it go?" description="Write down what they asked, then close the plan or set a new date."
              action={<Space direction="vertical"><Button size="small" type="primary" onClick={() => setAsking(true)}>What did they ask?</Button>
                <Button size="small" onClick={() => setChanging(true)}>New date</Button></Space>} />
          )}
          {(plan.messages ?? []).map((m) => <Alert key={m} type="info" showIcon message={m} />)}
          <Tabs activeKey={tab} onChange={(key) => setSearch(key === 'today' ? {} : { tab: key }, { replace: true })} items={[
            { key: 'today', label: 'Today', children: <TodayView prep={prep} onChanged={refresh} onAim={() => setChanging(true)} /> },
            { key: 'plan', label: 'Plan', children: (
              <Space direction="vertical" size="large" style={{ width: '100%' }}>
                <PlanView plan={plan} />
                <Changes changes={plan.changes} />
              </Space>
            ) },
            { key: 'progress', label: 'Progress', children: <ProgressView prep={prep} /> },
          ]} />
        </>
      )}
      <AskedModal open={asking} onClose={() => setAsking(false)} onSaved={(answer) => {
        setAsking(false);
        setSuggestion(answer?.suggestion ?? undefined);
        void refresh();
        if (answer?.closed) modal.info({ title: 'This plan is closed', content: answer.message });
        else void message.success(answer?.message || 'Saved.');
      }} />
    </div>
  );
};

export default PreBuddyPage;
