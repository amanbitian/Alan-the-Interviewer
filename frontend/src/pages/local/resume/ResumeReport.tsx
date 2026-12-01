import { useMemo, useState } from 'react';
import { Alert, Button, Card, Col, Collapse, Descriptions, Empty, Input, Progress, Row, Select, Space, Tabs, Tag, Typography } from 'antd';
import type { AtsReport, Check, Evidence, Report, Score } from './resumeApi';

const { Text, Title, Paragraph } = Typography;
const labels: Record<string, string> = {
  impact: 'Impact and achievements', experience: 'Experience presentation', writing: 'Writing and grammar',
  skills: 'Skills presentation', structure: 'Structure', brevity: 'Brevity and readability', consistency: 'Internal consistency',
  passed: 'Passed', improve: 'Improve', critical: 'Review first', unknown: 'Unknown', failed: 'Unavailable',
  not_applicable: 'Not applicable', supported: 'Supported', partial: 'Partially supported', mentioned: 'Mentioned only',
  not_evidenced: 'No evidence found', below_requirement: 'Below documented requirement', unavailable: 'Unscored',
  required: 'Required', preferred: 'Preferred', responsibility: 'Responsibility',
};

export function ScoreCard({ label, value, note }: { label: string; value?: Pick<Score, 'score'> & Partial<Score> | null; note?: string }) {
  return <Card className="resume-score" size="small">
    <Text type="secondary">{label}</Text>
    <Title level={3}>{value?.score == null ? '—' : <>{value.score}<Text type="secondary" className="resume-score-unit"> / 100</Text></>}</Title>
    {value?.coverage !== undefined && <Progress size="small" percent={value.coverage} showInfo={false} strokeColor="#47767d" />}
    <Text type="secondary">{value?.coverage !== undefined ? `${value.coverage}% coverage${value.score == null ? ' · score withheld' : ''}` : note || 'Run an assessment'}</Text>
  </Card>;
}

function EvidenceLinks({ ids, spans, onEvidence }: { ids: string[]; spans: Map<string, Evidence>; onEvidence?: (line: number) => void }) {
  if (!ids.length) return null;
  return <ul className="resume-evidence-list">{ids.flatMap((id) => {
    const span = spans.get(id);
    if (!span) return [];
    const label = `${span.page ? `Page ${span.page} · ` : ''}Line ${span.line}`;
    return [<li key={id}>{onEvidence ? <Button size="small" type="link" onClick={() => onEvidence(span.line)}>{label}</Button> : <Tag>{label}</Tag>} {span.text}</li>];
  })}</ul>;
}

function CheckRow({ item, spans, onEvidence }: { item: Check; spans: Map<string, Evidence>; onEvidence?: (line: number) => void }) {
  const color = item.status === 'critical' ? 'red' : item.status === 'improve' ? 'gold' : item.status === 'passed' ? 'green' : undefined;
  return <div className="resume-finding">
    <Space wrap><Text strong>{item.name}</Text><Tag color={color}>{labels[item.status]}</Tag>{item.rating !== null && <Text type="secondary">{item.rating} / 5</Text>}</Space>
    {item.finding && <Paragraph>{item.finding}</Paragraph>}
    {item.recommendation && item.status !== 'passed' && <Paragraph type="secondary">{item.recommendation}</Paragraph>}
    <EvidenceLinks ids={item.evidence} spans={spans} onEvidence={onEvidence} />
  </div>;
}

