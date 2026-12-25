import { useRef, useState, type ReactNode } from 'react';
import { Alert, Button, Card, Collapse, Progress, Space, Tag, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router-dom';
import { errorMessage } from '@/api/client';
import { blueprintApi, type BlueprintReport, type ProgressPoint, type ReportPoint } from '@/api/blueprint';
import { isScore, num, replayKey, reviewApi, type FullReport } from './report/api';
import { questionAnchor, ReplayCard } from './report/Replay';
import { FourAnswers, ThreeSigns } from './report/Summary';
import { DIFFICULTY_LABEL } from './setup';

const { Text, Title, Paragraph } = Typography;

const VERDICT_COLOUR: Partial<Record<BlueprintReport['result']['verdict'], string>> = {
  pass: 'success', borderline: 'warning', not_yet: 'error',
};
const READINESS: Record<BlueprintReport['result']['readiness'], string> = {
  ready: 'Ready for this level',
  nearly: 'Nearly ready for this level',
  not_yet: 'Not ready for this level yet',
  unknown: 'Not enough answers to judge your level',
};
const SKILL_STATUS: Record<BlueprintReport['skills'][number]['status'], { label: string; colour?: string }> = {
  demonstrated: { label: 'Shown', colour: 'success' },
  partial: { label: 'Partly shown', colour: 'warning' },
  claimed: { label: 'Said, not shown' },
  missing: { label: 'Missing', colour: 'error' },
  contradicted: { label: 'Answers disagree', colour: 'error' },
  uncertain: { label: 'Not clear' },
  not_assessed: { label: 'Not asked' },
};
/** Points kept per line of the progress card, so it fits on a phone. */
const PROGRESS_SHOWN = 6;

const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`;

function Quote({ children }: { children: string }) {
  if (!children) return null;
  return (
    <blockquote style={{ margin: '4px 0', paddingInlineStart: 12, borderInlineStart: '3px solid var(--buddy-border)' }}>
      “{children}”
    </blockquote>
  );
}

function Labelled({ label, children }: { label: string; children: ReactNode }) {
  return children ? <div><Text type="secondary">{label}</Text><div>{children}</div></div> : null;
}

function Points({ title, points }: { title: string; points: ReportPoint[] }) {
  if (!points?.length) return null;
  return (
    <Card size="small" title={title}>
      <Space direction="vertical" size="middle">
        {points.map((point, index) => (
          <div key={index}>
            <Text strong>{point.feedback}</Text>
            {point.question && <div><Text type="secondary">{point.question}</Text></div>}
            <Quote>{point.answer}</Quote>
          </div>
        ))}
      </Space>
    </Card>
  );
}

function Result({ report, provisional }: { report: FullReport; provisional: boolean }) {
  const { result, parts, first } = report;
  return (
    <Card size="small" title="Result">
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        <div>
          <Tag color={VERDICT_COLOUR[result.verdict]}>{result.label}</Tag>
          {provisional && <Tag color="warning">Provisional: please check what Buddy heard</Tag>}
          {isScore(result.performance) && (
            <Title level={4} style={{ margin: '8px 0 0' }}>
              {num(result.performance)} out of {result.maxScore}
              {result.levelShown && ` at ${DIFFICULTY_LABEL[result.levelShown]}`}
            </Title>
          )}
          {first && (
            <div><Text type="secondary">
              {report.mode === 'real' && `First result: ${first.label}${isScore(first.performance) ? `, ${num(first.performance)}` : ''}. `}
              Changed after you corrected the transcript.
            </Text></div>
          )}
          <Text>{READINESS[result.readiness]}</Text>
          {DIFFICULTY_LABEL[result.levelNeeded] && (
            <Text type="secondary"> (this job needs {DIFFICULTY_LABEL[result.levelNeeded]})</Text>
          )}
          {result.early && <div><Text type="secondary">A short interview gives a first impression. A longer one is surer.</Text></div>}
          <div><Text type="secondary">This is Buddy&apos;s estimate, not a company&apos;s decision.</Text></div>
        </div>
        {result.why?.length > 0 && (
          <ul style={{ margin: 0, paddingInlineStart: 20 }}>{result.why.map((w) => <li key={w}>{w}</li>)}</ul>
        )}
        {parts?.map((part) => (
          <div key={part.key}>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
              <span><Text strong>{part.label}</Text> <Text type="secondary">{part.weight}% of the score</Text></span>
              <Text>{isScore(part.score) ? num(part.score) : 'Not assessed'}</Text>
            </div>
            <Progress percent={isScore(part.score) ? (part.score / result.maxScore) * 100 : 0} showInfo={false} size="small"
              aria-label={part.label} />
          </div>
        ))}
      </Space>
    </Card>
  );
}

function Fixes({ fixes }: { fixes: BlueprintReport['fixes'] }) {
  if (!fixes?.length) return null;
  return (
    <Card size="small" title={fixes.length === 1 ? 'What to fix first' : `Top ${fixes.length} things to fix`}>
      <Space direction="vertical" size="large" style={{ width: '100%' }}>
        {fixes.map((fix, index) => (
          <Space key={index} direction="vertical" size="small" style={{ width: '100%' }}>
            <Text strong>{index + 1}. {fix.title}</Text>
            {fix.why && <Text>{fix.why}</Text>}
            <Labelled label="Question">{fix.question}</Labelled>
            <Labelled label="Your answer">{fix.quote && <Quote>{fix.quote}</Quote>}</Labelled>
            <Labelled label="What was missing">{fix.missing}</Labelled>
            <Labelled label="A better answer">
              {fix.better && <div style={{ whiteSpace: 'pre-wrap' }}>{fix.better}</div>}
            </Labelled>
            <Labelled label="Study">
              {fix.study?.length > 0 && (
                <Space wrap size={[16, 4]}>
                  {fix.study.map((s) => <Link key={s.path} to={s.path}>{s.label}</Link>)}
                </Space>
              )}
            </Labelled>
          </Space>
        ))}
      </Space>
    </Card>
  );
}

function Sections({ sections }: { sections: BlueprintReport['sections'] }) {
  if (!sections?.length) return null;
  return (
    <Card size="small" title="Each section">
      <Collapse size="small" ghost items={sections.map((s, index) => ({
        key: index,
        label: (
          <Space wrap size={8}>
            <Text strong>{s.label}</Text>
            <Tag>{DIFFICULTY_LABEL[s.difficulty] ?? s.difficulty}</Tag>
            <Text>{!s.answered ? 'Not answered' : isScore(s.score) ? num(s.score) : 'Not scored'}</Text>
          </Space>
        ),
        children: (
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            {(s.hints > 0 || s.explanations > 0) && (
              <Text type="secondary">
                With {[s.hints > 0 && plural(s.hints, 'hint'), s.explanations > 0 && plural(s.explanations, 'explanation')]
                  .filter(Boolean).join(' and ')}, which lowers the score.
              </Text>
            )}
            {s.items?.map((item) => (
              <div key={item.label}>
                <Text strong>{item.label}: {isScore(item.score) ? num(item.score) : item.asked === false ? 'not asked' : 'not assessed'}</Text>
                {item.reason && <div><Text type="secondary">{item.reason}</Text></div>}
                <Quote>{item.quote}</Quote>
              </div>
            ))}
            {!s.items?.length && <Text type="secondary">Nothing to show for this section.</Text>}
          </Space>
        ),
      }))} />
    </Card>
  );
}

function Skills({ skills }: { skills: BlueprintReport['skills'] }) {
  if (!skills?.length) return null;
  return (
    <Card size="small" title="Skills">
      <Space direction="vertical" size="small" style={{ width: '100%' }}>
        {skills.map((s) => (
          <div key={s.skill}>
            <Space wrap size={8}>
              <Text strong>{s.skill}</Text>
              {s.mustHave && <Tag>Must have</Tag>}
              <Tag color={SKILL_STATUS[s.status]?.colour}>{SKILL_STATUS[s.status]?.label ?? s.status}</Tag>
              {isScore(s.score) && <Text>{num(s.score)}</Text>}
            </Space>
            <Quote>{s.quote}</Quote>
          </div>
        ))}
      </Space>
    </Card>
  );
}

function Speaking({ speaking }: { speaking: BlueprintReport['speaking'] }) {
  if (!speaking?.answers) return null;
  const facts = [
    speaking.averageWords > 0 && `${Math.round(speaking.averageWords)} words in an average answer`,
    speaking.wordsPerMinute > 0 && `${Math.round(speaking.wordsPerMinute)} words a minute`,
    isScore(speaking.fillers) && `${plural(speaking.fillers, 'filler word')}`,
  ].filter(Boolean);
  if (!facts.length && !speaking.notes?.length) return null;
  return (
    <Card size="small" title="How you spoke">
      {facts.length > 0 && <Paragraph style={{ marginBottom: speaking.notes?.length ? 8 : 0 }}>{facts.join(' · ')}</Paragraph>}
      {speaking.notes?.map((note) => <div key={note}><Text type="secondary">{note}</Text></div>)}
    </Card>
  );
}

/** Scores over time. Only interviews at the same difficulty can be compared. */
function ProgressOverTime({ sessionId, report }: { sessionId: string; report: BlueprintReport }) {
  const { data } = useQuery(['blueprint-progress', sessionId], blueprintApi.progress);
  const difficulty = data?.find((p) => p.sessionId === sessionId)?.difficulty ?? report.difficulty ?? report.result.levelShown;
  const same = (data ?? []).filter((p) => p.difficulty === difficulty);
  if (same.length < 2) return null;
  const line = (label: string, pick: (p: ProgressPoint) => number | null | undefined) => {
    const scores = same.map(pick).filter(isScore).slice(-PROGRESS_SHOWN);
    return scores.length > 1 && (
      <div key={label} style={{ display: 'flex', flexWrap: 'wrap', gap: '0 12px' }}>
        <Text strong style={{ minWidth: 100 }}>{label}</Text>
        <Text>{scores.map(num).join(' → ')}</Text>
      </div>
    );
  };
  return (
    <Card size="small" title={`Your progress at ${DIFFICULTY_LABEL[difficulty] ?? difficulty}`}>
      {line('Overall', (p) => p.performance)}
      {report.sections?.map((s) => s.section).filter((key, i, all) => all.indexOf(key) === i).map((key) =>
        line(report.sections.find((s) => s.section === key).label, (p) => p.sections?.[key]))}
      <Text type="secondary" style={{ fontSize: 12 }}>Oldest first, out of {report.result.maxScore}.</Text>
    </Card>
  );
}

/** Practice more: one missing skill now, or the next full interview. */
function NextSteps({ sessionId, report }: { sessionId: string; report: BlueprintReport }) {
  const navigate = useNavigate();
  const launchId = useRef<string>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const extra = report.extraRound;

  const startExtra = async () => {
    setBusy(true);
    setError(undefined);
    try {
      launchId.current ??= crypto.randomUUID();
      const created = await blueprintApi.extraRound(sessionId, launchId.current);
      navigate(`/interview/mock/${created.sessionId}`);
    } catch (e) {
      setError(errorMessage(e));
      setBusy(false);
    }
  };

  return (
    <Card size="small" title="What to do next">
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        {report.nextStep && <Text>{report.nextStep}</Text>}
        {report.next && <Text type="secondary">Next interview: {report.next.label}</Text>}
        <Space wrap>
          <Button type="primary" onClick={() => navigate('/mock-interview', { state: { blueprintSetup: report.next?.setup ?? {} } })}>
            {report.next ? 'Set up the next interview' : 'Set up a new interview'}
          </Button>
          {extra?.available && !extra.done && (
            <Button loading={busy} onClick={() => void startExtra()}>
              {extra.skill ? `Extra round on ${extra.skill}` : 'Extra round'}
            </Button>
          )}
        </Space>
        {error && <Alert type="error" showIcon message={error} />}
      </Space>
    </Card>
  );
}

export function BlueprintReportView({ sessionId, report: saved }: { sessionId: string; report: BlueprintReport }) {
  const [corrected, setCorrected] = useState<FullReport>();
  const [open, setOpen] = useState<string[]>([]);
  const report: FullReport = corrected ?? saved;
  // Without the replay (an older server, or questions that are gone) the report stays as it was.
  const { data: replay, isLoading } = useQuery(replayKey(sessionId), () => reviewApi.replay(sessionId), { retry: 1, staleTime: 60_000 });
  const signs = report.indicators && { ...report.indicators, ...replay?.indicators };

  const show = (questionId: string) => {
    setOpen((ids) => [...ids.filter((id) => id !== questionId), questionId]);
    window.setTimeout(() => document.getElementById(questionAnchor(questionId))?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 50);
  };
  const check = (answerId: number) => {
    const question = replay?.questions.find((q) => q.lines.some((line) => line.who === 'you' && line.answerId === answerId));
    if (question) show(question.id);
  };

  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <FourAnswers answers={report.answers} onOpen={show} />
      <Result report={report} provisional={!!signs?.transcript?.provisional} />
      <ThreeSigns signs={signs} onOpen={show} onCheck={check} />
      <Points title="What went well" points={report.strengths} />
      <Fixes fixes={report.fixes} />
      {!report.fixes?.length && <Points title="What to improve" points={report.improvements} />}
      <ReplayCard sessionId={sessionId} replay={replay} loading={isLoading} open={open} onOpen={setOpen}
        onCorrected={async () => setCorrected(await reviewApi.report(sessionId))} />
      <Sections sections={report.sections} />
      <Skills skills={report.skills} />
      {report.notAssessed?.length > 0 && (
        <Card size="small" title="Not assessed"><Text>{report.notAssessed.join(', ')}</Text></Card>
      )}
      {report.truthNotes?.length > 0 && (
        <Card size="small" title="Worth checking in your resume">
          {report.truthNotes.map((note) => <div key={note}><Text>{note}</Text></div>)}
        </Card>
      )}
      <Speaking speaking={report.speaking} />
      <ProgressOverTime sessionId={sessionId} report={report} />
      <NextSteps sessionId={sessionId} report={report} />
    </div>
  );
}
