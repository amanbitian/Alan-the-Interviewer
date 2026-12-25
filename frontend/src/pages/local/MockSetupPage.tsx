import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Card, Checkbox, Form, Input, Segmented, Select, Space, Typography } from 'antd';
import { AudioOutlined } from '@ant-design/icons';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { blueprintApi, type BlueprintSetup, type Difficulty, type Level } from '@/api/blueprint';
import { ApiError, errorMessage, getAuth, setAuth } from '@/api/client';
import type { MockSetup } from '@/api/types';
import { DEFAULT_SETUP, DIFFICULTIES, isFullSetup, rememberSession } from '@/pages/blueprint/setup';
import { StartForm } from '@/pages/blueprint/StartForm';
import { Upcoming } from '@/pages/blueprint/Upcoming';
import { TodayCard } from '@/pages/coach/TodayCard';
import { ensureCandidate } from './practiceCandidate';

/** The fields of the quick practice. */
interface Quick {
  topic: string;
  focus?: string;
  difficulty: Difficulty;
  durationMinutes: 15 | 30;
}

// Topic and focus are sent as one text of at most 200 characters.
const MAX_TOPIC = 200;
const MAX_PART = 99;
/** "Practice again" after an older quick practice still brings the old words. */
const OLD_DIFFICULTY: Record<string, Difficulty> = { beginner: 'easy', intermediate: 'medium', advanced: 'hard' };
const LEVEL_OF: Record<Difficulty, Level> = { easy: 'junior', medium: 'mid', hard: 'senior' };

const startValues = (old?: Partial<MockSetup>): Quick => ({
  topic: old?.topic ?? '',
  focus: old?.focus ?? '',
  difficulty: OLD_DIFFICULTY[old?.difficulty ?? ''] ?? DIFFICULTIES.find((d) => d.value === old?.difficulty as string)?.value ?? 'medium',
  durationMinutes: (old?.durationMinutes ?? 0) >= 20 ? 30 : 15,
});

/** A full interview with one section about one topic. */
export const quickSetup = ({ topic, focus, difficulty, durationMinutes }: Quick): BlueprintSetup => ({
  ...DEFAULT_SETUP,
  mode: 'practice', inputCase: 'role', role: 'other', interviewMode: 'coach', difficulty, level: LEVEL_OF[difficulty], durationMinutes,
  // Each line of the focus is a topic of its own.
  topic: [topic, ...(focus ?? '').split('\n')].map((part) => part.trim()).filter(Boolean).join(', ').slice(0, MAX_TOPIC),
  sections: [{ section: 'skills', difficulty, choice: null }],
});

function recentSession() {
  try {
    const candidate = getAuth('candidate');
    return candidate ? localStorage.getItem(`alan.mock.last.${candidate.userId}`) : null;
  } catch {
    return null;
  }
}

/**
 * The start screen. `location.state.setup` or `blueprintSetup` (the report's "next interview")
 * fills in the full interview: the skill map, the Today card and Pre Buddy open it with some fields only.
 */
export default function MockSetupPage() {
  const { key, state } = useLocation();
  const [recent] = useState(recentSession);
  // "Practice again" after a quick practice brings its setup along too.
  const quick = Boolean(state?.setup) && !isFullSetup(state.setup);
  const [view, setView] = useState<'full' | 'quick'>(quick ? 'quick' : 'full');
  // The Today card opens this page from itself, so the page stays mounted.
  useEffect(() => { if (state?.setup && !quick) setView('full'); }, [key, state, quick]);
  const linked = Boolean(state?.setup || state?.blueprintSetup);

  return (
    <Space direction="vertical" size="large" style={{ width: '100%', maxWidth: 1200 }}>
      <div>
        <Typography.Title level={3} style={{ margin: '0 0 8px' }}>Mock Interview</Typography.Title>
        <Typography.Text type="secondary">
          Practice out loud with Buddy, and get feedback on your answers.
        </Typography.Text>
      </div>
      {!linked && <TodayCard />}
      <Upcoming />
      {recent && !linked && <Link to={`/interview/mock/${recent}`}>Open last practice session</Link>}
      <Segmented value={view} onChange={(value) => setView(value as 'full' | 'quick')} options={[
        { label: 'Full interview', value: 'full' },
        { label: 'Quick practice on one topic', value: 'quick' },
      ]} />
      {view === 'full' ? <StartForm key={key} suggested={state?.blueprintSetup ?? (quick ? undefined : state?.setup)} />
        : <QuickPractice key={key} initialSetup={startValues(quick ? state.setup : undefined)} />}
    </Space>
  );
}

function QuickPractice({ initialSetup }: { initialSetup: Quick }) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const submitting = useRef(false);
  const launch = useRef<{ key: string; id: string }>();

  const submit = async ({ consentSigned, ...fields }: Quick & { consentSigned: boolean }) => {
    if (submitting.current) return;
    submitting.current = true;
    setBusy(true);
    setError(undefined);
    try {
      const candidate = await ensureCandidate();
      const setup = quickSetup(fields);
      const key = JSON.stringify([candidate.userId, setup]);
      if (launch.current?.key !== key) launch.current = { key, id: crypto.randomUUID() };
      const { sessionId, warning } = await blueprintApi.create({ launchId: launch.current.id, consentSigned, setup, startAt: null });
      rememberSession(candidate.userId, sessionId);
      navigate(`/interview/mock/${sessionId}`, { state: { warning } });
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
          <Input autoFocus maxLength={MAX_PART} placeholder="e.g. PostgreSQL indexing or product strategy" />
        </Form.Item>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 16 }}>
          <Form.Item name="difficulty" label="Difficulty">
            <Select options={DIFFICULTIES} />
          </Form.Item>
          <Form.Item name="durationMinutes" label="Duration">
            <Select options={[15, 30].map((value) => ({ label: `${value} minutes`, value }))} />
          </Form.Item>
        </div>
        <Form.Item name="focus" label="Areas to focus on (optional)">
          <Input.TextArea rows={3} maxLength={MAX_PART} placeholder="e.g. Composite indexes and reading query plans" />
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
