import { useRef, useState } from 'react';
import { Alert, Button, Card, Checkbox, Col, Collapse, Form, Input, List, Radio, Row, Select, Space, Tag, Typography, Upload } from 'antd';
import { FileTextOutlined, UploadOutlined } from '@ant-design/icons';
import { useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { errorMessage } from '@/api/client';
import { blueprintApi, type Level } from '@/api/blueprint';
import { roomsApi, type ProjectFact, type ProjectFound, type TextFile } from '@/api/rooms';
import { LEVELS, rememberSession } from '@/pages/blueprint/setup';
import { ensureCandidate } from '@/pages/local/practiceCandidate';
import { Launch } from './Launch';

const { Title, Text, Paragraph } = Typography;
const MAX_FILES = 20;
const MAX_BYTES = 200 * 1024;

const GROUPS: { kind: ProjectFact['kind']; label: string }[] = [
  { kind: 'decision', label: 'Decisions' }, { kind: 'problem', label: 'Problems' }, { kind: 'number', label: 'Numbers' },
  { kind: 'detail', label: 'How it works' },
];

/** Facts Buddy may ask about, with a tick for each, and the names it found. */
function Facts({ found, off, onToggle }: { found: ProjectFound; off: Set<string>; onToggle: (text: string) => void }) {
  const names = found.facts.filter((f) => f.kind === 'tool' || f.kind === 'name');
  const groups = GROUPS.map((g) => ({ ...g, facts: found.facts.filter((f) => f.kind === g.kind && f.asked) })).filter((g) => g.facts.length);
  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Text type="secondary">Buddy asks only about these sentences. Remove the tick from anything you don&apos;t want to talk about.</Text>
      <Collapse defaultActiveKey={groups.map((g) => g.kind)} items={groups.map((g) => ({
        key: g.kind,
        label: `${g.label} (${g.facts.length})`,
        children: (
          <List size="small" dataSource={g.facts} rowKey={(f) => `${f.file}:${f.line}:${f.text}`} renderItem={(f) => (
            <List.Item>
              <Checkbox checked={!off.has(f.text)} onChange={() => onToggle(f.text)}>
                {f.text} <Text type="secondary">({f.file}, line {f.line})</Text>
              </Checkbox>
            </List.Item>
          )} />
        ),
      }))} />
      {names.length > 0 && (
        <div>
          <Text type="secondary">Tools and names: </Text>
          {[...new Set(names.map((f) => f.text))].slice(0, 40).map((name) => <Tag key={name}>{name}</Tag>)}
        </div>
      )}
    </Space>
  );
}