export function AtsPanel({ ats, spans = [], onDownload }: { ats: AtsReport; spans?: Evidence[]; onDownload?: () => void }) {
  const byId = new Map((ats.evidenceSpans ?? spans).map((span) => [span.id, span]));
  if (!ats.parser) return <Empty description="Upload a document to test its extraction" />;
  return <Space direction="vertical" size="middle" className="resume-full">
    <Alert type="info" showIcon message="Local extraction test for the original upload" description="This score describes the extraction paths shown here. Employer systems may extract the same file differently." />
    <Descriptions size="small" column={{ xs: 1, sm: 2, lg: 3 }} bordered items={[
      { key: 'parser', label: 'Parser', children: ats.parser },
      { key: 'compare', label: 'Comparison', children: ats.comparisonParser || 'Unavailable' },
      { key: 'name', label: 'Detected name', children: ats.fields.name || '—' },
      { key: 'email', label: 'Email', children: ats.fields.email?.join(', ') || '—' },
      { key: 'phone', label: 'Phone', children: ats.fields.phone?.join(', ') || '—' },
      { key: 'sections', label: 'Sections', children: ats.fields.sections?.join(', ') || '—' },
    ]} />
    {!!ats.unreadablePages?.length && <Alert type="warning" showIcon message={`Unreadable pages ${ats.unreadablePages.join(', ')}`} />}
    {!!ats.ocrPages?.length && <Text type="secondary">OCR used on pages {ats.ocrPages.join(', ')}.</Text>}
    {onDownload && <Button onClick={onDownload}>Download original</Button>}
    <Collapse items={[
      { key: 'checks', label: 'Extraction checks', children: ats.checks.map((item) => <CheckRow key={item.id} item={item} spans={byId} />) },
      { key: 'text', label: 'Extracted text', children: <pre className="resume-pre">{ats.extractedText || 'The parser could not extract text.'}</pre> },
      ...(ats.comparisonText ? [{ key: 'compare', label: 'Comparison extraction', children: <pre className="resume-pre">{ats.comparisonText}</pre> }] : []),
      ...(ats.headerFooterText ? [{ key: 'headers', label: 'Header and footer text', children: <pre className="resume-pre">{ats.headerFooterText}</pre> }] : []),
    ]} />
  </Space>;
}

function Practice({ report }: { report: Report }) {
  const questions = useMemo(() => {
    const gaps = report.jobMatch?.requirements.filter((item) => item.status !== 'supported').map((item) => `What concrete example would you use to demonstrate this requirement? ${item.text}`) || [];
    const probes = report.bulletFeedback.filter((item) => item.question).map((item) => item.question);
    return Array.from(new Set([...gaps, ...probes, 'Describe one contribution, your own role, and what changed as a result.'])).slice(0, 8);
  }, [report]);
  const [position, setPosition] = useState(0);
  const [answers, setAnswers] = useState<Record<number, string>>({});
  const [reflection, setReflection] = useState(false);
  const answer = answers[position] || '';
  const go = (next: number) => { setPosition(next); setReflection(false); };
  return <Card size="small" title="Interview practice" className="resume-practice">
    <Space direction="vertical" className="resume-full">
      <Text type="secondary">Question {position + 1} of {questions.length}</Text>
      <Text strong>{questions[position]}</Text>
      <Input.TextArea aria-label="Practice answer" rows={4} maxLength={3000} value={answer} onChange={(event) => { setAnswers({ ...answers, [position]: event.target.value }); setReflection(false); }} />
      <Space wrap><Button disabled={position === 0} onClick={() => go(position - 1)}>Previous</Button>
        <Button disabled={!answer.trim()} onClick={() => setReflection(true)}>Review answer</Button>
        <Button disabled={position + 1 >= questions.length} onClick={() => go(position + 1)}>Next</Button></Space>
      {reflection && <Alert type="info" showIcon message="Check your example" description="Name your action, explain how you did it, and describe a result you can support. Distinguish what you did from what the team did." />}
    </Space>
  </Card>;
}

