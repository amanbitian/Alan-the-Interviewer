/**
 * One SQL question: the task and its tables on the left, the editor and
 * results on the right. "Run" shows what the query returns on the sample
 * data; "Submit" also compares it on hidden data and marks it solved.
 */
import React, { useRef, useState } from 'react';
import { Alert, App as AntApp, Button, Drawer, Input, Segmented, Skeleton, Space, Tooltip } from 'antd';
import {
  BookOutlined,
  BulbOutlined,
  CheckOutlined,
  ConsoleSqlOutlined,
  EyeOutlined,
  LeftOutlined,
  ReadOutlined,
  RightOutlined,
  StarFilled,
  StarOutlined,
} from '@ant-design/icons';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import { errorMessage } from '@/api/client';
import { CheatsheetView } from '@/pages/practice/CheatsheetView';
import { CompanyChips, DifficultyPill } from '@/pages/practice/components';
import { fmtClock, useDeferredSave, usePracticeProgress, useQuestionTimer } from '@/pages/practice/progress';
import type { Status } from '@/pages/practice/types';
import { BASE, sqlApi, useCatalog, type CheckResult, type Dataset, type RunResult, type SqlTopic } from './api';
import { SqlWalkthrough } from './SqlWalkthrough';
import { CatalogError, DialectHelp, Grid, RunOutput, SchemaBrowser } from './components';
import { SqlEditor } from './SqlEditor';

export const SqlQuestionPage: React.FC = () => {
  const { topicId, questionId } = useParams();
  const { catalog, error, retry } = useCatalog();
  if (error) return <CatalogError message={error} retry={retry} />;
  if (!catalog) return <Skeleton active paragraph={{ rows: 10 }} />;
  const topic = catalog.topics.find((t) => t.id === topicId);
  const index = topic?.questions.findIndex((q) => q.id === questionId) ?? -1;
  const dataset = catalog.datasets.find((d) => d.id === topic?.questions[index]?.dataset);
  if (!topic || !dataset) {
    return <Alert type="warning" showIcon message="Question not found" description={<Link to={BASE}>Back to SQL practice</Link>} />;
  }
  return <Solve key={questionId} topic={topic} index={index} dataset={dataset} />;
};

const Verdict: React.FC<{ result: CheckResult }> = ({ result }) => {
  if (result.correct) return <Alert type="success" showIcon message="Correct" description={result.message} />;
  const title = result.error ? 'Your query did not run' : 'Not correct yet';
  return (
    <Alert
      type="error"
      showIcon
      message={result.where === 'hidden' ? `${title} on the hidden data` : title}
      description={
        <>
          {result.message}
          {result.where === 'hidden' && ' It passes on the sample, so look for a case the sample does not show: ties, NULLs, duplicates.'}
          {(result.extra.length > 0 || result.missing.length > 0) && (
            <div className="sq-diff">
              {result.missing.length > 0 && (
                <>
                  <b>Missing from your result, for example</b>
                  <Grid className="sq-missing" columns={result.columns} rows={result.missing} />
                </>
              )}
              {result.extra.length > 0 && (
                <>
                  <b>In your result but not expected, for example</b>
                  <Grid className="sq-extra" columns={result.columns} rows={result.extra} />
                </>
              )}
            </div>
          )}
        </>
      }
    />
  );
};

