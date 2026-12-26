import { useEffect, useState } from 'react';
import { Alert, AutoComplete, Button, Card, Col, Empty, Form, Input, List, Modal, Popconfirm, Radio, Row, Select, Space, Spin, Tag, Tooltip, Typography } from 'antd';
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { errorMessage } from '@/api/client';
import { blueprintApi, type Level, type SectionKey } from '@/api/blueprint';
import { roomsApi, type Basis, type OpenRound, type OpenRounds, type RoundChoice, type RoundState } from '@/api/rooms';
import { DocumentInput } from '@/pages/blueprint/DocumentInput';
import { LEVELS, rememberSession, showTime } from '@/pages/blueprint/setup';
import { ensureCandidate } from '@/pages/local/practiceCandidate';
import { Launch } from './Launch';
import { AddToCalendar } from '@/components/AddToCalendar';
import { PageHeader } from '@/components/PageHeader';

const { Text, Paragraph, Link } = Typography;
const LEAST = 2;
const MOST = 6;
const MINUTES = [30, 45, 60, 90].map((m) => ({ value: m, label: `${m} min` }));

const BASIS: Record<Basis['key'], { color?: string; label: string; help: string }> = {
  official: { color: 'green', label: 'Official', help: 'The company describes its interviews like this.' },
  reports: { color: 'blue', label: 'Reports', help: 'Candidates and interview guides describe it like this.' },
  estimate: { color: 'orange', label: 'Estimate', help: 'The company does not publish its rounds. These are the usual ones for this job.' },
  own: { label: 'Your choice', help: 'You added or changed this round.' },
};

function BasisTag({ basis }: { basis: Basis }) {
  const { color, label, help } = BASIS[basis.key];
  const sources = basis.sources.filter((s) => s.startsWith('https://'));
  return (
    <Tooltip title={(
      <>
        {help}
        {sources.map((s) => <div key={s}><a href={s} target="_blank" rel="noreferrer">{new URL(s).hostname.replace(/^www\./, '')}</a></div>)}
      </>
    )}>
      <Tag color={color} tabIndex={0}>{label}</Tag>
    </Tooltip>
  );
}

type Draft = RoundChoice & { basis: Basis; id: string };
const OWN: Basis = { key: 'own', label: 'Your own choice', sources: [] };

