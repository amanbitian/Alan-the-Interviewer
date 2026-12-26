import { useState } from 'react';
import { Alert, Button, Card, Empty, Input, Modal, Popconfirm, Space, Tag, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import dayjs from 'dayjs';
import { useNavigate } from 'react-router-dom';
import { errorMessage } from '@/api/client';
import { blueprintApi, type UpcomingInterview } from '@/api/blueprint';
import { AddToCalendar } from '@/components/AddToCalendar';
import { useThemeMode } from '@/theme';
import { showTime, TIME_ZONE, timeProblem, toIso } from './setup';

const { Text } = Typography;

/** A date and time in the person's own time zone (the browser's picker also works well on a phone). */
export function TimeInput({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const { mode } = useThemeMode();
  return (
    <Input type="datetime-local" aria-label="Date and time" value={value} min={dayjs().format('YYYY-MM-DDTHH:mm')}
      onChange={(e) => onChange(e.target.value)} style={{ maxWidth: 260, colorScheme: mode }} />
  );
}

export function RescheduleModal({ sessionId, open, onClose, onDone }: {
  sessionId: string;
  open: boolean;
  onClose: () => void;
  /** `startAt` is null when the person chose to start now. */
  onDone: (startAt: string | null) => void;
}) {
  const [time, setTime] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const problem = time ? timeProblem(time) : undefined;

  const save = async (startAt: string | null) => {
    setBusy(true);
    setError(undefined);
    try {
      await blueprintApi.reschedule(sessionId, startAt);
      onDone(startAt);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={open} title="Pick a new time" onCancel={onClose} destroyOnClose
      footer={(
        <Space wrap>
          <Button disabled={busy} onClick={() => void save(null)}>Start now</Button>
          <Button type="primary" loading={busy} disabled={!time || Boolean(problem)}
            onClick={() => void save(toIso(time))}>
            Save new time
          </Button>
        </Space>
      )}>
      <Space direction="vertical">
        <TimeInput value={time} onChange={setTime} />
        <Text type={problem ? 'danger' : 'secondary'}>{problem ?? `Your time zone: ${TIME_ZONE}`}</Text>
        <Text type="secondary">An event in Google Calendar does not move with it. Add the new time there and delete the old event.</Text>
        {error && <Alert type="error" showIcon message={error} />}
      </Space>
    </Modal>
  );
}

const STATE_TAG: Record<UpcomingInterview['state'], { color?: string; label: string }> = {
  scheduled: { label: 'Scheduled' },
  open: { color: 'green', label: 'Open now' },
  missed: { color: 'orange', label: 'Missed' },
};

/** Scheduled interviews, also at the top of the start screen. Shows nothing when there are none, unless `showEmpty`. */
export function Upcoming({ showEmpty = false }: { showEmpty?: boolean }) {
  const navigate = useNavigate();
  const { data, error, refetch } = useQuery(['blueprint-upcoming'], blueprintApi.upcoming, { refetchInterval: 30_000 });
  const [moving, setMoving] = useState<string>();
  const [cancelling, setCancelling] = useState<string>();
  const [cancelError, setCancelError] = useState<string>();

  const cancel = async (sessionId: string) => {
    setCancelling(sessionId);
    setCancelError(undefined);
    try {
      await blueprintApi.cancel(sessionId);
      await refetch();
    } catch (e) {
      setCancelError(errorMessage(e));
    } finally {
      setCancelling(undefined);
    }
  };

  if (!data?.length) {
    return error
      ? <Alert type="warning" showIcon message={`Your scheduled interviews could not be loaded: ${errorMessage(error)}`} />
      : showEmpty && data ? <Card><Empty description="No interviews planned" /></Card> : null;
  }
  return (
    <Card size="small" title="Your scheduled interviews">
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        {data.map((item) => (
          <div key={item.sessionId}
            style={{ display: 'flex', flexWrap: 'wrap', gap: 8, justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <Space wrap size={8}>
                <Text strong>{item.title}</Text>
                <Tag color={STATE_TAG[item.state]?.color}>{STATE_TAG[item.state]?.label ?? item.state}</Tag>
              </Space>
              <div><Text type="secondary">{showTime(item.startAt)} · {item.durationMinutes} min</Text></div>
            </div>
            <Space wrap>
              {item.state !== 'missed' && (
                <Button size="small" type={item.state === 'open' ? 'primary' : 'default'}
                  onClick={() => navigate(`/interview/mock/${item.sessionId}`)}>
                  Open
                </Button>
              )}
              {item.state !== 'missed' && (
                <AddToCalendar title={item.title} startAt={item.startAt} minutes={item.durationMinutes} sessionId={item.sessionId} />
              )}
              <Button size="small" type={item.state === 'missed' ? 'primary' : 'default'}
                onClick={() => setMoving(item.sessionId)}>
                Reschedule
              </Button>
              <Popconfirm title="Cancel this interview?" okText="Cancel interview" cancelText="Keep it"
                onConfirm={() => cancel(item.sessionId)}>
                <Button size="small" loading={cancelling === item.sessionId}>Cancel</Button>
              </Popconfirm>
            </Space>
          </div>
        ))}
        {cancelError && <Alert type="error" showIcon message={cancelError} />}
      </Space>
      <RescheduleModal key={moving ?? 'none'} sessionId={moving ?? ''} open={Boolean(moving)}
        onClose={() => setMoving(undefined)}
        onDone={(startAt) => {
          const sessionId = moving;
          setMoving(undefined);
          if (startAt) void refetch();
          else navigate(`/interview/mock/${sessionId}`);
        }} />
    </Card>
  );
}
