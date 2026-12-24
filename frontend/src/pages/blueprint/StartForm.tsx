import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Alert, Button, Card, Checkbox, Col, Collapse, ConfigProvider, Form, Input, Radio, Row, Segmented, Select, Space, Spin, Tag, Typography } from 'antd';
import { AudioOutlined, CalendarOutlined } from '@ant-design/icons';
import { useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { errorMessage } from '@/api/client';
import {
  blueprintApi, type BlueprintPreview, type BlueprintSetup, type InputCase, type SectionChoice,
} from '@/api/blueprint';
import { ensureCandidate } from '@/pages/local/practiceCandidate';
import { DocumentInput } from './DocumentInput';
import { PreviewCard } from './PreviewCard';
import { SectionsEditor } from './SectionsEditor';
import { TimeInput } from './Upcoming';
import {
  DIFFICULTIES, hasJd, hasResume, lastSetup, LEVELS, prefill, rememberSession, rememberSetup, sectionChoice,
  TIME_ZONE, timeProblem, toIso,
} from './setup';

const { Text } = Typography;

const PREVIEW_DELAY_MS = 500;
/** The server refuses longer texts, and reads only the first part of a very long one anyway. */
const MAX_TEXT = 60_000;
const INPUT_CASES: { value: InputCase; label: string }[] = [
  { value: 'role', label: 'Only a role or topic' },
  { value: 'resume', label: 'My resume' },
  { value: 'resume_jd', label: 'My resume and a job description' },
  { value: 'jd', label: 'A job description' },
];
const OTHER = 'other';

/** The server's view of the setup, asked again shortly after each change. */
function usePreview(setup: BlueprintSetup, skip: boolean) {
  const key = JSON.stringify(setup);
  const [answer, setAnswer] = useState<{ key: string; preview?: BlueprintPreview; failed?: string }>();
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => {
    setAnswer(undefined);
    setAttempt((n) => n + 1);
  }, []);
  useEffect(() => {
    if (skip) return undefined;
    const abort = new AbortController();
    const timer = window.setTimeout(() => {
      blueprintApi.preview(JSON.parse(key), abort.signal).then(
        (preview) => { if (!abort.signal.aborted) setAnswer({ key, preview }); },
        (e) => { if (!abort.signal.aborted) setAnswer((old) => ({ key, preview: old?.preview, failed: errorMessage(e) })); },
      );
    }, PREVIEW_DELAY_MS);
    return () => { window.clearTimeout(timer); abort.abort(); };
  }, [key, skip, attempt]);
  // While the next answer is on its way the last one stays on screen.
  return { preview: answer?.preview, failed: answer?.failed, current: answer?.key === key && !answer.failed, retry,
    loading: !skip && answer?.key !== key };
}

