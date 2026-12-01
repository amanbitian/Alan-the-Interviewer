import { useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Card, Checkbox, Divider, Empty, Input, InputNumber, Modal, Select, Space, Tag, Typography } from 'antd';
import type { TextAreaRef } from 'antd/es/input/TextArea';
import { useQuery } from '@tanstack/react-query';
import { downloadResume, resumeApi } from './resumeApi';
import type { Check, Report, Resume, Suggestion } from './resumeApi';

const { Text, Paragraph } = Typography;
const heading = /^(?:#{1,4}\s+|(?:experience|work experience|employment|projects|skills|technical skills|summary|education|certifications|publications|volunteering):?$)/i;

export const levelOptions = [
  { value: '', label: 'Unspecified' }, { value: 'student', label: 'Student' }, { value: 'entry', label: 'Entry' },
  { value: 'mid', label: 'Mid-level' }, { value: 'senior', label: 'Senior' }, { value: 'lead', label: 'Lead or staff' },
  { value: 'executive', label: 'Executive' },
];

export function ResumeBuilder({ onInsert, creation = false }: { onInsert: (text: string) => void; creation?: boolean }) {
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [role, setRole] = useState('');
  const [action, setAction] = useState('');
  const [method, setMethod] = useState('');
  const [outcome, setOutcome] = useState('');
  const [before, setBefore] = useState<number | null>(null);
  const [after, setAfter] = useState<number | null>(null);
  const [unit, setUnit] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [skills, setSkills] = useState('');
  const [education, setEducation] = useState('');
  const validMeasurements = before !== null && after !== null && before > 0 && after >= 0 && unit.trim() !== '';
  const pct = validMeasurements ? Math.round(1000 * (after - before) / before) / 10 : null;
  const measurement = pct !== null && before !== after ? ` (from ${before} to ${after} ${unit.trim()}, ${Math.abs(pct)}% ${pct < 0 ? 'decrease' : 'increase'})` : '';
  const bullet = [action.trim().replace(/[.;]$/, ''), method.trim() ? `using ${method.trim().replace(/[.;]$/, '')}` : '',
    outcome.trim() ? `resulting in ${outcome.trim().replace(/[.;]$/, '')}${measurement}` : ''].filter(Boolean).join(', ').replace(', using ', ' using ');
  const apply = () => {
    if (creation) {
      const body = [name.trim(), email.trim(), '', 'Summary', role.trim(), '', 'Experience', bullet ? `- ${bullet}.` : '', '',
        'Skills', skills.trim(), '', 'Education', education.trim(), '', 'Projects'].join('\n');
      onInsert(body.trim());
    } else if (bullet) {
      onInsert(`- ${bullet}.`);
    }
  };
  return <Space direction="vertical" className="resume-full" size="middle">
    {creation && <div className="resume-fields"><label>Name<Input value={name} onChange={(e) => setName(e.target.value)} /></label>
      <label>Contact email<Input value={email} onChange={(e) => setEmail(e.target.value)} /></label>
      <label>Professional headline<Input value={role} onChange={(e) => setRole(e.target.value)} /></label></div>}
    <Text strong>Build an achievement</Text>
    <label>What did you do?<Input value={action} onChange={(e) => { setAction(e.target.value); setConfirmed(false); }} placeholder="Optimized reporting queries" /></label>
    {action.trim() && <label>How did you do it?<Input value={method} onChange={(e) => { setMethod(e.target.value); setConfirmed(false); }} placeholder="PostgreSQL indexes" /></label>}
    {action.trim() && <label>What changed as a result?<Input value={outcome} onChange={(e) => { setOutcome(e.target.value); setConfirmed(false); }} placeholder="Faster reports during load tests" /></label>}
    {outcome.trim() && <div className="resume-fields"><label>Measured before<InputNumber value={before} onChange={(v) => { setBefore(v); setConfirmed(false); }} /></label>
      <label>Measured after<InputNumber value={after} onChange={(v) => { setAfter(v); setConfirmed(false); }} /></label>
      <label>Same unit<Input value={unit} onChange={(e) => { setUnit(e.target.value); setConfirmed(false); }} placeholder="ms" /></label></div>}
    {creation && <div className="resume-fields"><label>Skills<Input value={skills} onChange={(e) => setSkills(e.target.value)} /></label>
      <label>Education<Input value={education} onChange={(e) => setEducation(e.target.value)} /></label></div>}
    {bullet && <Card size="small"><Paragraph>{bullet}.</Paragraph>{pct !== null && <Text type="secondary">Change computed as (after − before) ÷ before. Confirm both measurements before using it.</Text>}</Card>}
    <Checkbox checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)}>I confirm the details I supplied.</Checkbox>
    <Button type="primary" disabled={!confirmed || (!creation && !bullet)} onClick={apply}>{creation ? 'Use this draft' : 'Insert achievement'}</Button>
  </Space>;
}

