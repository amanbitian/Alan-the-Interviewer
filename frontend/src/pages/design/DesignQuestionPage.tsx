/**
 * One system design or LLM question. There is no code to run: write or say an
 * answer, open the model answer, and judge for yourself what was missing.
 */
import React, { useRef, useState } from 'react';
import { Alert, Button, Checkbox, Drawer, Input, Popconfirm, Segmented, Skeleton, Space, Tooltip } from 'antd';
import { AudioOutlined, BookOutlined, BulbOutlined, EyeOutlined, LeftOutlined, RightOutlined, StarFilled, StarOutlined } from '@ant-design/icons';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import { api, ApiError, errorMessage, setAuth } from '@/api/client';
import { ensureCandidate } from '@/pages/local/practiceCandidate';
import { CheatsheetView } from '@/pages/practice/CheatsheetView';
import { CompanyChips, DifficultyPill } from '@/pages/practice/components';
import { GuideDiagram } from '@/pages/practice/GuideDiagram';
import { Label, Rich, Table } from '@/pages/practice/guideParts';
import { BlockView } from '@/pages/practice/Lesson';
import { fmtClock, useDeferredSave, usePracticeProgress, useQuestionTimer } from '@/pages/practice/progress';
import type { Status } from '@/pages/practice/types';
import { BASE, useDesignTopics, type DesignQuestion, type DesignTopic } from './content';
import { Gate } from './Gate';

export const DesignQuestionPage: React.FC = () => {
  const { topicId, questionId } = useParams();
  const { topics, error } = useDesignTopics();
  if (error) return <Alert type="error" showIcon message="Could not load this question" description={error} />;
  if (!topics) return <Skeleton active paragraph={{ rows: 10 }} />;
  const topic = topics.find((t) => t.id === topicId);
  const index = topic?.questions.findIndex((q) => q.id === questionId) ?? -1;
  if (!topic || index < 0) {
    return <Alert type="warning" showIcon message="Question not found" description={<Link to={BASE}>Back to system design & LLM practice</Link>} />;
  }
  return (
    <Gate>
      <Answer key={questionId} topic={topic} index={index} />
    </Gate>
  );
};

const ModelAnswer: React.FC<{ q: DesignQuestion }> = ({ q }) => {
  const [had, setHad] = useState<number[]>([]);
  return (
    <div className="gd-theme" style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: 12 }}>
      <Label>What a good answer contains: tick what you had</Label>
      <Checkbox.Group value={had} onChange={(v) => setHad(v as number[])} style={{ display: 'grid', gap: 8 }}>
        {q.points.map((p, i) => (
          <Checkbox key={p} value={i}><Rich text={p} /></Checkbox>
        ))}
      </Checkbox.Group>
      <span className="gd-text gd-muted">You had {had.length} of {q.points.length}</span>
      {q.show.map((s, i) => (s.t === 'diagram' ? <GuideDiagram key={i} d={s.d} /> : <Table key={i} table={s} />))}
      {q.clear && (
        <>
          <Label>1. Ask these questions first</Label>
          <Table table={{ head: ['You ask', 'A likely answer'], rows: q.clear }} />
        </>
      )}
      {q.nums && (
        <>
          <Label>2. Do the numbers</Label>
          <Table table={{ head: ['What', 'Calculation', 'Result'], rows: q.nums.map((n) => [n.label, n.calc, n.value]) }} />
        </>
      )}
      {q.steps && <Label>3. The design, step by step</Label>}
      {q.steps?.map((s) => (
        <section key={s.title} className="gd-section">
          <h3><Rich text={s.title.replace(/^\d+\. /, '')} /></h3>
          {s.blocks.map((b, i) => <BlockView key={i} b={b} />)}
        </section>
      ))}
      {q.real && (
        <div className="gd-like">
          <b>In real life</b>
          <span><Rich text={q.real.text} /></span>
          <a href={q.real.url} target="_blank" rel="noopener noreferrer">{q.real.title}</a>
        </div>
      )}
      <Label>Say it in half a minute</Label>
      <p className="gd-text"><Rich text={q.say} /></p>
      <div className="gd-note gd-note-warn"><b>Watch out</b> <Rich text={q.watch} /></div>
      {q.next && <div className="gd-note gd-note-tip"><b>They may ask next</b> <Rich text={q.next} /></div>}
      {q.qa && (
        <>
          <Label>They may ask next: think first, then open the answer</Label>
          {q.qa.map(([ask, answer]) => (
            <details key={ask} className="gd-note gd-note-tip">
              <summary style={{ cursor: 'pointer', fontWeight: 600 }}><Rich text={ask} /></summary>
              <p className="gd-text" style={{ marginTop: 6 }}><Rich text={answer} /></p>
            </details>
          ))}
        </>
      )}
    </div>
  );
};