const webLinks = (sources: string[] = []) => sources.filter((s) => /^https?:\/\//i.test(s));
const siteName = (url: string) => {
  try {
    return new URL(url).hostname.replace(/^www\./, '');
  } catch {
    return url;
  }
};

export function StartForm({ suggested }: { suggested?: Partial<BlueprintSetup> }) {
  const navigate = useNavigate();
  const options = useQuery(['blueprint-options'], blueprintApi.options, { staleTime: 5 * 60_000 });
  const [setup, setSetup] = useState<BlueprintSetup>(() => (suggested ? prefill(suggested) : lastSetup()));
  const [custom, setCustom] = useState(setup.sections.length > 0);
  const [later, setLater] = useState(false);
  const [time, setTime] = useState('');
  const [otherCompany, setOtherCompany] = useState(!setup.company && Boolean(setup.companyName));
  const [roleTouched, setRoleTouched] = useState(false);
  const [consent, setConsent] = useState(false);
  const [askConsent, setAskConsent] = useState(false);
  const [reading, setReading] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const submitting = useRef(false);
  const launch = useRef<{ key: string; id: string }>();

  const change = useCallback((part: Partial<BlueprintSetup>) => setSetup((old) => ({ ...old, ...part })), []);
  const onBusy = useCallback((on: boolean) => setReading((n) => n + (on ? 1 : -1)), []);

  // Text that belongs to another choice stays in its box but is not sent.
  const sent = useMemo<BlueprintSetup>(() => ({
    ...setup,
    resumeText: hasResume(setup) ? setup.resumeText.slice(0, MAX_TEXT) : '',
    jdText: hasJd(setup) ? setup.jdText.slice(0, MAX_TEXT) : '',
    topic: setup.inputCase === 'role' ? setup.topic.trim() : '',
    roleTitle: setup.role === OTHER ? setup.roleTitle.trim() : '',
    companyName: setup.companyName.trim(),
  }), [setup]);
  const allOff = custom && setup.sections.length === 0;
  const { preview, failed, current, loading, retry } = usePreview(sent, allOff || reading > 0);

  const counts = useQuery(['blueprint-counts', setup.company], () => blueprintApi.counts(setup.company),
    { enabled: setup.questionSource === 'company' && Boolean(setup.company), staleTime: 5 * 60_000 });

  // The role read from the resume or job description fills the box until the person picks one.
  const guess = hasResume(sent) || hasJd(sent) ? preview?.roleGuess : null;
  useEffect(() => {
    if (guess?.role && current && !roleTouched) change({ role: guess.role });
  }, [change, current, guess?.role, roleTouched]);

  if (options.isLoading) return <Spin />;
  if (!options.data) {
    return <Alert type="error" showIcon message={`The interview options could not be loaded: ${errorMessage(options.error)}`}
      action={<Button size="small" onClick={() => void options.refetch()}>Try again</Button>} />;
  }
  const opts = options.data;
  const company = opts.companies.find((c) => c.key === setup.company);
  const sections: SectionChoice[] = custom ? setup.sections : (preview?.suggested ?? []).map(sectionChoice);
  const topicCounts = setup.questionSource === 'company' ? counts.data
    : opts.counts[setup.questionSource === 'topics' ? 'random' : setup.questionSource];

  const setSections = (next: SectionChoice[]) => { setCustom(true); change({ sections: next }); };
  const pickCompany = (value: string) => {
    const [kind, key] = value.split(':');
    const picked = kind === 'c' ? opts.companies.find((c) => c.key === key) : undefined;
    setOtherCompany(kind === OTHER);
    change({
      company: picked?.key ?? null,
      companyName: '',
      companyGroup: picked?.group ?? (kind === 'g' ? key : setup.companyGroup),
      // A company brings its own recent questions; without one there are none to use.
      questionSource: picked ? (setup.codingTopics.length ? setup.questionSource : 'company')
        : setup.questionSource === 'company' ? (setup.codingTopics.length ? 'topics' : 'random') : setup.questionSource,
    });
  };

  // ── problems, each beside its field ───────────────────────────────────────
  const errors = allOff || !preview ? [] : preview.errors;
  const fields: Record<string, string[]> = {
    ...(hasResume(setup) ? { resume: ['resumeText', 'resume'] } : {}),
    ...(hasJd(setup) ? { jd: ['jdText', 'jd'] } : {}),
    role: setup.role === OTHER ? ['role'] : ['role', 'roleTitle'],
    ...(setup.role === OTHER ? { roleTitle: ['roleTitle'] } : {}),
    ...(setup.inputCase === 'role' ? { topic: ['topic'] } : {}),
    level: ['level'],
    company: ['company', 'companyName', 'companyGroup'],
    duration: ['durationMinutes'],
    difficulty: ['difficulty'],
    sections: ['sections', 'questionSource', 'codingTopics'],
  };
  const problemAt = (field: string) =>
    errors.filter((e) => fields[field]?.includes(e.field)).map((e) => e.message).join(' ') || undefined;
  const beside = (field: string) => ({
    validateStatus: problemAt(field) ? 'error' as const : undefined, help: problemAt(field),
  });
  const placed = Object.values(fields).flat();
  const elsewhere = errors.filter((e) => !placed.includes(e.field)).map((e) => e.message);
  const sectionProblem = allOff ? 'Switch on at least one section.' : problemAt('sections');
  const whenProblem = later ? timeProblem(time) : undefined;
  const blocked = allOff || !current || errors.length > 0 || Boolean(whenProblem) || reading > 0;

  const submit = async () => {
    if (submitting.current || blocked) return;
    if (!consent) {
      setAskConsent(true);
      return;
    }
    submitting.current = true;
    setBusy(true);
    setError(undefined);
    try {
      const candidate = await ensureCandidate();
      const startAt = later ? toIso(time) : null;
      // The same request sent twice must not create two interviews.
      const key = JSON.stringify([candidate.userId, sent, startAt]);
      if (launch.current?.key !== key) launch.current = { key, id: crypto.randomUUID() };
      const { sessionId, warning } = await blueprintApi.create({ launchId: launch.current.id, consentSigned: true, setup: sent, startAt });
      rememberSetup(sent);
      rememberSession(candidate.userId, sessionId);
      navigate(`/interview/mock/${sessionId}`, { state: { warning } });
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  };

  const half = (children: ReactNode) => <Col xs={24} sm={12}>{children}</Col>;
  const links = webLinks(preview?.basis?.sources);
  return (
    <Row gutter={[16, 16]}>
      <Col xs={24} lg={15}>
        <Card>
          <Form layout="vertical" disabled={busy}>
            {suggested && (hasResume(setup) || hasJd(setup)) && !setup.resumeText && !setup.jdText && (
              <Alert type="info" showIcon style={{ marginBottom: 16 }}
                message="Your choices are filled in. Add your resume or job description again, because this browser does not keep them." />
            )}
            <Form.Item label="What do you have?">
              <Radio.Group value={setup.inputCase} onChange={(e) => change({ inputCase: e.target.value })}>
                <Space wrap size={[16, 4]}>
                  {INPUT_CASES.map((c) => <Radio key={c.value} value={c.value}>{c.label}</Radio>)}
                </Space>
              </Radio.Group>
            </Form.Item>
            {hasResume(setup) && (
              <DocumentInput label="Resume" value={setup.resumeText} problem={problemAt('resume')} onBusy={onBusy}
                placeholder="Paste your resume here" onChange={(resumeText) => change({ resumeText })} />
            )}
            {hasJd(setup) && (
              <DocumentInput label="Job description" value={setup.jdText} problem={problemAt('jd')} onBusy={onBusy}
                placeholder="Paste the job description here" onChange={(jdText) => change({ jdText })} />
            )}
            <Row gutter={16}>
              {half(
                <Form.Item label="Role" {...beside('role')}
                  extra={guess && (guess.role === setup.role
                    ? !roleTouched && (guess.role === OTHER ? 'Buddy did not find this job in the list. Pick one, or type the job title.'
                      : `Buddy read this as ${guess.label}. Change it if that is wrong.`)
                    : (
                      <>
                        This looks like {guess.label}.{' '}
                        <Button type="link" size="small" style={{ padding: 0 }}
                          onClick={() => { setRoleTouched(true); change({ role: guess.role }); }}>
                          Use it
                        </Button>
                      </>
                    ))}>
                  <Select value={setup.role} showSearch optionFilterProp="label" aria-label="Role"
                    options={opts.roles.map((r) => ({ value: r.key, label: r.label }))}
                    onChange={(role) => { setRoleTouched(true); change({ role }); }} />
                </Form.Item>
              )}
              {half(
                <Form.Item label="Level" {...beside('level')}>
                  <Segmented block value={setup.level} options={LEVELS} disabled={busy}
                    onChange={(level) => change({ level: level as BlueprintSetup['level'] })} />
                </Form.Item>
              )}
              {setup.role === OTHER && half(
                <Form.Item label="Job title" {...beside('roleTitle')}>
                  <Input value={setup.roleTitle} maxLength={120} placeholder="e.g. Site reliability engineer"
                    onChange={(e) => change({ roleTitle: e.target.value })} />
                </Form.Item>
              )}
              {setup.inputCase === 'role' && (
                <Col span={24}>
                  <Form.Item label="Topic (optional)" {...beside('topic')}>
                    <Input value={setup.topic} maxLength={200} placeholder="e.g. PostgreSQL indexing"
                      onChange={(e) => change({ topic: e.target.value })} />
                  </Form.Item>
                </Col>
              )}
              <Col span={24}>
                <Form.Item label="Company" {...beside('company')}
                  extra={preview?.basis && (
                    <Space wrap size={[8, 4]} style={{ marginTop: 4 }}>
                      <Tag>{preview.basis.label}</Tag>
                      {links.map((url) => (
                        <a key={url} href={url} target="_blank" rel="noopener noreferrer">{siteName(url)}</a>
                      ))}
                      {preview.style && <span>{preview.style}</span>}
                    </Space>
                  )}>
                  <Select showSearch optionFilterProp="label" aria-label="Company"
                    value={otherCompany ? OTHER : setup.company ? `c:${setup.company}` : `g:${setup.companyGroup}`}
                    onChange={pickCompany}
                    options={[
                      { value: 'g:', label: 'No special company, the usual rounds for this job' },
                      { label: 'Kind of company', options: opts.groups.map((g) => ({ value: `g:${g.key}`, label: g.label })) },
                      { label: 'Companies', options: opts.companies.map((c) => ({ value: `c:${c.key}`, label: c.label })) },
                      { value: OTHER, label: 'Another company' },
                    ]} />
                </Form.Item>
              </Col>
              {otherCompany && half(
                <Form.Item label="Company name">
                  <Input value={setup.companyName} maxLength={80} onChange={(e) => change({ companyName: e.target.value })} />
                </Form.Item>
              )}
              {otherCompany && half(
                <Form.Item label="Kind of company">
                  <Select value={setup.companyGroup || undefined} placeholder="Not sure" allowClear
                    options={opts.groups.map((g) => ({ value: g.key, label: g.label }))}
                    onChange={(companyGroup) => change({ companyGroup: companyGroup ?? '' })} />
                </Form.Item>
              )}
              {half(
                <Form.Item label="Length in minutes" {...beside('duration')}>
                  <Segmented block value={setup.durationMinutes} options={opts.durations} disabled={busy}
                    onChange={(value) => change({ durationMinutes: Number(value) })} />
                </Form.Item>
              )}
              {half(
                <Form.Item label="Difficulty" {...beside('difficulty')}>
                  <ConfigProvider theme={{ components: { Segmented: { controlPaddingHorizontal: 6 } } }}>
                    <Segmented block style={{ fontSize: 13 }} value={setup.difficulty} options={DIFFICULTIES} disabled={busy}
                      onChange={(value) => {
                        const difficulty = value as BlueprintSetup['difficulty'];
                        change({ difficulty, sections: setup.sections.map((s) => ({ ...s, difficulty })) });
                      }} />
                  </ConfigProvider>
                </Form.Item>
              )}
              {half(
                <Form.Item label="When" validateStatus={time && whenProblem ? 'error' : undefined}
                  help={later ? (time && whenProblem) || `Your time zone: ${TIME_ZONE}` : undefined}>
                  <Space direction="vertical">
                    <Radio.Group value={later} onChange={(e) => setLater(e.target.value)}
                      options={[{ label: 'Now', value: false }, { label: 'Later', value: true }]} />
                    {later && <TimeInput value={time} onChange={setTime} />}
                  </Space>
                </Form.Item>
              )}
              {half(
                <Form.Item label="Mode" extra={!opts.hiring && 'Hiring comes later. Its scores must be checked with more people first.'}>
                  <Radio.Group value={setup.mode} onChange={(e) => change({ mode: e.target.value })} options={[
                    { label: 'Practice', value: 'practice' },
                    { label: 'Hiring', value: 'hiring', disabled: !opts.hiring },
                  ]} />
                </Form.Item>
              )}
            </Row>
            <Collapse size="small" items={[{
              key: 'sections',
              label: 'Change sections',
              // Without Buddy's suggestion the switches would all look off.
              children: !custom && !preview ? <Spin size="small" /> : (
                <SectionsEditor options={opts} setup={setup} sections={sections} custom={custom} counts={topicCounts}
                  onSections={setSections} onReset={() => { setCustom(false); change({ sections: [] }); }} onChange={change} />
              ),
            }]} />
            {sectionProblem && <Text type="danger" style={{ display: 'block', marginTop: 4 }}>{sectionProblem}</Text>}
          </Form>
        </Card>
      </Col>
      <Col xs={24} lg={9}>
        <PreviewCard preview={allOff ? undefined : preview} loading={loading} failed={failed} onRetry={retry}
          problems={elsewhere} aiRule={company?.aiRule}>
          <div>
            <Checkbox checked={consent} disabled={busy} onChange={(e) => { setConsent(e.target.checked); setAskConsent(false); }}>
              I agree to an AI practice interview and to having my voice recorded and transcribed for feedback.
            </Checkbox>
            {askConsent && <div><Text type="danger">Confirm to continue.</Text></div>}
          </div>
          {error && <Alert type="error" showIcon message={error} />}
          <Button type="primary" block icon={later ? <CalendarOutlined /> : <AudioOutlined />} loading={busy}
            disabled={blocked} onClick={() => void submit()}>
            {later ? 'Schedule interview' : 'Prepare interview'}
          </Button>
          {blocked && !loading && !failed && (
            <Text type="secondary">
              {later && !time ? 'Pick a date and time first.' : 'Fix the points marked in red to continue.'}
            </Text>
          )}
        </PreviewCard>
      </Col>
    </Row>
  );
}