interface Props {
  resume: Resume;
  report: Report | null;
  jump: { line: number } | null;
  suggestions: Suggestion[];
  rewritePending: boolean;
  onRewrite: (ids: string[]) => void;
  onDismiss: (item: Suggestion) => void;
  onSaved: (value: Resume) => void;
  onError: (error: unknown) => void;
  onDirty: (dirty: boolean) => void;
}

export default function ResumeEditor({ resume, report, jump, suggestions, rewritePending, onRewrite, onDismiss, onSaved, onError, onDirty }: Props) {
  const [text, setText] = useState(resume.version.text);
  const [confirmation, setConfirmation] = useState(false);
  const [accepted, setAccepted] = useState<string[]>([]);
  const [selection, setSelection] = useState<string[]>([]);
  const [checks, setChecks] = useState<Check[]>([]);
  const [saving, setSaving] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [template, setTemplate] = useState('classic');
  const [coach, setCoach] = useState(false);
  const [history, setHistory] = useState(false);
  const [beforeRevision, setBeforeRevision] = useState<number>();
  const [comparison, setComparison] = useState<Awaited<ReturnType<typeof resumeApi.compare>>>();
  const editor = useRef<TextAreaRef>(null);
  const dirty = text !== resume.version.text;
  const savedLines = useMemo(() => new Set(resume.version.text.split('\n')), [resume.version.text]);
  const mayNeedConfirmation = dirty && text.split('\n').some((line) => line.trim() && !savedLines.has(line) && !heading.test(line.trim()));
  const historyQuery = useQuery(['resume-versions', resume.id, resume.revision], () => resumeApi.versions(resume.id), { enabled: history });

  useEffect(() => { onDirty(dirty); }, [dirty, onDirty]);
  useEffect(() => {
    if (!dirty) { setChecks([]); return; }
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      resumeApi.validate(resume.id, { revision: resume.revision, text }, controller.signal)
        .then((result) => { if (!controller.signal.aborted) setChecks(result.checks); })
        .catch(() => undefined);
    }, 360);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [resume.id, resume.revision, text, dirty]);

  const highlight = (lineNumber: number) => {
    const node = editor.current?.resizableTextArea?.textArea;
    if (!node) return;
    const lines = node.value.split('\n');
    const start = lines.slice(0, lineNumber - 1).reduce((length, line) => length + line.length + 1, 0);
    node.focus();
    node.setSelectionRange(start, start + (lines[lineNumber - 1]?.length || 0));
    const lineHeight = Number.parseFloat(getComputedStyle(node).lineHeight) || 22;
    node.scrollTop = Math.max(0, (lineNumber - 4) * lineHeight);
  };

  useEffect(() => { if (jump) highlight(jump.line); }, [jump]);

  const change = (next: string) => { setText(next); setConfirmation(false); };
  const save = async () => {
    setSaving(true);
    try {
      const value = await resumeApi.save(resume.id, { revision: resume.revision, text, confirmed: confirmation, suggestionIds: accepted });
      setText(value.version.text);
      onDirty(false);
      onSaved(value);
    } catch (error) { onError(error); } finally { setSaving(false); }
  };
  const apply = (item: Suggestion, undo = false) => {
    if (!item.proposal) return;
    const index = Number(item.lineId.slice(1)) - 1;
    const lines = text.split('\n');
    const current = lines[index]?.trim().replace(/^[*•◦▪–—-]+\s*/, '') || '';
    const expected = undo ? item.proposal : item.original;
    if (current !== expected) { onError(new Error('The source line changed. Save the draft and request a new suggestion.')); return; }
    const prefix = lines[index].match(/^\s*[-*•◦▪]\s+/)?.[0] || '';
    lines[index] = prefix + (undo ? item.original : item.proposal);
    change(lines.join('\n'));
    setAccepted(undo ? accepted.filter((id) => id !== item.id) : [...accepted, item.id]);
  };
  const download = async (format: 'pdf' | 'docx') => {
    setDownloading(true);
    try { await downloadResume(resume, format, template); } catch (error) { onError(error); } finally { setDownloading(false); }
  };
  const candidates = (resume.version.workLines || []).map((line) => ({ value: line.lineId, label: `Line ${line.line} · ${line.text}` }));
  const draftIssues = checks.filter((item) => item.status === 'improve' || item.status === 'critical');

  return <>
    <div className="resume-toolbar">
      <Space wrap><Tag>Version {resume.revision}</Tag><Text type={dirty ? 'warning' : 'secondary'}>{dirty ? 'Unsaved changes' : 'Saved locally'}</Text></Space>
      <Space wrap>
        <Button onClick={() => setHistory(true)}>Version history</Button><Button onClick={() => setCoach(true)}>Achievement builder</Button>
        <Button type="primary" disabled={!dirty} loading={saving} onClick={save}>Save version</Button>
      </Space>
    </div>
    <div className="resume-editor-grid">
      <Card className="resume-editor-card" size="small" title="Document preview">
        {text.trim() ? <div className={`resume-paper resume-paper-${template}`}>{text.split('\n').map((line, index) => line.trim()
          ? <button type="button" key={index} className={`resume-page-line${index === 0 ? ' resume-page-title' : heading.test(line.trim()) ? ' resume-page-heading' : ''}`} onClick={() => highlight(index + 1)}>{line.replace(/^#{1,4}\s+/, '')}</button>
          : <div className="resume-page-gap" key={index} />)}</div> : <Empty description="Add content to see a preview" />}
        <Divider />
        <Select aria-label="Resume template" value={template} onChange={setTemplate} options={[{ value: 'classic', label: 'Classic template' }, { value: 'compact', label: 'Compact template' }]} />
        <Space wrap className="resume-export"><Button disabled={dirty || !text.trim()} loading={downloading} onClick={() => download('pdf')}>Download PDF</Button>
          <Button disabled={dirty || !text.trim()} loading={downloading} onClick={() => download('docx')}>Download DOCX</Button></Space>
      </Card>
      <Card className="resume-editor-card" size="small" title="Resume content">
        <Input.TextArea ref={editor} className="resume-textarea" aria-label="Resume content" value={text} onChange={(event) => change(event.target.value)} rows={23} maxLength={48000} />
        {mayNeedConfirmation && <Checkbox checked={confirmation} onChange={(event) => setConfirmation(event.target.checked)}>I confirm the new or changed claims I supplied.</Checkbox>}
        {!!draftIssues.length && dirty && <Alert className="resume-editor-alert" type="info" showIcon message={`${draftIssues.length} checks need attention in this draft`} description={draftIssues.slice(0, 3).map((item) => item.name).join(' · ')} />}
      </Card>
      <Card className="resume-editor-card" size="small" title="Suggestions"
        extra={<Button size="small" disabled={dirty || !selection.length} loading={rewritePending} onClick={() => onRewrite(selection)}>Suggest edits</Button>}>
        <Space direction="vertical" className="resume-full">
          <Select mode="multiple" showSearch maxCount={8} className="resume-full" aria-label="Lines to improve" placeholder="Select saved lines" options={candidates} value={selection} onChange={setSelection} optionFilterProp="label" />
          {!suggestions.length && !rewritePending && <Paragraph type="secondary">Select up to eight saved experience or project lines.</Paragraph>}
          {suggestions.filter((item) => !item.dismissed).map((item) => <div className="resume-finding" key={item.id}>
            <Space wrap><Button type="link" size="small" onClick={() => highlight(Number(item.lineId.slice(1)))}>Line {item.lineId.slice(1)}</Button>
              <Tag color={item.status === 'supported' ? 'green' : item.status === 'blocked' ? 'red' : 'gold'}>{item.status === 'supported' ? 'Copy edit' : item.status === 'blocked' ? 'Unsupported change blocked' : item.status === 'confirmation_required' ? 'Confirm facts' : 'Needs more detail'}</Tag></Space>
            <Paragraph type="secondary">{item.original}</Paragraph>
            {item.proposal && <Paragraph strong>{item.proposal}</Paragraph>}
            <Paragraph>{item.question}</Paragraph>
            <Space wrap>{item.proposal && <Button size="small" onClick={() => apply(item, accepted.includes(item.id))}>{accepted.includes(item.id) ? 'Undo' : 'Apply to draft'}</Button>}
              <Button size="small" type="link" disabled={accepted.includes(item.id)} onClick={() => onDismiss(item)}>Dismiss</Button></Space>
          </div>)}
          {!!report?.bulletFeedback.length && <Text type="secondary">Use the Content report to see feedback on individual achievements.</Text>}
        </Space>
      </Card>
    </div>
    <Modal title="Achievement builder" open={coach} onCancel={() => setCoach(false)} footer={null} destroyOnClose>
      <ResumeBuilder onInsert={(bullet) => {
        const lines = text.split('\n');
        const node = editor.current?.resizableTextArea?.textArea;
        const index = node ? text.slice(0, node.selectionStart).split('\n').length : lines.length;
        lines.splice(index, 0, bullet);
        change(lines.join('\n')); setCoach(false);
      }} />
    </Modal>
    <Modal title="Version history" open={history} onCancel={() => setHistory(false)} footer={null} width={680}>
      <Space direction="vertical" className="resume-full">
        <Select className="resume-full" aria-label="Version to compare" placeholder="Compare a version with the current one"
          value={beforeRevision} options={(historyQuery.data || []).filter((version) => version.revision !== resume.revision)
            .map((version) => ({ value: version.revision, label: `Version ${version.revision} · ${version.summary}` }))}
          onChange={async (target) => {
            setBeforeRevision(target);
            setComparison(undefined);
            try { setComparison(await resumeApi.compare(resume.id, target, resume.revision)); } catch (error) { onError(error); }
          }} />
        {beforeRevision && comparison && <>{comparison.comparable ? <Text>Quality {comparison.scores[0]?.quality ?? '—'} → {comparison.scores[1]?.quality ?? '—'} · Job match {comparison.scores[0]?.jobMatch ?? '—'} → {comparison.scores[1]?.jobMatch ?? '—'}</Text> :
          <Text type="secondary">Score comparison requires two assessments with the same settings.</Text>}
          <pre className="resume-pre">{comparison.diff || 'These versions have identical content.'}</pre>
          <Button disabled={dirty} onClick={async () => {
            try { const value = await resumeApi.restore(resume.id, resume.revision, beforeRevision); setHistory(false); onSaved(value); } catch (error) { onError(error); }
          }}>Restore as a new version</Button></>}
        <Text type="secondary">Each save keeps a separate version and preserves the source of each line.</Text>
      </Space>
    </Modal>
  </>;
}