export default function ResumeReport({ report, onEvidence, onDownload }: { report: Report; onEvidence: (line: number) => void; onDownload?: () => void }) {
  const spans = useMemo(() => new Map(report.spans.map((span) => [span.id, span])), [report.spans]);
  const [filter, setFilter] = useState('attention');
  const priority = report.checks.filter((item) => item.status === 'critical' || item.status === 'improve')
    .sort((a, b) => (a.rating ?? 5) - (b.rating ?? 5)).slice(0, 4);
  const checks = report.checks.filter((item) => filter === 'all' || filter === 'attention' && ['critical', 'improve'].includes(item.status) || filter === item.status);
  const market = report.market;
  const oldSnapshot = market && (Date.now() - Date.parse(market.asOf)) > 90 * 86400000;
  return <>
    <Row gutter={[12, 12]} className="resume-score-grid">
      <Col xs={12} xl={6}><ScoreCard label="Resume quality" value={report.quality} /></Col>
      <Col xs={12} xl={6}><ScoreCard label="ATS readiness" value={report.ats.parser ? report.ats : null} note="Upload a source file" /></Col>
      <Col xs={12} xl={6}><ScoreCard label="Job match" value={report.jobMatch} note="Add a job description" /></Col>
      <Col xs={12} xl={6}><ScoreCard label="Market alignment" value={market ? { score: market.score } : null} note={market ? `${market.jobCount} postings · imported sample` : 'Select a local snapshot'} /></Col>
    </Row>
    <Tabs items={[
      { key: 'overview', label: 'Overview', children: <Row gutter={[16, 16]}>
        <Col xs={24} lg={10}><Card size="small" title="Quality breakdown">{Object.entries(report.quality.breakdown).map(([key, score]) => <div className="resume-dimension" key={key}>
          <Text>{labels[key]}</Text><Text strong>{score.score ?? '—'} <Text type="secondary">· {score.coverage}% covered</Text></Text>
        </div>)}<Text type="secondary">Version {report.revision} · Rubric {report.rubric}</Text></Card></Col>
        <Col xs={24} lg={14}><Card size="small" title="Highest-priority findings">
          {priority.length ? priority.map((item) => <CheckRow key={item.id} item={item} spans={spans} onEvidence={onEvidence} />) : <Empty description="No priority findings in the completed checks" />}
        </Card></Col>
      </Row> },
      { key: 'content', label: 'Content', children: <Space direction="vertical" className="resume-full">
        <Select aria-label="Filter checks" value={filter} onChange={setFilter} options={[
          { value: 'attention', label: 'Needs attention' }, { value: 'all', label: 'All checks' },
          ...['passed', 'unknown', 'failed', 'not_applicable'].map((value) => ({ value, label: labels[value] })),
        ]} />
        {checks.length === 0 ? <Empty description="No checks match this filter" /> : <Card size="small">{checks.map((item) => <CheckRow key={item.id} item={item} spans={spans} onEvidence={onEvidence} />)}</Card>}
        {!!report.bulletFeedback.length && <Card size="small" title="Achievement feedback">{report.bulletFeedback.map((item) => <div className="resume-finding" key={item.lineId}>
          <Text strong>{item.rating} / 5</Text>{item.question && <Paragraph>{item.question}</Paragraph>}
          <EvidenceLinks ids={[item.lineId]} spans={spans} onEvidence={onEvidence} />
        </div>)}</Card>}
      </Space> },
      { key: 'ats', label: 'ATS', children: <AtsPanel ats={report.ats} spans={report.spans} onDownload={onDownload} /> },
      { key: 'match', label: 'Job match', children: report.jobMatch ? <Card size="small" title={`${report.jobMatch.requiredGaps} required items to review`}>
        {report.jobMatch.requirements.length ? report.jobMatch.requirements.map((item) => <div className="resume-finding" key={item.id}>
          <Space wrap><Tag>{labels[item.priority]}</Tag><Tag color={item.status === 'supported' ? 'green' : undefined}>{labels[item.status] || item.status}</Tag></Space>
          <Paragraph strong>{item.text}</Paragraph><Text type="secondary">{item.reason}</Text>
          <EvidenceLinks ids={item.evidence} spans={spans} onEvidence={onEvidence} />
        </div>) : <Empty description="No requirements were identified in this job description" />}
      </Card> : <Empty description="Select a challenge or paste a job description in Analysis setup" /> },
      { key: 'market', label: 'Market', children: market ? <Card size="small" title={market.name}>
        <Paragraph>{market.jobCount} unique postings · {market.employerCount} named employers · {market.location || 'Any location'} · {market.level || 'Any seniority'} · collected {market.asOf}</Paragraph>
        {oldSnapshot && <Alert type="warning" showIcon message="Snapshot is more than 90 days old" />}
        <Paragraph type="secondary">Frequencies describe the imported sample.</Paragraph>
        {market.skills.map((item) => <div className="resume-finding" key={item.skill}>
          <Space wrap><Text strong>{item.skill}</Text><Text>{Math.round(item.frequency * 100)}% of postings</Text><Tag>{labels[item.status]}</Tag></Space>
          <EvidenceLinks ids={item.evidence} spans={spans} onEvidence={onEvidence} />
        </div>)}
      </Card> : <Empty description="Import or select a local posting snapshot in Analysis setup" /> },
      { key: 'practice', label: 'Practice', children: <Practice key={report.revision} report={report} /> },
    ]} />
  </>;
}
