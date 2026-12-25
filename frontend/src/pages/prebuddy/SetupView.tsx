/** Setup of Pre Buddy on one screen, with the plan it leads to. */
import React, { useEffect, useMemo, useState } from 'react';
import { Alert, Button, Card, Col, Collapse, Form, Input, Radio, Row, Segmented, Select, Skeleton, Slider, Space, Typography } from 'antd';
import { DeleteOutlined } from '@ant-design/icons';
import { useQuery } from '@tanstack/react-query';
import dayjs from 'dayjs';
import { blueprintApi, type Level } from '@/api/blueprint';
import { coachApi, friendly, prepApi, type PrepAim, type PrepPlan, type SavedAim, type Standing } from '@/api/coach';
import { DocumentInput } from '@/pages/blueprint/DocumentInput';
import { lastSetup, LEVELS } from '@/pages/blueprint/setup';
import { useThemeMode } from '@/theme';
import { AREAS } from '@/pages/coach/areas';
import { PlanView } from './PlanView';

const { Text } = Typography;
const OTHER = 'other';
const PREVIEW_DELAY_MS = 500;
const MAX_TEXT = 60_000;
const MINUTES = [15, 60, 120, 180, 240];
const DAYS_LATER = 7;
const MOST_DAYS = 180;
const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((label, value) => ({ value, label }));
const STANDING: { value: Standing; label: string }[] = [
  { value: 'new', label: 'New' }, { value: 'some', label: 'Some' }, { value: 'strong', label: 'Strong' },
];

export function startAim(saved?: SavedAim): PrepAim {
  const last = lastSetup();
  return {
    role: last.role, roleTitle: last.roleTitle, level: last.level, company: last.company, companyName: last.companyName,
    companyGroup: last.companyGroup, resumeText: '', jdText: '', interviewOn: null, minutesPerDay: 60, daysOff: [6], special: '',
    // A saved "no company" or "no date" is an answer too, so null counts here.
    ...Object.fromEntries(Object.entries(saved ?? {}).filter(([, v]) => v !== undefined)),
    rounds: saved?.rounds?.length ? saved.rounds : null, mustHaves: saved?.mustHaves?.length ? saved.mustHaves : null, size: saved?.size ?? null,
    areas: { ...Object.fromEntries(AREAS.map((a) => [a.id, 'some' as Standing])), ...saved?.areas },
  };
}

export const planOf = (answer: PrepPlan | { plan: PrepPlan } | undefined): PrepPlan | undefined =>
  (answer && 'plan' in answer ? answer.plan : answer as PrepPlan | undefined);

/** What is sent. An empty list means "Buddy's own", and an empty text box of a running plan keeps the text it has. */
function toSend(aim: PrepAim, changing: boolean): Partial<PrepAim> {
  const { resumeText, jdText, ...rest } = aim;
  return {
    ...rest, rounds: aim.rounds ?? [], mustHaves: aim.mustHaves ?? [],
    ...(resumeText.trim() || !changing ? { resumeText } : {}), ...(jdText.trim() || !changing ? { jdText } : {}),
  };
}

/** What still has to be fixed before there can be a plan. */
function problemOf(aim: PrepAim, dated: boolean, hasJd: boolean): string | undefined {
  if (dated && !aim.interviewOn) return 'Pick the date of the interview, or choose “No date yet”.';
  if (aim.interviewOn && dayjs(aim.interviewOn).isBefore(dayjs(), 'day')) return 'This date has passed. Pick a new one.';
  if (aim.interviewOn && dayjs(aim.interviewOn).diff(dayjs().startOf('day'), 'day') > MOST_DAYS) return 'Pick a date in the next six months, or choose “No date yet”.';
  if (aim.role === OTHER && !aim.roleTitle.trim() && !aim.jdText.trim() && !hasJd) return 'Type the job title, or add the job description.';
  if (aim.daysOff.length > 6) return 'Leave at least one day for practice.';
  return undefined;
}

