/** On top of the start page: today's Pre Buddy tasks, or the topics that are due. */
import React, { useState } from 'react';
import { Button, Card, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router-dom';
import { coachApi } from '@/api/coach';
import { useFeature } from '@/lib/features';
import { lastSetup } from '@/pages/blueprint/setup';
import { useCandidateId } from '@/pages/local/practiceCandidate';
import { familyLabel, openStart, whenDue } from './parts';

const { Text } = Typography;
const SHOWN = 4;

export const TodayCard: React.FC = () => {
  const navigate = useNavigate();
  const me = useCandidateId();
  const memory = useFeature('memory');
  const planned = useFeature('pre_buddy');
  const [{ role, level }] = useState(lastSetup);
  const on = memory === true || planned === true;
  const { data } = useQuery(['coach', me, 'today'], coachApi.today, { enabled: on, retry: false });
  // The start page works without this card, so a problem here stays quiet.
  if (!on || !data) return null;

  const tasks = planned ? data.prep?.tasks ?? [] : [];
  const open = tasks.filter((t) => t.status === 'open');
  const due = data.items ?? [];

  if (planned && data.prep) {
    return (
      <Card size="small" title="Today with Pre Buddy"
        extra={<Button type={open.length ? 'primary' : 'default'} size="small" onClick={() => navigate('/pre-buddy')}>{open.length ? 'Start' : 'Open plan'}</Button>}>
        {open.length ? (
          <>
            {data.prep.theme && <Text type="secondary">{data.prep.theme}</Text>}
            {open.slice(0, SHOWN).map((t) => (
              <div key={t.id} className="co-between"><span>{t.title}</span><Text type="secondary">{t.minutes} min</Text></div>
            ))}
          </>
        ) : <Text type="secondary">{data.prep.message || (tasks.length ? 'All done for today.' : 'Nothing planned for today.')}</Text>}
      </Card>
    );
  }
  if (due.length) {
    const focus = due.slice(0, SHOWN).map(({ concept, label, family, reason }) => ({ concept, label, family, reason }));
    return (
      <Card size="small" title="Good to practise today"
        extra={<Button size="small" type="primary" onClick={() => openStart(navigate, { role, level, focus, interviewMode: 'coach' })}>Practise these</Button>}>
        {due.slice(0, SHOWN).map((item) => (
          <div key={`${item.concept}-${item.family}`} className="co-between">
            <span><b>{item.label}</b> <Text type="secondary">{familyLabel(item.family)}</Text></span>
            <Text type="secondary">{item.reason || (item.due ? `Review ${whenDue(item.due)}` : '')}</Text>
          </div>
        ))}
        {memory && <Link to="/skill-map">Open your skill map</Link>}
      </Card>
    );
  }
  if (!planned) return null;
  return (
    <Card size="small">
      <div className="co-between">
        <Text>Do you have an interview coming up? Pre Buddy makes a plan for every day until then.</Text>
        <Button size="small" onClick={() => navigate('/pre-buddy')}>Make a plan</Button>
      </div>
    </Card>
  );
};
