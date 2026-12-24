/**
 * Searchable, filterable question list shared by the dashboard (all topics)
 * and a topic page (one topic).
 */
import React, { useMemo, useState } from 'react';
import { Button, Empty, Input, Pagination, Select } from 'antd';
import { RightOutlined, SearchOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { CompanyChips, DifficultyPill, ListTags, StatusIcon } from './components';
import { STUDY_LISTS } from './lists';
import type { ProgressMap } from './progress';
import type { Difficulty, PracticeQuestion, Status, StudyList } from './types';

const ORDER: Record<Difficulty, number> = { Easy: 0, Medium: 1, Hard: 2 };
const PAGE = 25;

/**
 * A study list has each problem once, but the bank repeats some under several
 * topics. Keep the copy with the most progress, otherwise the first one.
 */
function oncePerProblem(questions: PracticeQuestion[], progress: ProgressMap): PracticeQuestion[] {
  const rank = (x: PracticeQuestion) => ({ todo: 0, attempted: 1, solved: 2 })[progress[x.id]?.status ?? 'todo'];
  const kept = new Map<string, PracticeQuestion>();
  questions.forEach((x) => {
    const seen = kept.get(x.guide);
    if (!seen || rank(x) > rank(seen)) kept.set(x.guide, x);
  });
  return questions.filter((x) => kept.get(x.guide) === x);
}

type Sort = 'default' | 'asked' | 'easy' | 'hard' | 'time';

export const QuestionExplorer: React.FC<{
  questions: PracticeQuestion[];
  progress: ProgressMap;
  topicLabels: Record<string, string>;
  /** Hide the topic filter (used inside a single topic). */
  singleTopic?: boolean;
  /** Return path so the question page can link back to the right tab. */
  from?: string;
  /** Section the question pages live under. */
  basePath?: string;
  /** Technique filter to start with. */
  initialTag?: string;
}> = ({ questions, progress, topicLabels, singleTopic, from, basePath = '/practice', initialTag }) => {
  const navigate = useNavigate();
  const [q, setQ] = useState('');
  const [diff, setDiff] = useState<Difficulty[]>([]);
  const [status, setStatus] = useState<Status | 'bookmarked' | undefined>();
  const [topic, setTopic] = useState<string | undefined>();
  const [company, setCompany] = useState<string | undefined>();
  const [tag, setTag] = useState<string | undefined>(initialTag);
  const [list, setList] = useState<StudyList | undefined>();
  const [sort, setSort] = useState<Sort>(initialTag ? 'asked' : 'default');
  const [page, setPage] = useState(1);

  const companies = useMemo(() => [...new Set(questions.flatMap((x) => x.companies))].sort(), [questions]);
  const tags = useMemo(() => [...new Set(questions.flatMap((x) => x.tags))].sort(), [questions]);

  const hasAsked = useMemo(() => questions.some((x) => x.asked), [questions]);
  const hasLists = useMemo(() => questions.some((x) => x.lists), [questions]);
  const inList = useMemo(
    () => (list ? oncePerProblem(questions.filter((x) => x.lists?.includes(list)), progress) : questions),
    [questions, list, progress]
  );
  const listSolved = list ? inList.filter((x) => progress[x.id]?.status === 'solved').length : 0;

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    let out = inList.filter((x) => {
      if (needle && !(`${x.title} ${x.tags.join(' ')} ${x.companies.join(' ')} ${x.lists?.join(' ') ?? ''}`.toLowerCase().includes(needle))) return false;
      if (diff.length && !diff.includes(x.difficulty)) return false;
      if (topic && x.topicId !== topic) return false;
      if (company && !x.companies.includes(company)) return false;
      if (tag && !x.tags.includes(tag)) return false;
      const rec = progress[x.id];
      const st: Status = rec?.status ?? 'todo';
      if (status === 'bookmarked') return !!rec?.bookmarked;
      if (status && st !== status) return false;
      return true;
    });
    if (sort === 'asked') out = [...out].sort((a, b) => (b.asked ?? 0) - (a.asked ?? 0));
    if (sort === 'easy') out = [...out].sort((a, b) => ORDER[a.difficulty] - ORDER[b.difficulty]);
    if (sort === 'hard') out = [...out].sort((a, b) => ORDER[b.difficulty] - ORDER[a.difficulty]);
    if (sort === 'time') out = [...out].sort((a, b) => a.minutes - b.minutes);
    return out;
  }, [inList, q, diff, topic, company, tag, status, sort, progress]);

  const pageItems = filtered.slice((page - 1) * PAGE, page * PAGE);
  const reset = <T,>(set: (v: T) => void) => (v: T) => {
    set(v);
    setPage(1);
  };

  const open = (x: PracticeQuestion) => navigate(`${basePath}/${x.topicId}/${x.id}`, { state: { from } });
  const random = () => {
    const pool = filtered.filter((x) => (progress[x.id]?.status ?? 'todo') !== 'solved');
    const list = pool.length ? pool : filtered;
    if (list.length) open(list[Math.floor(Math.random() * list.length)]);
  };

  return (
    <div>
      <div className="pr-toolbar">
        <Input
          allowClear
          size="large"
          prefix={<SearchOutlined />}
          placeholder="Search by title, technique or company"
          value={q}
          onChange={(e) => reset(setQ)(e.target.value)}
        />
        {hasLists && (
          <Select<StudyList>
            allowClear
            size="large"
            style={{ minWidth: 140 }}
            placeholder="Study list"
            aria-label="Study list"
            value={list}
            onChange={reset(setList)}
            options={STUDY_LISTS.map((l) => ({ value: l, label: l }))}
          />
        )}
        <Select<Difficulty[]>
          mode="multiple"
          maxTagCount="responsive"
          size="large"
          style={{ minWidth: 150 }}
          placeholder="Difficulty"
          value={diff}
          onChange={reset(setDiff)}
          options={(['Easy', 'Medium', 'Hard'] as Difficulty[]).map((d) => ({ value: d, label: d }))}
        />
        <Select
          allowClear
          size="large"
          style={{ minWidth: 140 }}
          placeholder="Status"
          value={status}
          onChange={reset(setStatus as (v: string | undefined) => void)}
          options={[
            { value: 'todo', label: 'Not started' },
            { value: 'attempted', label: 'Attempted' },
            { value: 'solved', label: 'Solved' },
            { value: 'bookmarked', label: 'Bookmarked' },
          ]}
        />
        {!singleTopic && (
          <Select
            allowClear
            showSearch
            optionFilterProp="label"
            size="large"
            style={{ minWidth: 170 }}
            placeholder="Topic"
            value={topic}
            onChange={reset(setTopic)}
            options={Object.entries(topicLabels).map(([value, label]) => ({ value, label }))}
          />
        )}
        {companies.length > 0 && (
          <Select
            allowClear
            showSearch
            size="large"
            style={{ minWidth: 150 }}
            placeholder="Company"
            value={company}
            onChange={reset(setCompany)}
            options={companies.map((c) => ({ value: c, label: c }))}
          />
        )}
        <Select
          allowClear
          showSearch
          size="large"
          style={{ minWidth: 150 }}
          placeholder="Technique"
          value={tag}
          onChange={reset(setTag)}
          options={tags.map((c) => ({ value: c, label: c }))}
        />
        <Select<Sort>
          size="large"
          style={{ minWidth: 140 }}
          value={sort}
          onChange={reset(setSort)}
          options={[
            { value: 'default', label: 'Suggested order' },
            ...(hasAsked ? [{ value: 'asked' as const, label: 'Most asked first' }] : []),
            { value: 'easy', label: 'Easiest first' },
            { value: 'hard', label: 'Hardest first' },
            { value: 'time', label: 'Shortest first' },
          ]}
        />
        <Button size="large" type="primary" icon={<ThunderboltOutlined />} onClick={random} disabled={!filtered.length}>
          Pick random
        </Button>
      </div>

      {list && (
        <p className="pr-list-progress">
          <b>{list}</b>{singleTopic ? ' in this topic' : ''}: {listSolved} of {inList.length} solved. Each question has a full
          walkthrough in its hint section.
        </p>
      )}

      <div className="pr-list-card">
        <div className="pr-q-row pr-q-head" role="row">
          <span />
          <span>Title</span>
          <span className="pr-q-tags">Technique</span>
          <span className="pr-q-diffcell">Difficulty</span>
          <span className="pr-q-time">Time</span>
          <span className="pr-q-co">{companies.length > 0 && 'Asked at'}</span>
          <span />
        </div>
        {pageItems.length === 0 && (
          <div className="pr-empty">
            <Empty description="No questions match these filters" />
          </div>
        )}
        {pageItems.map((x) => (
          <div
            key={x.id}
            className="pr-q-row"
            role="button"
            tabIndex={0}
            onClick={() => open(x)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') open(x);
            }}
          >
            <StatusIcon status={progress[x.id]?.status ?? 'todo'} />
            <div className="pr-q-title">
              {x.title}
              {!singleTopic && <small>{topicLabels[x.topicId]}</small>}
              {x.lists && (
                <div className="pr-title-lists">
                  <ListTags lists={x.lists} />
                </div>
              )}
            </div>
            <div className="pr-q-tags">
              {x.tags.slice(0, 2).map((t) => (
                <span key={t} className="pr-tag">{t}</span>
              ))}
            </div>
            <div className="pr-q-diffcell">
              <DifficultyPill value={x.difficulty} />
            </div>
            <div className="pr-q-time">{x.minutes} min</div>
            <div className="pr-q-co">
              <CompanyChips companies={x.companies} />
            </div>
            <Button className="pr-solve" type="link" onClick={(e) => { e.stopPropagation(); open(x); }}>
              Solve <RightOutlined />
            </Button>
          </div>
        ))}
      </div>

      {filtered.length > PAGE && (
        <div style={{ display: 'flex', justifyContent: 'center', marginTop: 16 }}>
          <Pagination current={page} pageSize={PAGE} total={filtered.length} showSizeChanger={false} onChange={setPage} />
        </div>
      )}
    </div>
  );
};