/** Choose company, job and level, look at the rounds, change them, and open the set. */
function NewRounds({ onOpen }: { onOpen: (rounds: OpenRounds) => void }) {
  const options = useQuery(['blueprint-options'], blueprintApi.options, { staleTime: 5 * 60_000 });
  const [typed, setTyped] = useState('');
  const [company, setCompany] = useState('');
  const [role, setRole] = useState('software_developer');
  const [roleTitle, setRoleTitle] = useState('');
  const [level, setLevel] = useState<Level>('mid');
  const [resumeText, setResumeText] = useState('');
  const [jdText, setJdText] = useState('');
  const [reading, setReading] = useState(0);
  const [rounds, setRounds] = useState<Draft[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const offer = useQuery(['company-rounds-offer', company, role], () => roomsApi.offer(company, role), { enabled: Boolean(company), staleTime: 5 * 60_000 });

  // Another company or job brings its own list.
  useEffect(() => {
    if (offer.data) setRounds(offer.data.rounds.map((r) => ({ ...r, id: crypto.randomUUID() })));
  }, [offer.data]);

  if (options.isLoading) return <Spin />;
  if (!options.data) {
    return <Alert type="error" showIcon message={`The choices could not be loaded: ${errorMessage(options.error)}`}
      action={<Button size="small" onClick={() => void options.refetch()}>Try again</Button>} />;
  }
  const { companies, roles, sections } = options.data;
  const change = (id: string, part: Partial<Draft>) => setRounds((old) => old.map((r) => (r.id === id ? { ...r, ...part } : r)));
  const onBusy = (on: boolean) => setReading((n) => n + (on ? 1 : -1));
  const needsResume = rounds.some((r) => r.section === 'projects') && !resumeText.trim();
  const problem = !company ? 'Choose a company, or type its name.'
    : role === 'other' && !roleTitle.trim() ? 'Type the job title.'
      : rounds.length < LEAST || rounds.length > MOST ? `Choose ${LEAST} to ${MOST} rounds.`
        : needsResume ? 'One round is about your own work. Add your resume, or take that round out.' : undefined;

  const open = async () => {
    setBusy(true);
    setError(undefined);
    try {
      onOpen(await roomsApi.createRounds({
        company, role, roleTitle, level, resumeText, jdText,
        rounds: rounds.map(({ name, section, kind, minutes }) => ({ name, section, kind, minutes })),
      }));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Row gutter={[16, 16]}>
      <Col xs={24} lg={10}>
        <Card title="The job">
          <Form layout="vertical" disabled={busy}>
            <Form.Item label="Company">
              <AutoComplete value={typed} placeholder="Google, or any other company" options={companies.map((c) => ({ value: c.label }))}
                filterOption={(text, option) => String(option?.value).toLowerCase().includes(text.toLowerCase())}
                onChange={(value) => setTyped(value ?? '')} onSelect={(value) => setCompany(value)} onBlur={() => setCompany(typed.trim())} />
            </Form.Item>
            <Form.Item label="Job">
              <Select value={role} onChange={setRole} options={roles.map((r) => ({ value: r.key, label: r.label }))} />
            </Form.Item>
            {role === 'other' && (
              <Form.Item label="Job title">
                <Input value={roleTitle} maxLength={120} onChange={(e) => setRoleTitle(e.target.value)} />
              </Form.Item>
            )}
            <Form.Item label="Level">
              <Radio.Group value={level} onChange={(e) => setLevel(e.target.value)} options={LEVELS} optionType="button" />
            </Form.Item>
            <DocumentInput label="Resume (optional)" value={resumeText} placeholder="Paste your resume. Rounds about your own work need it."
              onChange={setResumeText} onBusy={onBusy} />
            <DocumentInput label="Job description (optional)" value={jdText} placeholder="Paste the job description." onChange={setJdText} onBusy={onBusy} />
          </Form>
        </Card>
      </Col>
      <Col xs={24} lg={14}>
        <Card title="The rounds">
          {!company ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Choose a company to see its rounds." />
            : offer.isLoading ? <Spin />
              : offer.error ? <Alert type="error" showIcon message={errorMessage(offer.error)} action={<Button size="small" onClick={() => void offer.refetch()}>Try again</Button>} />
                : (
                  <Space direction="vertical" size={12} style={{ width: '100%' }}>
                    {offer.data?.note && <Text type="secondary">{offer.data.note}</Text>}
                    <List dataSource={rounds} rowKey={(r) => r.id} renderItem={(r, i) => (
                      <List.Item actions={[
                        <Button key="out" type="text" icon={<DeleteOutlined />} aria-label={`Take out ${r.name}`} disabled={busy}
                          onClick={() => setRounds((old) => old.filter((x) => x.id !== r.id))} />,
                      ]}>
                        <Space wrap>
                          <Text strong>{i + 1}.</Text>
                          {r.basis.key === 'own' ? (
                            <Select<SectionKey> aria-label="Kind of round" value={r.section} style={{ width: 170 }} disabled={busy}
                              options={sections.map((s) => ({ value: s.key, label: s.label }))}
                              onChange={(section) => change(r.id, { section, name: sections.find((s) => s.key === section)?.label ?? '' })} />
                          ) : <Text>{r.name}</Text>}
                          <Select aria-label={`Length of ${r.name}`} value={r.minutes} options={MINUTES} disabled={busy} style={{ width: 100 }}
                            onChange={(minutes) => change(r.id, { minutes })} />
                          <BasisTag basis={r.basis} />
                        </Space>
                      </List.Item>
                    )} />
                    <Button icon={<PlusOutlined />} disabled={busy || rounds.length >= MOST}
                      onClick={() => setRounds((old) => [...old, {
                        id: crypto.randomUUID(), name: sections.find((s) => s.key === 'behaviour')?.label ?? 'Behaviour', section: 'behaviour', kind: '', minutes: 45, basis: OWN,
                      }])}>
                      Add a round
                    </Button>
                    {error && <Alert type="error" showIcon message={error} />}
                    <Button type="primary" loading={busy} disabled={Boolean(problem) || reading > 0} onClick={() => void open()}>Open these rounds</Button>
                    <Text type="secondary">{problem ?? 'You start each round yourself, on one day or on different days.'}</Text>
                  </Space>
                )}
        </Card>
      </Col>
    </Row>
  );
}

const STATE: Record<RoundState, { color?: string; label: string }> = {
  open: { label: 'Not started' },
  scheduled: { color: 'blue', label: 'Scheduled' },
  ready: { color: 'blue', label: 'Ready' },
  missed: { color: 'orange', label: 'Missed' },
  running: { color: 'gold', label: 'Running' },
  scoring: { color: 'gold', label: 'Being scored' },
  failed: { color: 'red', label: 'Scoring failed' },
  done: { color: 'green', label: 'Done' },
  unclear: { color: 'orange', label: 'Too few answers' },
};
const ACTION: Partial<Record<RoundState, string>> = {
  scheduled: 'Open', ready: 'Open', running: 'Go on', scoring: 'Open', failed: 'Try scoring again', done: 'Report', unclear: 'Report',
};
const VERDICT = { pass: 'success', borderline: 'warning', not_yet: 'error', not_enough_evidence: 'info' } as const;

/** The open set: the state of each round, and the total once all of them have ended. */
function Progress({ data, onChanged }: { data: OpenRounds; onChanged: () => void }) {
  const navigate = useNavigate();
  const [starting, setStarting] = useState<OpenRound>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const { total } = data;

  const stop = async () => {
    setBusy(true);
    setError(undefined);
    try {
      await roomsApi.stopRounds();
      onChanged();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const start = async (startAt: string | null) => {
    if (!starting) return;
    const candidate = await ensureCandidate();
    const { sessionId, warning } = await roomsApi.startRound(starting.number, startAt);
    rememberSession(candidate.userId, sessionId);
    onChanged();
    if (startAt) {
      setStarting(undefined);
      if (warning) setError(warning);
    } else {
      navigate(`/interview/mock/${sessionId}`, { state: { warning } });
    }
  };

  const actions = (r: OpenRound) => [
    ...(r.sessionId && r.startAt && r.state === 'scheduled'
      ? [<AddToCalendar key="calendar" title={`${data.company}, ${r.name}`} startAt={r.startAt} minutes={r.minutes} sessionId={r.sessionId} />] : []),
    ...(r.sessionId && ACTION[r.state] ? [<Link key="open" onClick={() => navigate(`/interview/mock/${r.sessionId}`)}>{ACTION[r.state]}</Link>] : []),
    ...(['open', 'missed', 'unclear'].includes(r.state)
      ? [<Button key="start" size="small" type="primary" onClick={() => setStarting(r)}>{r.state === 'open' ? 'Start' : 'Take it again'}</Button>] : []),
  ];

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      {total && (
        <Alert type={VERDICT[total.verdict]} showIcon message={`${total.label}${total.average != null ? `, ${total.average} of 5 on average` : ''}`}
          description={(
            <>
              <div>{total.text}</div>
              {total.weakest && <div>Weakest round: {total.weakest.name}, {total.weakest.performance} of 5. The mark is {total.weakest.mark}.</div>}
            </>
          )} />
      )}
      <Card title={`${data.company}: ${data.roleLabel}, ${data.levelLabel}`}
        extra={(
          <Popconfirm title={total ? 'Close these rounds?' : 'Stop these rounds?'} okText={total ? 'Close' : 'Stop'} cancelText="Keep them" onConfirm={() => void stop()}
            description={total ? 'Your reports stay.' : 'Finished rounds keep their reports. Rounds that have not started are cancelled.'}>
            <Button loading={busy}>{total ? 'Close and choose new rounds' : 'Stop'}</Button>
          </Popconfirm>
        )}>
        <Paragraph type="secondary">
          {total ? 'All rounds are over.' : `${data.done} of ${data.count} rounds are over. The total comes after the last one. Each round is scored alone and has to reach its own mark.`}
        </Paragraph>
        {error && <Alert type="warning" showIcon closable onClose={() => setError(undefined)} message={error} style={{ marginBottom: 12 }} />}
        <List dataSource={data.rounds} rowKey={(r) => r.number} renderItem={(r) => (
          <List.Item actions={actions(r)}>
            <List.Item.Meta title={<Space wrap>{`${r.number}. ${r.name}`}<Tag color={STATE[r.state].color}>{STATE[r.state].label}</Tag><BasisTag basis={r.basis} /></Space>}
              description={[
                r.sectionLabel, `${r.minutes} min`, r.startAt ? showTime(r.startAt) : '',
                r.result?.performance != null ? `${r.result.performance} of 5, mark ${r.mark}: ${r.result.label}` : '',
              ].filter(Boolean).join(' · ')} />
          </List.Item>
        )} />
      </Card>
      <Modal open={Boolean(starting)} title={starting ? `Round ${starting.number}: ${starting.name}` : ''} footer={null} destroyOnClose onCancel={() => setStarting(undefined)}>
        <Paragraph type="secondary">Like a real interview: no hints, and the interviewer knows nothing about your other rounds.</Paragraph>
        <Launch onStart={start} />
      </Modal>
    </Space>
  );
}

/** Two to six interviews for one company, each scored alone. */
export default function RoundsPage() {
  const cache = useQueryClient();
  const { data, error, isLoading, refetch } = useQuery(['company-rounds'], roomsApi.rounds, { refetchInterval: 20_000 });
  return (
    <div className="buddy-page">
      <PageHeader title="Company rounds" description="Practise all the interviews of one company, one after another or on different days." />
      {isLoading ? <Spin /> : data ? <Progress data={data} onChanged={() => void refetch()} />
        : error ? <Alert type="error" showIcon message={errorMessage(error)} action={<Button size="small" onClick={() => void refetch()}>Try again</Button>} />
          : <NewRounds onOpen={(rounds) => cache.setQueryData(['company-rounds'], rounds)} />}
    </div>
  );
}
