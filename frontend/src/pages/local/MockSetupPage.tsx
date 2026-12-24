import { useRef, useState } from 'react';
import { Alert, Button, Card, Checkbox, Form, Input, Segmented, Select, Space, Typography } from 'antd';
import { AudioOutlined } from '@ant-design/icons';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { api, ApiError, errorMessage, getAuth, setAuth } from '@/api/client';
import type { MockSetup } from '@/api/types';
import { rememberSession } from '@/pages/blueprint/setup';
import { StartForm } from '@/pages/blueprint/StartForm';
import { Upcoming } from '@/pages/blueprint/Upcoming';
import { ensureCandidate } from './practiceCandidate';

const EMPTY_SETUP: MockSetup = { topic: '', focus: '', difficulty: 'intermediate', durationMinutes: 10 };

function recentSession() {
  try {
    const candidate = getAuth('candidate');
    return candidate ? localStorage.getItem(`alan.mock.last.${candidate.userId}`) : null;
  } catch {
    return null;
  }
}

/**
 * The start screen. `location.state.blueprintSetup` fills in the full interview
 * (the report's "next interview"); `location.state.setup` opens the quick practice.
 */
export default function MockSetupPage() {
  const { key, state } = useLocation();
  const [recent] = useState(recentSession);
  const [view, setView] = useState<'full' | 'quick'>(state?.setup ? 'quick' : 'full');
  const linked = Boolean(state?.setup || state?.blueprintSetup);

  return (
    <Space direction="vertical" size="large" style={{ width: '100%', maxWidth: 1200 }}>
      <div>
        <Typography.Title level={3} style={{ margin: '0 0 8px' }}>Mock Interview</Typography.Title>
        <Typography.Text type="secondary">
          Practice out loud with Buddy, and get feedback on your answers.
        </Typography.Text>
      </div>
      <Upcoming />
      {recent && !linked && <Link to={`/interview/mock/${recent}`}>Open last practice session</Link>}
      <Segmented value={view} onChange={(value) => setView(value as 'full' | 'quick')} options={[
        { label: 'Full interview', value: 'full' },
        { label: 'Quick practice on one topic', value: 'quick' },
      ]} />
      {view === 'full' ? <StartForm key={key} suggested={state?.blueprintSetup} />
        : <QuickPractice initialSetup={state?.setup ?? EMPTY_SETUP} />}
    </Space>
  );
}

function QuickPractice({ initialSetup }: { initialSetup: MockSetup }) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const submitting = useRef(false);
  const launch = useRef<{ key: string; id: string }>();

  const submit = async ({ consentSigned, ...setup }: MockSetup & { consentSigned: boolean }) => {
    if (submitting.current) return;
    submitting.current = true;
    setBusy(true);
    setError(undefined);
    try {
      const candidate = await ensureCandidate();
      const normalized = { ...setup, topic: setup.topic.trim(), focus: setup.focus?.trim() ?? '' };
      const key = JSON.stringify({ userId: candidate.userId, ...normalized });
      if (launch.current?.key !== key) launch.current = { key, id: crypto.randomUUID() };
      const { sessionId } = await api.createMockInterview({ ...normalized, consentSigned, launchId: launch.current.id });
      rememberSession(candidate.userId, sessionId);
      navigate(`/interview/mock/${sessionId}`);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        setAuth(null, 'candidate');
        setError('Your session has expired. Try again or sign in.');
      } else {
        setError(errorMessage(e));
      }
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  };

  return (
    <Card style={{ maxWidth: 680 }}>
      <Form layout="vertical" initialValues={initialSetup} onFinish={submit} disabled={busy}>
        <Form.Item name="topic" label="Topic"
          rules={[{ required: true, whitespace: true, message: 'Enter a topic to practice.' }]}>
          <Input autoFocus maxLength={200} placeholder="e.g. PostgreSQL indexing or product strategy" />
        </Form.Item>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 16 }}>
          <Form.Item name="difficulty" label="Difficulty">
            <Select options={[
              { label: 'Beginner', value: 'beginner' },
              { label: 'Intermediate', value: 'intermediate' },
              { label: 'Advanced', value: 'advanced' },
            ]} />
          </Form.Item>
          <Form.Item name="durationMinutes" label="Duration">
            <Select options={[5, 10, 15, 20].map((value) => ({ label: `${value} minutes`, value }))} />
          </Form.Item>
        </div>
        <Form.Item name="focus" label="Areas to focus on (optional)">
          <Input.TextArea rows={3} maxLength={600} placeholder="e.g. Composite indexes and reading query plans" />
        </Form.Item>
        <Form.Item name="consentSigned" valuePropName="checked"
          rules={[{ validator: (_, accepted) =>
            accepted ? Promise.resolve() : Promise.reject(new Error('Confirm to continue.')) }]}>
          <Checkbox>I agree to an AI practice interview and to having my voice recorded and transcribed for feedback.</Checkbox>
        </Form.Item>
        {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 16 }}
          action={<Link to="/login?next=%2Fmock-interview">Sign in</Link>} />}
        <Button type="primary" htmlType="submit" icon={<AudioOutlined />} loading={busy}>
          Prepare interview
        </Button>
      </Form>
    </Card>
  );
}