const Solve: React.FC<{ topic: SqlTopic; index: number; dataset: Dataset }> = ({ topic, index, dataset }) => {
  const q = topic.questions[index];
  const navigate = useNavigate();
  const location = useLocation();
  const { message } = AntApp.useApp();
  const { map, update, addSeconds } = usePracticeProgress();
  const rec = map[q.id];

  const [sql, setSql] = useState(rec?.code?.sql ?? '');
  const [notes, setNotes] = useState(rec?.notes ?? '');
  const [showHint, setShowHint] = useState(false);
  const [showGuide, setShowGuide] = useState(false);
  const [solution, setSolution] = useState<string | null>(null);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [busy, setBusy] = useState<'run' | 'check' | null>(null);
  const [run, setRun] = useState<{ result: RunResult; line: number } | null>(null);
  const [verdict, setVerdict] = useState<CheckResult | null>(null);
  const unsavedSeconds = useQuestionTimer(q.id, addSeconds);
  const { defer } = useDeferredSave(q.id);

  // The newest record, for saves that run after a delay or a request.
  const latest = useRef(rec);
  latest.current = rec;
  const startedPatch = () => ((latest.current?.status ?? 'todo') === 'todo' ? { status: 'attempted' as Status } : {});

  const onSql = (value: string) => {
    setSql(value);
    defer(() => update(q.id, { code: { sql: value }, language: 'sql', ...startedPatch() }));
  };

  const doRun = async (text: string, line: number) => {
    setBusy('run');
    try {
      const result = await sqlApi.run(q.id, text);
      setVerdict(null);
      setRun({ result, line });
    } catch (e) {
      void message.error(errorMessage(e));
    } finally {
      setBusy(null);
    }
  };

  const doCheck = async () => {
    setBusy('check');
    try {
      const result = await sqlApi.check(q.id, sql);
      setRun(null);
      setVerdict(result);
      update(q.id, result.correct ? { status: 'solved' } : startedPatch());
    } catch (e) {
      void message.error(errorMessage(e));
    } finally {
      setBusy(null);
    }
  };

  const showSolution = () => {
    update(q.id, { solutionOpened: true });
    sqlApi.solution(q.id).then(setSolution, (e: unknown) => void message.error(errorMessage(e)));
  };

  const back = (location.state as { from?: string } | null)?.from ?? `${BASE}/${topic.id}?tab=questions`;
  const prev = topic.questions[index - 1];
  const next = topic.questions[index + 1];
  const go = (id: string) => navigate(`${BASE}/${topic.id}/${id}`, { state: { from: back } });
  const { columns, rows, rowCount } = q.expected;

  return (
    <div className="pr-root" style={{ ['--pr-accent' as string]: topic.color }}>
      <div className="pr-crumbs">
        <button type="button" onClick={() => navigate(back)}>
          <LeftOutlined /> {topic.label}
        </button>
        <span>/</span>
        <span>
          Question {index + 1} of {topic.questions.length}
        </span>
      </div>

      <div className="pr-solve-grid">
        <section className="pr-panel">
          <div className="pr-meta-row" style={{ justifyContent: 'space-between', flexWrap: 'nowrap' }}>
            <h2>{q.title}</h2>
            <Tooltip title={rec?.bookmarked ? 'Remove bookmark' : 'Bookmark'}>
              <Button
                type="text"
                aria-label="Bookmark"
                icon={rec?.bookmarked ? <StarFilled style={{ color: '#f59f00' }} /> : <StarOutlined />}
                onClick={() => update(q.id, { bookmarked: !rec?.bookmarked })}
              />
            </Tooltip>
          </div>
          <div className="pr-meta-row">
            <DifficultyPill value={q.difficulty} />
            {q.tags.map((t) => (
              <span key={t} className="pr-tag">{t}</span>
            ))}
            <span className="pr-q-time">About {q.minutes} min</span>
          </div>

          <p className="pr-statement">{q.statement}</p>

          <div className="pr-section-label">Expected result on the sample data</div>
          <Grid columns={columns} rows={rows} />
          <div className="sq-muted" style={{ marginTop: 6 }}>
            {rowCount > rows.length ? `First ${rows.length} of ${rowCount} rows. ` : ''}
            {q.ordered ? 'The row order counts.' : 'Any row order is fine.'} Column names are up to you; their order is not.
          </div>

          <div className="pr-section-label">Tables: {dataset.label}</div>
          <SchemaBrowser tables={dataset.tables} />

          <div className="pr-section-label">Commonly asked at</div>
          <CompanyChips companies={q.companies} max={10} />

          <div className="pr-section-label">Hint</div>
          {showHint && <div className="pr-hintbox">{q.hint}</div>}
          <Space wrap style={{ marginTop: showHint ? 10 : 0 }}>
            {!showHint && (
              <Button icon={<BulbOutlined />} onClick={() => { setShowHint(true); update(q.id, { hints: 1 }); }}>
                Show a hint
              </Button>
            )}
            <Button icon={<ReadOutlined />} aria-expanded={showGuide} onClick={() => { if (!showGuide) update(q.id, { solutionOpened: true }); setShowGuide(!showGuide); }}>
              {showGuide ? 'Hide the full walkthrough' : 'Show the full walkthrough'}
            </Button>
          </Space>
          {showGuide && <SqlWalkthrough topicId={topic.id} questionId={q.id} />}

          <div className="pr-section-label">Still stuck?</div>
          <Space wrap>
            <Button icon={<BookOutlined />} onClick={() => setSheetOpen(true)}>
              Open the cheatsheet
            </Button>
            <Button icon={<EyeOutlined />} disabled={solution !== null} onClick={showSolution}>
              Show the solution
            </Button>
          </Space>
          {solution !== null && <pre className="pr-code">{solution}</pre>}

          <div className="pr-section-label">Your notes</div>
          <Input.TextArea
            value={notes}
            autoSize={{ minRows: 2, maxRows: 10 }}
            placeholder="What tripped you up, another way to write it..."
            onChange={(e) => setNotes(e.target.value)}
            onBlur={() => update(q.id, { notes })}
          />
        </section>

        <section className="pr-panel">
          <div className="pr-editor-bar">
            <Space wrap>
              <Tooltip title="Time spent on this question (all visits)">
                <span className="pr-timer">{fmtClock((rec?.seconds ?? 0) + unsavedSeconds)}</span>
              </Tooltip>
              <DialectHelp />
            </Space>
            <Segmented<Status>
              value={rec?.status ?? 'todo'}
              onChange={(status) => update(q.id, { status })}
              options={[
                { value: 'todo', label: 'To do' },
                { value: 'attempted', label: 'Attempted' },
                { value: 'solved', label: 'Solved' },
              ]}
            />
          </div>

          <SqlEditor value={sql} onChange={onSql} onRun={doRun} running={busy === 'run'} tables={dataset.tables} height="280px">
            <Button type="primary" icon={<CheckOutlined />} loading={busy === 'check'} disabled={!sql.trim()} onClick={doCheck}>
              Submit
            </Button>
            <Button
              type="text"
              icon={<ConsoleSqlOutlined />}
              onClick={() => navigate(`${BASE}/playground`, { state: { dataset: q.dataset, sql } })}
            >
              Open in playground
            </Button>
          </SqlEditor>

          <div style={{ margin: '16px 0' }}>
            {verdict && <Verdict result={verdict} />}
            {run && <RunOutput result={run.result} line={run.line} />}
            {!verdict && !run && <span className="sq-muted">Run your query to see its result here, then submit it.</span>}
          </div>

          <div className="pr-nav-row">
            <Button disabled={!prev} icon={<LeftOutlined />} onClick={() => prev && go(prev.id)}>
              Previous
            </Button>
            <Button type={rec?.status === 'solved' ? 'primary' : 'default'} disabled={!next} onClick={() => next && go(next.id)}>
              Next question <RightOutlined />
            </Button>
          </div>
        </section>
      </div>

      <Drawer
        title={`${topic.label} cheatsheet`}
        width={Math.min(760, window.innerWidth - 24)}
        open={sheetOpen}
        onClose={() => setSheetOpen(false)}
      >
        <div className="pr-root">
          <CheatsheetView topicId={topic.id} sheet={topic.cheatsheet} />
        </div>
      </Drawer>
    </div>
  );
};

export default SqlQuestionPage;