function usePlanPreview(aim: Partial<PrepAim>, skip: boolean) {
  const key = JSON.stringify(aim);
  const [asked, setAsked] = useState(key);
  useEffect(() => {
    const timer = window.setTimeout(() => setAsked(key), PREVIEW_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [key]);
  return useQuery(['prep-preview', asked], ({ signal }) => prepApi.preview(JSON.parse(asked) as Partial<PrepAim>, signal), {
    enabled: !skip, keepPreviousData: true, retry: false,
  });
}

export const SetupView: React.FC<{
  saved?: SavedAim;
  /** A running plan is being changed. */
  changing?: boolean;
  onSave: (aim: Partial<PrepAim>) => Promise<void>;
  onCancel?: () => void;
}> = ({ saved, changing, onSave, onCancel }) => {
  const { mode } = useThemeMode();
  const [aim, setAim] = useState(() => startAim(saved));
  const [dated, setDated] = useState(!changing || Boolean(saved?.interviewOn));
  const [otherCompany, setOtherCompany] = useState(!aim.company && Boolean(aim.companyName));
  const [reading, setReading] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const options = useQuery(['blueprint-options'], blueprintApi.options, { staleTime: 5 * 60_000 });
  // A software developer is not asked about training models. A job description can need more, so then all of them show.
  const map = useQuery(['prep-areas', aim.role, aim.level], () => coachApi.skills(aim.role, aim.level), { staleTime: 5 * 60_000, retry: false, keepPreviousData: true });
  const needed = new Set(map.data?.areas.filter((a) => a.concepts.some((c) => c.must)).map((a) => a.id));
  const areas = needed.size && !aim.jdText.trim() ? AREAS.filter((a) => needed.has(a.id)) : AREAS;
  const change = (part: Partial<PrepAim>) => setAim((old) => ({ ...old, ...part }));
  const onBusy = (on: boolean) => setReading((n) => n + (on ? 1 : -1));

  const sent = useMemo<PrepAim>(() => ({
    ...aim,
    interviewOn: dated ? aim.interviewOn : null,
    roleTitle: aim.role === OTHER ? aim.roleTitle.trim() : '',
    companyName: aim.companyName.trim(), special: aim.special.trim(),
    resumeText: aim.resumeText.slice(0, MAX_TEXT), jdText: aim.jdText.slice(0, MAX_TEXT),
  }), [aim, dated]);
  const problem = problemOf(sent, dated, Boolean(changing && saved?.hasJobDescription));
  const preview = usePlanPreview(toSend(sent, Boolean(changing)), Boolean(problem) || reading > 0);
  const plan = planOf(preview.data);
  const opts = options.data;

  const save = async () => {
    setBusy(true);
    setError(undefined);
    try {
      await onSave(toSend(sent, Boolean(changing)));
    } catch (e) {
      setError(friendly(e));
    } finally {
      setBusy(false);
    }
  };

  const pickCompany = (value: string) => {
    const [kind, key] = value.split(':');
    const picked = kind === 'c' ? opts?.companies.find((c) => c.key === key) : undefined;
    setOtherCompany(kind === OTHER);
    change({ rounds: null, company: picked?.key ?? null, companyName: '', companyGroup: picked?.group ?? (kind === 'g' ? key : aim.companyGroup) });
  };

  /** The three ways out when there is too little time, tried in the preview first. */
  const choose = (key: string) => {
    if (key === 'more') change({ minutesPerDay: Math.min(240, aim.minutesPerDay + 30) });
    if (key === 'later' && aim.interviewOn) change({ interviewOn: dayjs(aim.interviewOn).add(DAYS_LATER, 'day').format('YYYY-MM-DD') });
    if (key === 'less') change({ size: Math.max(3, Math.floor(((plan?.mustHaves?.length ?? 20) - (plan?.notEnoughTimeFor?.length ?? 0)) * 0.7)) });
  };
  const rounds = aim.rounds ?? plan?.rounds?.map(({ name, section, kind }) => ({ name, section, kind })) ?? [];
  const setRound = (i: number, part: Partial<PrepAim['rounds'][number]>) => change({ rounds: rounds.map((r, n) => (n === i ? { ...r, ...part } : r)) });

  return (
    <Row gutter={[16, 16]}>
      <Col xs={24} lg={13}>
        <Card title={changing ? 'Change your plan' : 'Where do you want to go?'}>
          <Form layout="vertical" disabled={busy}>
            <Row gutter={16}>
              <Col xs={24} xxl={12}>
                <Form.Item label="Job">
                  <Select aria-label="Job" showSearch optionFilterProp="label" value={aim.role} loading={options.isLoading}
                    options={opts?.roles.map((r) => ({ value: r.key, label: r.label })) ?? [{ value: aim.role, label: aim.role.replace(/_/g, ' ') }]}
                    onChange={(role) => change({ role, rounds: null, size: null, mustHaves: null })} />
                </Form.Item>
              </Col>
              <Col xs={24} xxl={12}>
                <Form.Item label="Level">
                  <Segmented block value={aim.level} options={LEVELS} disabled={busy} onChange={(v) => change({ level: v as Level })} />
                </Form.Item>
              </Col>
              {aim.role === OTHER && (
                <Col span={24}>
                  <Form.Item label="Job title">
                    <Input value={aim.roleTitle} maxLength={120} onChange={(e) => change({ roleTitle: e.target.value })} />
                  </Form.Item>
                </Col>
              )}
              <Col xs={24} sm={otherCompany ? 12 : 24}>
                <Form.Item label="Company (optional)">
                  <Select aria-label="Company" showSearch optionFilterProp="label"
                    value={otherCompany ? OTHER : aim.company ? `c:${aim.company}` : `g:${aim.companyGroup}`} onChange={pickCompany}
                    options={[
                      { value: 'g:', label: 'No special company' },
                      { label: 'Kind of company', options: opts?.groups.map((g) => ({ value: `g:${g.key}`, label: g.label })) ?? [] },
                      { label: 'Companies', options: opts?.companies.map((c) => ({ value: `c:${c.key}`, label: c.label })) ?? [] },
                      { value: OTHER, label: 'Another company' },
                    ]} />
                </Form.Item>
              </Col>
              {otherCompany && (
                <Col xs={24} sm={12}>
                  <Form.Item label="Company name">
                    <Input value={aim.companyName} maxLength={80} onChange={(e) => change({ companyName: e.target.value })} />
                  </Form.Item>
                </Col>
              )}
              <Col xs={24} sm={12}>
                <Form.Item label="When is the interview?">
                  <Space direction="vertical">
                    <Radio.Group value={dated} onChange={(e) => setDated(e.target.value)}
                      options={[{ value: true, label: 'On this day' }, { value: false, label: 'No date yet' }]} />
                    {dated && (
                      <Input type="date" aria-label="Date of the interview" value={aim.interviewOn ?? ''} min={dayjs().format('YYYY-MM-DD')}
                        max={dayjs().add(MOST_DAYS, 'day').format('YYYY-MM-DD')}
                        style={{ maxWidth: 200, colorScheme: mode }} onChange={(e) => change({ interviewOn: e.target.value || null })} />
                    )}
                  </Space>
                </Form.Item>
              </Col>
              <Col xs={24} sm={12}>
                <Form.Item label={`Time each day: ${aim.minutesPerDay} minutes`}>
                  <Slider min={15} max={240} step={5} value={aim.minutesPerDay} disabled={busy} tooltip={{ open: false }}
                    marks={Object.fromEntries(MINUTES.map((m) => [m, String(m)]))} onChange={(minutesPerDay) => change({ minutesPerDay })} />
                </Form.Item>
              </Col>
              <Col span={24}>
                <Form.Item label="Free days">
                  <Select mode="multiple" aria-label="Free days" placeholder="None" options={DAYS} value={aim.daysOff}
                    onChange={(daysOff) => change({ daysOff: [...daysOff].sort() })} />
                </Form.Item>
              </Col>
            </Row>
            <Form.Item label="Where do you stand?" extra="A first guess is enough. Buddy checks it in the first days.">
              <div className="co-stand">
                {areas.map((area) => (
                  <div key={area.id}>
                    <span id={`stand-${area.id}`}>{area.label}</span>
                    <Segmented size="small" aria-labelledby={`stand-${area.id}`} disabled={busy} options={STANDING} value={aim.areas[area.id]}
                      onChange={(v) => change({ areas: { ...aim.areas, [area.id]: v as Standing } })} />
                  </div>
                ))}
              </div>
            </Form.Item>
            <Form.Item label="Anything special? (optional)">
              <Input value={aim.special} maxLength={300} placeholder="e.g. more coding, no SQL" onChange={(e) => change({ special: e.target.value })} />
            </Form.Item>
            <Collapse size="small" items={[{
              key: 'documents',
              label: 'Add your resume or the job description (optional)',
              children: (
                <>
                  {changing && <Text type="secondary">Leave a box empty to keep what the plan already uses.</Text>}
                  <DocumentInput label="Resume" value={aim.resumeText} placeholder="Paste your resume here" onBusy={onBusy}
                    onChange={(resumeText) => change({ resumeText })} />
                  <DocumentInput label="Job description" value={aim.jdText} placeholder="Paste the job description here" onBusy={onBusy}
                    onChange={(jdText) => change({ jdText })} />
                </>
              ),
            }, {
              key: 'rounds',
              label: 'Change the rounds of the interview (optional)',
              children: (
                <Space direction="vertical" style={{ width: '100%' }}>
                  <Text type="secondary">Did the recruiter tell you more? Then the plan follows your list.</Text>
                  {rounds.map((r, i) => (
                    <div key={i} style={{ display: 'flex', gap: 8 }}>
                      <Input aria-label={`Name of round ${i + 1}`} value={r.name} maxLength={60} onChange={(e) => setRound(i, { name: e.target.value })} />
                      <Select aria-label={`Kind of round ${i + 1}`} value={r.section} style={{ width: 190, flexShrink: 0 }}
                        options={opts?.sections.map((s) => ({ value: s.key, label: s.label })) ?? []}
                        onChange={(section) => setRound(i, { section, kind: '' })} />
                      <Button icon={<DeleteOutlined />} aria-label={`Remove round ${i + 1}`} disabled={rounds.length === 1}
                        onClick={() => change({ rounds: rounds.filter((_, n) => n !== i) })} />
                    </div>
                  ))}
                  <Space wrap>
                    <Button size="small" disabled={rounds.length > 7}
                      onClick={() => change({ rounds: [...rounds, { name: 'Another round', section: 'skills', kind: '' }] })}>Add a round</Button>
                    {aim.rounds && <Button size="small" type="link" onClick={() => change({ rounds: null })}>Use Buddy’s list again</Button>}
                  </Space>
                </Space>
              ),
            }]} />
          </Form>
        </Card>
      </Col>
      <Col xs={24} lg={11}>
        <Card title="Your plan" extra={preview.isFetching && plan ? <Text type="secondary">Updating…</Text> : null}>
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            {problem ? <Text type="secondary">{problem}</Text>
              : preview.error ? <Alert type="warning" showIcon message={friendly(preview.error)}
                action={<Button size="small" onClick={() => void preview.refetch()}>Try again</Button>} />
                : !plan ? <Skeleton active /> : null}
            {error && <Alert type="error" showIcon message={error} />}
            <Space wrap>
              <Button type="primary" loading={busy} disabled={Boolean(problem) || reading > 0} onClick={() => void save()}>
                {changing ? 'Use this plan' : 'Start with this plan'}
              </Button>
              {onCancel && <Button disabled={busy} onClick={onCancel}>Cancel</Button>}
            </Space>
            {!problem && plan && (
              <>
                {(plan.messages ?? []).map((m) => <Alert key={m} type="info" message={m} />)}
                {(plan.choices?.length ?? 0) > 0 && (
                  <Space wrap>{plan.choices.map((c) => <Button key={c.key} size="small" onClick={() => choose(c.key)}>{c.label}</Button>)}</Space>
                )}
                {changing && (saved?.hasResume || saved?.hasJobDescription) && (
                  <Text type="secondary">This preview leaves out the resume and job description you added before. The plan itself uses them.</Text>
                )}
                {aim.mustHaves && (
                  <Text type="secondary">This plan starts with what was hard last time.{' '}
                    <Button type="link" size="small" style={{ padding: 0 }} onClick={() => change({ mustHaves: null })}>Use the usual topics</Button>
                  </Text>
                )}
                {aim.size !== null && (
                  <Text type="secondary">A smaller aim: the {aim.size} most important topics.{' '}
                    <Button type="link" size="small" style={{ padding: 0 }} onClick={() => change({ size: null })}>Take all of them again</Button>
                  </Text>
                )}
                <PlanView plan={plan} />
              </>
            )}
          </Space>
        </Card>
      </Col>
    </Row>
  );
};
