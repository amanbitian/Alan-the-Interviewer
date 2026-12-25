/**
 * One question: the statement on the left, a scratchpad editor on the right.
 *
 * The code runs nowhere: it is a place to write and keep your solution. You
 * mark the question To do / Attempted / Solved yourself. Code, notes, status
 * and time spent are saved in the profile.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, App as AntApp, Button, Drawer, Input, Segmented, Select, Skeleton, Space, Tooltip } from 'antd';
import {
  BookOutlined,
  BulbOutlined,
  LeftOutlined,
  ReadOutlined,
  RightOutlined,
  StarFilled,
  StarOutlined,
} from '@ant-design/icons';
import CodeMirror, { EditorView } from '@uiw/react-codemirror';
import { python } from '@codemirror/lang-python';
import { javascript } from '@codemirror/lang-javascript';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import { useThemeMode } from '@/theme';
import { Walkthrough } from './Walkthrough';
import { CheatsheetView } from './CheatsheetView';
import { CompanyChips, DifficultyPill, ListTags } from './components';
import { fmtClock, useDeferredSave, usePracticeProgress, useQuestionTimer } from './progress';
import { TOPIC_BY_ID, loadTopic } from './registry';
import type { PracticeQuestion, PracticeTopic, Status } from './types';

type Lang = 'python' | 'javascript';

function starter(q: PracticeQuestion, lang: Lang): string {
  const name = q.title.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '') || 'solve';
  return lang === 'python'
    ? `# ${q.title}\n\ndef ${name}():\n    pass\n`
    : `// ${q.title}\n\nfunction ${name.replace(/_([a-z0-9])/g, (_, c: string) => c.toUpperCase())}() {\n\n}\n`;
}

export const PracticeQuestionPage: React.FC = () => {
  const { topicId = '', questionId = '' } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const { message } = AntApp.useApp();
  const { mode } = useThemeMode();
  const { map, update, addSeconds } = usePracticeProgress();
  const [topic, setTopic] = useState<PracticeTopic | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [showHint, setShowHint] = useState(false);
  const [showGuide, setShowGuide] = useState(false);
  const [lang, setLang] = useState<Lang>('python');
  const [code, setCode] = useState('');
  const [notes, setNotes] = useState('');

  const meta = TOPIC_BY_ID[topicId];
  const back = (location.state as { from?: string } | null)?.from ?? `/practice/${topicId}?tab=questions`;

  useEffect(() => {
    setTopic(null);
    setError(null);
    if (!meta) return;
    let live = true;
    loadTopic(topicId)
      .then((t) => live && setTopic(t))
      .catch((e: unknown) => live && setError(e instanceof Error ? e.message : String(e)));
    return () => {
      live = false;
    };
  }, [topicId, meta]);

  const index = topic ? topic.questions.findIndex((x) => x.id === questionId) : -1;
  const q = index >= 0 && topic ? topic.questions[index] : null;
  const rec = q ? map[q.id] : undefined;

  // The newest progress, for saves that run after a delay.
  const latest = useRef({ map });
  latest.current = { map };

  // Load the saved draft and notes when the question changes.
  useEffect(() => {
    setShowHint(false);
    setShowGuide(false);
    if (!q) return;
    const saved = latest.current.map[q.id];
    const l = (saved?.language as Lang | undefined) ?? 'python';
    setLang(l);
    setCode(saved?.code?.[l] ?? starter(q, l));
    setNotes(saved?.notes ?? '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q?.id]);

  const elapsed = useQuestionTimer(q?.id, addSeconds);
  const { defer, flush } = useDeferredSave(q?.id);

  const onCode = useCallback(
    (value: string) => {
      setCode(value);
      if (!q) return;
      defer(() => {
        const cur = latest.current.map[q.id];
        const patch: Parameters<typeof update>[1] = {
          code: { ...(cur?.code ?? {}), [lang]: value },
          language: lang,
        };
        if (!cur || cur.status === 'todo') patch.status = 'attempted';
        update(q.id, patch);
      });
    },
    [q, lang, update, defer]
  );

  const switchLang = (next: Lang) => {
    if (!q) return;
    flush();
    const cur = latest.current.map[q.id];
    // Keep what is in the editor for the language we are leaving.
    update(q.id, { code: { ...(cur?.code ?? {}), [lang]: code }, language: next });
    setLang(next);
    setCode(cur?.code?.[next] ?? starter(q, next));
  };

  const setStatus = (s: Status) => {
    if (!q) return;
    update(q.id, { status: s });
    if (s === 'solved') void message.success('Marked as solved. Nice work.');
  };

  const extensions = useMemo(
    () => [lang === 'python' ? python() : javascript(), EditorView.lineWrapping],
    [lang]
  );

  if (!meta) {
    return (
      <div className="pr-root">
        <Alert type="warning" showIcon message="Unknown topic" description={<Link to="/practice">Back to Coding practice</Link>} />
      </div>
    );
  }
  if (error) {
    return (
      <div className="pr-root">
        <Alert type="error" showIcon message="Could not load this question" description={error} />
      </div>
    );
  }
  if (!topic) {
    return (
      <div className="pr-root">
        <Skeleton active paragraph={{ rows: 10 }} />
      </div>
    );
  }
  if (!q) {
    return (
      <div className="pr-root">
        <Alert
          type="warning"
          showIcon
          message="Question not found"
          description={<Link to={`/practice/${topicId}?tab=questions`}>Back to {meta.label}</Link>}
        />
      </div>
    );
  }

  const prev = topic.questions[index - 1];
  const nextQ = topic.questions[index + 1];
  const go = (x: PracticeQuestion) => navigate(`/practice/${x.topicId}/${x.id}`, { state: { from: back } });
  const totalSeconds = (rec?.seconds ?? 0) + elapsed;

  return (
    <div className="pr-root" style={{ ['--pr-accent' as string]: meta.color }}>
      <div className="pr-crumbs">
        <button type="button" onClick={() => navigate(back)}>
          <LeftOutlined /> {meta.label}
        </button>
        <span>/</span>
        <span>
          Question {index + 1} of {topic.questions.length}
        </span>
      </div>

      <div className="pr-solve-grid">
        <section className="pr-panel">
          <div className="pr-meta-row" style={{ justifyContent: 'space-between' }}>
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
            <ListTags lists={q.lists} />
            <span className="pr-tag">{meta.label}</span>
            {q.tags.map((t) => (
              <span key={t} className="pr-tag">{t}</span>
            ))}
            <span className="pr-q-time">About {q.minutes} min</span>
          </div>

          <p className="pr-statement">{q.statement}</p>

          <div className="pr-section-label">Commonly asked at</div>
          <CompanyChips companies={q.companies} max={10} />

          {(q.hint || q.guide) && (
            <>
              <div className="pr-section-label">Hint</div>
              {showHint && <div className="pr-hintbox">{q.hint}</div>}
              <Space wrap style={{ marginTop: showHint ? 10 : 0 }}>
                {q.hint && !showHint && (
                  <Button icon={<BulbOutlined />} onClick={() => { setShowHint(true); update(q.id, { hints: 1 }); }}>
                    Show a hint
                  </Button>
                )}
                {q.guide && (
                  <Button icon={<ReadOutlined />} aria-expanded={showGuide} onClick={() => { if (!showGuide) update(q.id, { solutionOpened: true }); setShowGuide(!showGuide); }}>
                    {showGuide ? 'Hide the full walkthrough' : 'Show the full walkthrough'}
                  </Button>
                )}
              </Space>
              {q.guide && showGuide && <Walkthrough guide={q.guide} />}
            </>
          )}

          <div className="pr-section-label">Stuck on the approach?</div>
          <Button className="pr-wrap-btn" type="primary" ghost icon={<BookOutlined />} onClick={() => setSheetOpen(true)}>
            Open the {meta.label} cheatsheet
          </Button>

          <div className="pr-section-label">Your notes</div>
          <Input.TextArea
            value={notes}
            autoSize={{ minRows: 3, maxRows: 10 }}
            placeholder="Approach, complexity, what tripped you up..."
            onChange={(e) => setNotes(e.target.value)}
            onBlur={() => update(q.id, { notes })}
          />
        </section>

        <section className="pr-panel">
          <div className="pr-editor-bar">
            <Space wrap>
              <Select<Lang>
                value={lang}
                onChange={switchLang}
                style={{ width: 140 }}
                options={[
                  { value: 'python', label: 'Python' },
                  { value: 'javascript', label: 'JavaScript' },
                ]}
                aria-label="Language"
              />
              <Tooltip title="Time spent on this question (all visits)">
                <span className="pr-timer">{fmtClock(totalSeconds)}</span>
              </Tooltip>
            </Space>
            <Segmented<Status>
              value={rec?.status ?? 'todo'}
              onChange={setStatus}
              options={[
                { value: 'todo', label: 'To do' },
                { value: 'attempted', label: 'Attempted' },
                { value: 'solved', label: 'Solved' },
              ]}
            />
          </div>

          <div className="pr-editor-wrap">
            <CodeMirror
              value={code}
              height="460px"
              theme={mode === 'dark' ? 'dark' : 'light'}
              extensions={extensions}
              onChange={onCode}
              basicSetup={{ tabSize: 4, autocompletion: false }}
              aria-label="Code editor"
            />
          </div>
          <div className="pr-section-label" style={{ textTransform: 'none', letterSpacing: 0, fontWeight: 400 }}>
            This is a scratchpad: the code is saved but not executed. Mark the question solved when you
            are happy with your solution.
          </div>

          <div className="pr-nav-row" style={{ marginTop: 12 }}>
            <Button disabled={!prev} icon={<LeftOutlined />} onClick={() => prev && go(prev)}>
              Previous
            </Button>
            <Button type="primary" disabled={!nextQ} onClick={() => nextQ && go(nextQ)}>
              Next question <RightOutlined />
            </Button>
          </div>
        </section>
      </div>

      <Drawer
        title={`${meta.label} cheatsheet`}
        placement="right"
        width={Math.min(760, window.innerWidth - 24)}
        open={sheetOpen}
        onClose={() => setSheetOpen(false)}
      >
        <CheatsheetView topicId={topic.id} sheet={topic.cheatsheet} />
      </Drawer>
    </div>
  );
};

export default PracticeQuestionPage;