/** An interview about one project of your own, from its README, notes and files. */
export default function ProjectPage() {
  const navigate = useNavigate();
  const options = useQuery(['blueprint-options'], blueprintApi.options, { staleTime: 5 * 60_000 });
  const [name, setName] = useState('');
  const [notes, setNotes] = useState('');
  const [files, setFiles] = useState<TextFile[]>([]);
  const [left, setLeft] = useState<string[]>([]);
  const [found, setFound] = useState<ProjectFound>();
  const [off, setOff] = useState<Set<string>>(new Set());
  const [reading, setReading] = useState(false);
  const [error, setError] = useState<string>();
  const [role, setRole] = useState('software_developer');
  const [level, setLevel] = useState<Level>('mid');
  const [minutes, setMinutes] = useState(45);
  const [mode, setMode] = useState<'coach' | 'real'>('coach');
  const launch = useRef<{ key: string; id: string }>();

  // What was read belongs to the old text as soon as something changes.
  const changed = () => { setFound(undefined); setOff(new Set()); setError(undefined); };

  const add = async (file: File) => {
    changed();
    if (file.size > MAX_BYTES) {
      setLeft((old) => [...old, `${file.name} is larger than 200 KB.`]);
      return;
    }
    const text = await file.text();
    setFiles((old) => {
      const others = old.filter((f) => f.name !== file.name);
      return others.length < MAX_FILES ? [...others, { name: file.name, text }] : others;
    });
  };

  const read = async () => {
    setReading(true);
    setError(undefined);
    try {
      setFound(await roomsApi.readProject({ files, notes, name }));
      setOff(new Set());
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setReading(false);
    }
  };

  const toggle = (text: string) => setOff((old) => {
    const next = new Set(old);
    if (!next.delete(text)) next.add(text);
    return next;
  });

  const start = async (startAt: string | null) => {
    const candidate = await ensureCandidate();
    const body = { files, notes, name, leaveOut: [...off], role, level, minutes, mode, startAt };
    // The same request sent twice must not create two interviews.
    const key = JSON.stringify([candidate.userId, body]);
    if (launch.current?.key !== key) launch.current = { key, id: crypto.randomUUID() };
    const { sessionId, warning } = await roomsApi.startProject({ ...body, launchId: launch.current.id, consentSigned: true });
    rememberSession(candidate.userId, sessionId);
    navigate(`/interview/mock/${sessionId}`, { state: { warning } });
  };

  const kept = found ? found.facts.filter((f) => f.asked && !off.has(f.text)).length : 0;
  const hint = !found ? 'Let Buddy read your project first.' : !found.ready ? found.problem : kept < 2 ? 'Keep at least two sentences.' : undefined;
  return (
    <div style={{ padding: 24, maxWidth: 1200, margin: '0 auto' }}>
      <Title level={3} style={{ marginTop: 0 }}>Project deep dive</Title>
      <Paragraph type="secondary">
        Talk about one project of yours: how it works, why you built it that way, what broke, and which part was yours.
      </Paragraph>
      <Row gutter={[16, 16]}>
        <Col xs={24} lg={15}>
          <Space direction="vertical" size={16} style={{ width: '100%' }}>
            <Card title="Your project">
              <Form layout="vertical" disabled={reading}>
                <Form.Item label="Name (optional)">
                  <Input value={name} maxLength={80} placeholder="Parcel Tracker" onChange={(e) => { setName(e.target.value); changed(); }} />
                </Form.Item>
                <Form.Item label="README or notes">
                  <Input.TextArea aria-label="README or notes" rows={8} value={notes}
                    placeholder="What did you build? What did you choose, and why? What went wrong? What got better, and how did you measure it?"
                    onChange={(e) => { setNotes(e.target.value); changed(); }} />
                </Form.Item>
                <Form.Item label="Files (optional)" extra="Text files only, up to 20 files of 200 KB each. Files and lines with keys or passwords are left out.">
                  <Upload multiple showUploadList={false} beforeUpload={(file) => { void add(file); return false; }}>
                    <Button icon={<UploadOutlined />} disabled={files.length >= MAX_FILES}>Add files</Button>
                  </Upload>
                  <div style={{ marginTop: 8 }}>
                    {files.map((f) => (
                      <Tag key={f.name} icon={<FileTextOutlined />} closable style={{ marginBottom: 4 }}
                        onClose={() => { setFiles((old) => old.filter((x) => x.name !== f.name)); changed(); }}>
                        {f.name}
                      </Tag>
                    ))}
                  </div>
                  {files.length >= MAX_FILES && <Text type="secondary">That is the most Buddy can read.</Text>}
                  {left.length > 0 && <Alert type="warning" showIcon closable onClose={() => setLeft([])} message={left.join(' ')} />}
                </Form.Item>
                <Button type={found ? 'default' : 'primary'} loading={reading} disabled={!notes.trim() && !files.length} onClick={() => void read()}>
                  Read my project
                </Button>
              </Form>
              {error && <Alert style={{ marginTop: 16 }} type="error" showIcon message={error} />}
            </Card>
            {found && (
              <Card title={`What Buddy found in ${found.name}`}>
                <Space direction="vertical" size={12} style={{ width: '100%' }}>
                  {!found.ready && <Alert type="warning" showIcon message={found.problem} />}
                  {found.skipped.length > 0 && (
                    <Alert type="info" showIcon message="Files that were left out"
                      description={found.skipped.map((s) => <div key={s.file}>{s.file}: {s.reason}</div>)} />
                  )}
                  {found.hidden.length > 0 && (
                    <Alert type="info" showIcon message="Lines that were left out"
                      description={found.hidden.map((h) => <div key={`${h.file}:${h.line}`}>{h.file}, line {h.line}: {h.reason}</div>)} />
                  )}
                  {found.facts.some((f) => f.asked) && <Facts found={found} off={off} onToggle={toggle} />}
                </Space>
              </Card>
            )}
          </Space>
        </Col>
        <Col xs={24} lg={9}>
          <Card title="The interview">
            <Form layout="vertical">
              <Form.Item label="Job">
                <Select value={role} loading={options.isLoading} onChange={setRole}
                  options={(options.data?.roles ?? []).map((r) => ({ value: r.key, label: r.label }))} />
              </Form.Item>
              <Form.Item label="Level">
                <Radio.Group value={level} onChange={(e) => setLevel(e.target.value)} options={LEVELS} optionType="button" />
              </Form.Item>
              <Form.Item label="Length">
                <Radio.Group value={minutes} onChange={(e) => setMinutes(e.target.value)} optionType="button"
                  options={[30, 45, 60].map((m) => ({ value: m, label: `${m} min` }))} />
              </Form.Item>
              <Form.Item label="Help" extra={mode === 'coach' ? 'Buddy gives hints when you ask.' : 'Like a real interview: no hints.'}>
                <Radio.Group value={mode} onChange={(e) => setMode(e.target.value)} optionType="button"
                  options={[{ value: 'coach', label: 'Coach' }, { value: 'real', label: 'Real' }]} />
              </Form.Item>
            </Form>
            <Launch disabled={Boolean(hint)} hint={hint} onStart={start} />
          </Card>
        </Col>
      </Row>
    </div>
  );
}
