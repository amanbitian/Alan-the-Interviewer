/** Coding practice dashboard: progress, topics and the full question explorer. */
import React, { useEffect, useMemo, useState } from 'react';
import { Button, Popconfirm, Skeleton } from 'antd';
import { FireFilled, ReloadOutlined, RightOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { Bar, ProgressRing } from './components';
import { QuestionExplorer } from './QuestionExplorer';
import { solveStreak, usePracticeProgress } from './progress';
import { TOPICS, loadAllTopics } from './registry';
import type { Difficulty, PracticeTopic } from './types';

const DIFFS: { d: Difficulty; color: string }[] = [
  { d: 'Easy', color: '#12b886' },
  { d: 'Medium', color: '#f59f00' },
  { d: 'Hard', color: '#f03e3e' },
];

export const PracticePage: React.FC = () => {
  const navigate = useNavigate();
  const { map, reset } = usePracticeProgress();
  const [topics, setTopics] = useState<PracticeTopic[] | null>(null);

  useEffect(() => {
    let live = true;
    void loadAllTopics().then((t) => live && setTopics(t));
    return () => {
      live = false;
    };
  }, []);

  const all = useMemo(() => (topics ?? []).flatMap((t) => t.questions), [topics]);
  const labels = useMemo(() => Object.fromEntries(TOPICS.map((t) => [t.id, t.label])), []);

  const stats = useMemo(() => {
    const solved = all.filter((q) => map[q.id]?.status === 'solved');
    const attempted = all.filter((q) => map[q.id]?.status === 'attempted');
    const byDiff = Object.fromEntries(
      DIFFS.map(({ d }) => [
        d,
        { total: all.filter((q) => q.difficulty === d).length, solved: solved.filter((q) => q.difficulty === d).length },
      ])
    ) as Record<Difficulty, { total: number; solved: number }>;
    const seconds = Object.values(map).reduce((n, r) => n + (r.seconds ?? 0), 0);
    return { solved: solved.length, attempted: attempted.length, total: all.length, byDiff, seconds };
  }, [all, map]);

  const next = useMemo(() => {
    // Resume something in progress first, otherwise the first unsolved question in topic order.
    return all.find((q) => map[q.id]?.status === 'attempted') ?? all.find((q) => (map[q.id]?.status ?? 'todo') === 'todo');
  }, [all, map]);

  const streak = solveStreak(map);
  const hours = Math.floor(stats.seconds / 3600);
  const mins = Math.floor((stats.seconds % 3600) / 60);

  return (
    <div className="pr-root">
      <section className="pr-hero">
        <div>
          <h1>Coding practice</h1>
          <p>
            {TOPICS.length} topics, hand-picked interview questions with difficulty and company tags. Open a topic to read
            its cheatsheet first, then solve the questions in a suggested order.
          </p>
          <div className="pr-hero-stats">
            <div className="pr-chip-stat"><b>{stats.solved}</b>solved</div>
            <div className="pr-chip-stat"><b>{stats.attempted}</b>in progress</div>
            <div className="pr-chip-stat">
              <b><FireFilled /> {streak}</b>day streak
            </div>
            <div className="pr-chip-stat"><b>{hours ? `${hours}h ${mins}m` : `${mins}m`}</b>practised</div>
          </div>
          <div className="pr-hero-actions">
            <Button
              size="large"
              disabled={!next}
              onClick={() => next && navigate(`/practice/${next.topicId}/${next.id}`)}
              style={{ fontWeight: 600 }}
            >
              {stats.attempted ? 'Continue where you left off' : 'Start practising'} <RightOutlined />
            </Button>
          </div>
        </div>
        <div className="pr-hero-ring">
          <ProgressRing value={stats.total ? stats.solved / stats.total : 0} color="#fff">
            <div>
              <b>{stats.solved}</b>
              <span>of {stats.total}</span>
            </div>
          </ProgressRing>
          <div className="pr-diff-list">
            {DIFFS.map(({ d, color }) => (
              <div key={d} className="pr-diff-row">
                <span>{d}</span>
                <Bar value={stats.byDiff[d]?.solved ?? 0} total={stats.byDiff[d]?.total ?? 0} color={color} />
                <span>{stats.byDiff[d]?.solved ?? 0}/{stats.byDiff[d]?.total ?? 0}</span>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section>
        <h2 className="pr-h2">
          Topics <small>Each topic opens with a cheatsheet</small>
        </h2>
        <div className="pr-topic-grid">
          {TOPICS.map((meta) => {
            const t = topics?.find((x) => x.id === meta.id);
            const qs = t?.questions ?? [];
            const solved = qs.filter((q) => map[q.id]?.status === 'solved').length;
            const count = (d: Difficulty) => qs.filter((q) => q.difficulty === d).length;
            return (
              <button
                key={meta.id}
                type="button"
                className="pr-topic-card"
                style={{ ['--pr-accent' as string]: meta.color }}
                onClick={() => navigate(`/practice/${meta.id}`)}
              >
                <div className="pr-topic-title">{meta.label}</div>
                <div className="pr-topic-blurb">{meta.blurb}</div>
                <div className="pr-topic-foot">
                  {t ? (
                    <>
                      <div className="pr-topic-meta">
                        <span>{solved} / {qs.length} solved</span>
                        <span className="pr-dots">
                          <span className="pr-dot pr-easy">{count('Easy')}</span>
                          <span className="pr-dot pr-medium">{count('Medium')}</span>
                          <span className="pr-dot pr-hard">{count('Hard')}</span>
                        </span>
                      </div>
                      <Bar value={solved} total={qs.length} color={meta.color} />
                    </>
                  ) : (
                    <Skeleton active paragraph={false} title={{ width: '70%' }} />
                  )}
                </div>
              </button>
            );
          })}
        </div>
      </section>

      <section>
        <h2 className="pr-h2">
          All questions <small>{all.length} questions</small>
        </h2>
        {topics ? (
          <QuestionExplorer questions={all} progress={map} topicLabels={labels} from="/practice" />
        ) : (
          <Skeleton active paragraph={{ rows: 8 }} />
        )}
      </section>

      <div style={{ textAlign: 'right' }}>
        <Popconfirm
          title="Reset all practice progress?"
          description="Solved marks, notes and saved code in this browser will be cleared."
          okText="Reset"
          okButtonProps={{ danger: true }}
          onConfirm={reset}
        >
          <Button type="text" size="small" icon={<ReloadOutlined />}>
            Reset progress
          </Button>
        </Popconfirm>
      </div>
    </div>
  );
};

export default PracticePage;
