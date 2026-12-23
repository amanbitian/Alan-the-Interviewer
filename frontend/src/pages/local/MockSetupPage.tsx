import { useRef, useState } from 'react';
import { Alert, Button, Card, Checkbox, Form, Input, Select, Space, Typography } from 'antd';
import { AudioOutlined } from '@ant-design/icons';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { api, ApiError, errorMessage, getAuth, loginAs, request, setAuth } from '@/api/client';
import type { LocalLoginResponse, MockSetup } from '@/api/types';

const EMPTY_SETUP: MockSetup = { topic: '', focus: '', difficulty: 'intermediate', durationMinutes: 10 };

function recentSession() {
  try {
    const candidate = getAuth('candidate');
    return candidate ? localStorage.getItem(`alan.mock.last.${candidate.userId}`) : null;
  } catch {
    return null;
  }
}

async function ensureCandidate() {
  const current = getAuth('candidate');
  if (current) return current;
  const admin = getAuth('admin');
  if (!admin) return loginAs({ email: 'practice@alan.local', admin: false }, 'candidate');

  const identity = await request<LocalLoginResponse>('POST', '/api/local/login', {
    body: { userId: admin.userId, admin: false },
    role: 'admin',
  });
  const candidate = { ...identity, email: admin.email, name: admin.name };
  setAuth(candidate, 'candidate');
  return candidate;
}

export default function MockSetupPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const [recent] = useState(recentSession);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const submitting = useRef(false);
  const launch = useRef<{ key: string; id: string }>();
  const initialSetup: MockSetup = location.state?.setup ?? EMPTY_SETUP;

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
      try {
        localStorage.setItem(`alan.mock.last.${candidate.userId}`, sessionId);
      } catch {
        // The session link is usable even when the browser cannot remember it.
      }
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
    <Space direction="vertical" size="large" style={{ width: '100%', maxWidth: 680 }}>
      <div>
        <Typography.Title level={3} style={{ margin: '0 0 8px' }}>Mock Interview</Typography.Title>
        <Typography.Text type="secondary">
          Choose a topic, practice out loud with Buddy, and get feedback on your answers.
        </Typography.Text>
      </div>
      {recent && !location.state?.setup && <Link to={`/interview/mock/${recent}`}>Open last practice session</Link>}
      <Card>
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
    </Space>
  );
}
