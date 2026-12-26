import { useState, type ReactNode } from 'react';
import { Alert, Button, Card, Space, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { useLocation } from 'react-router-dom';
import { errorMessage } from '@/api/client';
import { blueprintApi } from '@/api/blueprint';
import { AddToCalendar } from '@/components/AddToCalendar';
import type { MockInterviewStatus } from '@/api/types';
import { RescheduleModal } from './Upcoming';
import { showTime, TIME_ZONE, useNow } from './setup';

const { Text } = Typography;

/** The server closes a scheduled interview this long after its start time. */
const MISSED_AFTER_MS = 15 * 60_000;
/** Questions still not ready this long after the start time: offer another time. */
const LATE_AFTER_MS = 10 * 60_000;

/** Problems on Buddy's side (a model or voice that is not running), before the person joins. */
function PreflightNotice() {
  const { data, error, isFetching, refetch } = useQuery(['blueprint-preflight'], blueprintApi.preflight,
    { staleTime: 0, cacheTime: 0 });
  const again = <Button size="small" loading={isFetching} onClick={() => void refetch()}>Check again</Button>;
  if (error) {
    return <Alert type="warning" showIcon action={again} message={`Buddy could not check if everything is ready: ${errorMessage(error)}`} />;
  }
  const problems = data?.checks.filter((c) => !c.ok) ?? [];
  if (!data || (data.ready && problems.length === 0)) return null;
  return (
    <Alert type="warning" showIcon action={again} style={{ marginBottom: 16 }}
      message={data.ready ? 'You can start, but not everything is running' : 'Buddy is not ready yet'}
      description={problems.length > 0 && (
        <ul style={{ margin: 0, paddingInlineStart: 20 }}>
          {problems.map((c) => <li key={c.name}><b>{c.name}:</b> {c.message || 'It did not answer.'}</li>)}
        </ul>
      )} />
  );
}

/** Before a blueprint interview starts: what to know, when it opens, and whether Buddy is ready. */
export function Lobby({ view, onChanged, children }: {
  view: MockInterviewStatus;
  onChanged: () => void;
  /** The start button, shown once the interview is open and prepared. */
  children: ReactNode;
}) {
  const now = useNow();
  // Said once by the server when the interview was made, such as another one booked at the same time.
  const warning = useLocation().state?.warning;
  const [moving, setMoving] = useState(false);
  const startAt = view.startAt ? new Date(view.startAt).getTime() : undefined;
  const openAt = view.openAt ? new Date(view.openAt).getTime() : startAt;
  const early = openAt !== undefined && now < openAt;
  const missed = startAt !== undefined && now > startAt + MISSED_AFTER_MS;
  const late = !view.planReady && startAt !== undefined && now > startAt + LATE_AFTER_MS;
  const newTime = <Button size="small" onClick={() => setMoving(true)}>Pick a new time</Button>;

  return (
    <>
      {warning && <Alert type="warning" showIcon message={warning} />}
      {early && (
        <Card size="small" title="Scheduled" extra={newTime}>
          <Text strong>Starts {showTime(view.startAt ?? view.openAt)}</Text>
          <div><Text type="secondary">This page opens at {showTime(view.openAt ?? view.startAt)} ({TIME_ZONE}).</Text></div>
          {view.startAt && (
            <div style={{ marginTop: 12 }}>
              <AddToCalendar size="middle" type="primary" title={view.setup.topic} startAt={view.startAt}
                minutes={view.setup.durationMinutes} sessionId={view.sessionId} />
            </div>
          )}
        </Card>
      )}
      {missed && (
        <Alert type="warning" showIcon action={newTime} message="You missed this interview"
          description={`It was planned for ${showTime(view.startAt)}.`} />
      )}
      {!missed && late && (
        <Alert type="warning" showIcon action={newTime} message="Your questions are taking longer than expected"
          description="Keep waiting, or pick a new time." />
      )}
      {view.notes?.length > 0 && (
        <Card size="small" title="Good to know">
          <Space direction="vertical" size="small">
            {view.notes.map((note) => <Text key={note}>{note}</Text>)}
          </Space>
        </Card>
      )}
      {!early && !missed && (
        <>
          <PreflightNotice />
          {children}
        </>
      )}
      <RescheduleModal sessionId={view.sessionId} open={moving} onClose={() => setMoving(false)}
        onDone={() => { setMoving(false); onChanged(); }} />
    </>
  );
}