/** A spoken interview with Buddy about this question. */
const InterviewButton: React.FC<{ questionId: string }> = ({ questionId }) => {
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const start = async () => {
    setBusy(true);
    setError(undefined);
    try {
      await ensureCandidate();
      const { sessionId } = await api.createDesignInterview({ questionId, launchId: crypto.randomUUID(), consentSigned: true });
      navigate(`/interview/mock/${sessionId}`);
    } catch (e) {
      const expired = e instanceof ApiError && e.status === 401;
      if (expired) setAuth(null, 'candidate');
      setError(expired ? 'Your session has expired. Try again or sign in.' : errorMessage(e));
      setBusy(false);
    }
  };
  return (
    <>
      <Popconfirm
        title="Practise this question with Buddy?"
        description="You talk, Buddy asks. Your voice is recorded and written down on this computer to score your answers."
        okText="I agree, start"
        overlayStyle={{ maxWidth: 340 }}
        onConfirm={() => void start()}
      >
        <Button type="primary" icon={<AudioOutlined />} loading={busy}>Interview with Buddy</Button>
      </Popconfirm>
      {error && <Alert type="error" showIcon message={error} />}
    </>
  );
};

const Answer: React.FC<{ topic: DesignTopic; index: number }> = ({ topic, index }) => {
  const q = topic.questions[index];
  const navigate = useNavigate();
  const location = useLocation();
  const { map, update, addSeconds } = usePracticeProgress();
  const rec = map[q.id];
  const [text, setText] = useState(rec?.notes ?? '');
  const [showHint, setShowHint] = useState(false);
  const [showAnswer, setShowAnswer] = useState(false);
  const [sheetOpen, setSheetOpen] = useState(false);
  const unsaved = useQuestionTimer(q.id, addSeconds);
  const { defer } = useDeferredSave(q.id);

  // The newest record, for a save that runs after a delay.
  const latest = useRef(rec);
  latest.current = rec;
  const started = () => ((latest.current?.status ?? 'todo') === 'todo' ? { status: 'attempted' as Status } : {});

  const from = (location.state as { from?: string } | null)?.from;
  const go = (i: number) => navigate(`${BASE}/${topic.id}/${topic.questions[i].id}`, { state: { from } });

  return (
    <div className="pr-root" style={{ ['--pr-accent' as string]: topic.color }}>
      <div className="pr-crumbs">
        <button type="button" onClick={() => navigate(from ?? `${BASE}/${topic.id}?tab=questions`)}>
          <LeftOutlined /> {topic.label}
        </button>
        <span>/</span>
        <span>Question {index + 1} of {topic.questions.length}</span>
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
            {q.tags.map((t) => <span key={t} className="pr-tag">{t}</span>)}
            <span className="pr-q-time">About {q.minutes} min</span>
          </div>

          {(q.companies.length > 0 || q.asked) && (
            <div className="pr-meta-row">
              <CompanyChips companies={q.companies} max={10} />
              <Tooltip title="From public question lists and reports by candidates, not from the companies themselves. Nobody outside knows exact numbers.">
                <span className="pr-q-time">{q.asked ? `In ${q.asked} of 11 public question lists` : 'Reported by candidates'}</span>
              </Tooltip>
            </div>
          )}

          <p className="pr-statement">{q.statement}</p>

          <div className="pr-section-label">Hint</div>
          {showHint && <div className="pr-hintbox" style={{ marginBottom: 10 }}>{q.hint}</div>}
          <Space wrap>
            <InterviewButton questionId={q.id} />
            {!showHint && <Button icon={<BulbOutlined />} onClick={() => setShowHint(true)}>Show a hint</Button>}
            <Button icon={<BookOutlined />} onClick={() => setSheetOpen(true)}>Open the lesson</Button>
          </Space>

          <div className="pr-section-label">Your answer</div>
          <Input.TextArea
            value={text}
            aria-label="Your answer"
            autoSize={{ minRows: 8, maxRows: 24 }}
            placeholder="Write a few key points, or say your answer out loud first. It is saved in this browser."
            onChange={(e) => {
              const notes = e.target.value;
              setText(notes);
              defer(() => update(q.id, { notes, ...started() }));
            }}
          />
        </section>

        <section className="pr-panel">
          <div className="pr-editor-bar">
            <Tooltip title="Time spent on this question (all visits)">
              <span className="pr-timer">{fmtClock((rec?.seconds ?? 0) + unsaved)}</span>
            </Tooltip>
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

          {showAnswer ? (
            <ModelAnswer q={q} />
          ) : (
            <div className="pr-empty">
              <p className="pr-statement">Try it yourself first. Then compare your answer with this one.</p>
              <Button type="primary" icon={<EyeOutlined />} onClick={() => { setShowAnswer(true); update(q.id, started()); }}>
                Show the model answer
              </Button>
            </div>
          )}

          <div className="pr-nav-row" style={{ marginTop: 16 }}>
            <Button disabled={index === 0} icon={<LeftOutlined />} onClick={() => go(index - 1)}>Previous</Button>
            <Button
              type={rec?.status === 'solved' ? 'primary' : 'default'}
              disabled={index === topic.questions.length - 1}
              onClick={() => go(index + 1)}
            >
              Next question <RightOutlined />
            </Button>
          </div>
        </section>
      </div>

      <Drawer title={`${topic.label}: lesson`} width={Math.min(760, window.innerWidth - 24)} open={sheetOpen} onClose={() => setSheetOpen(false)}>
        <div className="pr-root">
          <CheatsheetView topicId={topic.id} />
        </div>
      </Drawer>
    </div>
  );
};

export default DesignQuestionPage;
