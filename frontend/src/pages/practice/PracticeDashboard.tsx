/** A practice section's dashboard: progress, topics and the full question explorer. */
import React, { useMemo, useRef, useState } from 'react';
import { Button, Popconfirm, Skeleton } from 'antd';
import { FireFilled, ReloadOutlined, RightOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { Bar, ProgressRing } from './components';
import { QuestionExplorer } from './QuestionExplorer';
import { solveStreak, usePracticeProgress } from './progress';
import type { Difficulty, PracticeTopic, TopicMeta } from './types';

const DIFFS: { d: Difficulty; color: string }[] = [
  { d: 'Easy', color: '#12b886' },
  { d: 'Medium', color: '#f59f00' },
  { d: 'Hard', color: '#f03e3e' },
];

export const PracticeDashboard: React.FC<{
  title: string;
  intro: string;
  /** Route prefix of the section, e.g. `/practice`. */
  basePath: string;
  /** Shown at once; the questions follow when `topics` has loaded. */
  metas: TopicMeta[];
  topics: PracticeTopic[] | null;
  /** More buttons in the header. */
  actions?: React.ReactNode;
  /** A button that filters the question list by this tag. */
  shortcut?: { label: string; tag: string };
}> = ({ title, intro, basePath, metas, topics, actions, shortcut }) => {
  const navigate = useNavigate();
  const { map, reset } = usePracticeProgress();
  const list = useRef<HTMLElement>(null);
  const [picked, setPicked] = useState(0);

  const all = useMemo(() => (topics ?? []).flatMap((t) => t.questions), [topics]);
  const labels = useMemo(() => Object.fromEntries(metas.map((t) => [t.id, t.label])), [metas]);

  const stats = useMemo(() => {
    const solved = all.filter((q) => map[q.id]?.status === 'solved');
    const attempted = all.filter((q) => map[q.id]?.status === 'attempted');
    const byDiff = Object.fromEntries(
      DIFFS.map(({ d }) => [
        d,
        { total: all.filter((q) => q.difficulty === d).length, solved: solved.filter((q) => q.difficulty === d).length },
      ])
    ) as Record<Difficulty, { total: number; solved: number }>;
    const seconds = all.reduce((n, q) => n + (map[q.id]?.seconds ?? 0), 0);
    return { solved: solved.length, attempted: attempted.length, total: all.length, byDiff, seconds };
  }, [all, map]);

  const next = useMemo(() => {
    // Resume something in progress first, otherwise the first unsolved question in topic order.
    return all.find((q) => map[q.id]?.status === 'attempted') ?? all.find((q) => (map[q.id]?.status ?? 'todo') === 'todo');
  }, [all, map]);

  const streak = solveStreak(all.flatMap((q) => map[q.id] ?? []));
  const hours = Math.floor(stats.seconds / 3600);
  const mins = Math.floor((stats.seconds % 3600) / 60);

  return (
    <div className="pr-root">
      <section className="pr-hero">
        <div>
          <h1>{title}</h1>
          <p>{intro}</p>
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
              onClick={() => next && navigate(`${basePath}/${next.topicId}/${next.id}`)}
              style={{ fontWeight: 600 }}
            >
              {stats.attempted ? 'Continue where you left off' : 'Start practising'} <RightOutlined />
            </Button>
            {shortcut && (
              <Button
                size="large"
                ghost
                disabled={!topics}
                onClick={() => {
                  setPicked((n) => n + 1);
                  list.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                }}
              >
                {shortcut.label}
              </Button>
            )}
            {actions}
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
          {metas.map((meta) => {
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
                onClick={() => navigate(`${basePath}/${meta.id}`)}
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

      <section ref={list} style={{ scrollMarginTop: 72 }}>
        <h2 className="pr-h2">
          All questions <small>{all.length} questions</small>
        </h2>
        {topics ? (
          <QuestionExplorer
            key={picked}
            initialTag={picked ? shortcut?.tag : undefined}
            questions={all}
            progress={map}
            topicLabels={labels}
            from={basePath}
            basePath={basePath}
          />
        ) : (
          <Skeleton active paragraph={{ rows: 8 }} />
        )}
      </section>

      <div style={{ textAlign: 'right' }}>
        <Popconfirm
          title="Reset your progress in this section?"
          description="Solved marks, notes and saved code in this browser will be cleared."
          okText="Reset"
          okButtonProps={{ danger: true }}
          onConfirm={() => reset(all.map((q) => q.id))}
        >
          <Button type="text" size="small" icon={<ReloadOutlined />}>
            Reset progress
          </Button>
        </Popconfirm>
      </div>
    </div>
  );
};
