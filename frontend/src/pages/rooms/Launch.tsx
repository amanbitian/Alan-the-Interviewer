import { useState } from 'react';
import { Alert, Button, Checkbox, Radio, Space, Typography } from 'antd';
import { AudioOutlined, CalendarOutlined } from '@ant-design/icons';
import { errorMessage } from '@/api/client';
import { TimeInput } from '@/pages/blueprint/Upcoming';
import { TIME_ZONE, timeProblem, toIso } from '@/pages/blueprint/setup';

const { Text } = Typography;

/** Now or later, the consent, and the button: the last step before any interview that starts on these pages. */
export function Launch({ disabled, hint, onStart }: {
  disabled?: boolean;
  /** Why the button is off. */
  hint?: string;
  /** `startAt` is null for "now". */
  onStart: (startAt: string | null) => Promise<void>;
}) {
  const [later, setLater] = useState(false);
  const [time, setTime] = useState('');
  const [consent, setConsent] = useState(false);
  const [askConsent, setAskConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const problem = later ? timeProblem(time) : undefined;

  const start = async () => {
    if (!consent) {
      setAskConsent(true);
      return;
    }
    setBusy(true);
    setError(undefined);
    try {
      await onStart(later ? toIso(time) : null);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Radio.Group value={later} disabled={busy} onChange={(e) => setLater(e.target.value)}>
        <Radio value={false}>Start now</Radio>
        <Radio value>Pick a time</Radio>
      </Radio.Group>
      {later && (
        <>
          <TimeInput value={time} onChange={setTime} />
          <Text type={time && problem ? 'danger' : 'secondary'}>{time && problem ? problem : `Your time zone: ${TIME_ZONE}`}</Text>
        </>
      )}
      <Checkbox checked={consent} disabled={busy} onChange={(e) => { setConsent(e.target.checked); setAskConsent(false); }}>
        I agree to an AI practice interview and to having my voice recorded and transcribed for feedback.
      </Checkbox>
      {askConsent && <Text type="danger">Confirm to continue.</Text>}
      {error && <Alert type="error" showIcon message={error} />}
      <Button type="primary" block icon={later ? <CalendarOutlined /> : <AudioOutlined />} loading={busy}
        disabled={disabled || Boolean(problem)} onClick={() => void start()}>
        {later ? 'Schedule interview' : 'Prepare interview'}
      </Button>
      {disabled && hint && <Text type="secondary">{hint}</Text>}
    </Space>
  );
}
