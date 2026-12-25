/** Admin: which questions Buddy has for each topic, how they were checked, and would you ask them? */
import React, { useState } from 'react';
import { App, AutoComplete, Button, Card, Empty, Input, Radio, Select, Skeleton, Space, Table, Tag, Tooltip, Typography } from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { friendly, questionApi, type CheckedQuestion, type CoverageRow, type Distance, type RatingSheet } from '@/api/coach';
import { DIFFICULTY_LABEL } from '@/pages/blueprint/setup';
import { AREAS } from './areas';
import { FAMILIES, familyLabel, STORY, Trouble } from './parts';

const { Title, Text } = Typography;
type Verdict = 'would_ask' | 'would_not_ask';
type Row = Record<string, unknown>;
/** Where a question stands (backend blueprint/banks/labels.json). */
const LABELS: Record<string, string> = {
  first: 'From before', checked: 'Checked', live: 'Approved', draft: 'Draft', retired: 'Retired',
};
const levelLabel = (v: string) => DIFFICULTY_LABEL[v as 'easy'] ?? v;

const isObject = (v: unknown): v is Row => Boolean(v) && typeof v === 'object' && !Array.isArray(v);
const words = (key: string) => key.replace(/([A-Z])/g, ' $1').replace(/[_-]/g, ' ').trim().toLowerCase();
const plain = (v: unknown): string => {
  if (v == null || v === '') return '–';
  if (typeof v === 'boolean') return v ? 'yes' : 'no';
  if (Array.isArray(v)) return v.map(plain).join(', ') || '–';
  if (isObject(v)) return Object.entries(v).map(([k, x]) => `${words(k)}: ${plain(x)}`).join(', ');
  return String(v);
};

/** How many questions Buddy may use, per topic and family, and what is missing for each job. */
const Coverage: React.FC = () => {
  const { data, error, refetch, isLoading } = useQuery(['question-check', 'coverage'], questionApi.coverage);
  const [role, setRole] = useState<string>();
  if (error) return <Trouble error={error} onRetry={() => void refetch()} />;
  if (isLoading) return <Skeleton active />;
  if (!data?.concepts?.length) return <Text type="secondary">No overview yet.</Text>;
  const count = (row: CoverageRow, family: string) =>
    Object.values(row.families?.[family] ?? {}).reduce((n, level) => n + (level?.usable ?? 0), 0);
  const missing = role ? data.gaps?.[role] ?? [] : [];
  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Space wrap>
        {Object.entries(data.total ?? {}).map(([label, n]) => <Tag key={label}>{LABELS[label] ?? words(label)}: {n}</Tag>)}
        <Select allowClear placeholder="What is missing for a job?" aria-label="Job" style={{ width: 240 }} value={role} onChange={setRole}
          options={Object.keys(data.gaps ?? {}).map((key) => ({ value: key, label: `${words(key)} (${data.gaps[key].length})` }))} />
      </Space>
      {(data.newTopics?.length ?? 0) > 0 && (
        <div>Topics that are not in the map yet: {data.newTopics?.map((t) => <Tag key={t.topic}>{t.topic}: {t.count}</Tag>)}</div>
      )}
      {role && (missing.length
        ? (
          <Table size="small" rowKey={(g) => `${g.concept}-${g.family}-${g.level}`} dataSource={missing} pagination={{ pageSize: 10, showSizeChanger: false }} columns={[
            { title: 'Topic', dataIndex: 'label' },
            { title: 'Family', dataIndex: 'family', render: (v: string) => familyLabel(v) },
            { title: 'Level', dataIndex: 'level', render: levelLabel },
            { title: 'Questions', dataIndex: 'count' },
          ]} />
        ) : <Text type="secondary">Nothing is missing for this job.</Text>)}
      {!role && (
        <Table size="small" rowKey="id" dataSource={data.concepts} pagination={{ pageSize: 15, showSizeChanger: false }} scroll={{ x: 560 }} columns={[
          { title: 'Topic', dataIndex: 'label' },
          ...[...FAMILIES, STORY].map((f) => ({
            title: f.label, width: 84, align: 'center' as const,
            sorter: (a: CoverageRow, b: CoverageRow) => count(a, f.key) - count(b, f.key),
            render: (_: unknown, r: CoverageRow) =>
              ((f.key === 'story') !== (r.area === 'people') ? '' : count(r, f.key) || <Text type="danger">0</Text>),
          })),
        ]} />
      )}
    </Space>
  );
};

const Details: React.FC<{ q: CheckedQuestion; busy: boolean; onReview: (verdict: Verdict, note: string) => void }> = ({ q, busy, onReview }) => {
  const [note, setNote] = useState('');
  const results = isObject(q.results) ? Object.entries(q.results) : [];
  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <div>
        <b>What a good answer contains</b>
        <ul style={{ margin: 0, paddingLeft: 18 }}>
          {(q.points ?? []).map((p, i) => (
            <li key={i}>{p.point} {p.core && <Tag bordered={false} color="blue">Core</Tag>}{p.probe && <div className="co-muted">Follow-up: {p.probe}</div>}</li>
          ))}
        </ul>
      </div>
      {q.why && q.why.length > 0 && <div><b>Why this label</b><div>{plain(q.why)}</div></div>}
      {results.length > 0 && (
        <div>
          <b>Test answers</b>
          <ul style={{ margin: 0, paddingLeft: 18 }}>{results.map(([k, v]) => <li key={k}>{words(k)}: {plain(v)}</li>)}</ul>
        </div>
      )}
      {Array.isArray(q.reviews) && q.reviews.length > 0 && (
        <div>
          <b>Reviews</b>
          <ul style={{ margin: 0, paddingLeft: 18 }}>
            {(q.reviews as Row[]).map((r, i) => <li key={i}>{VERDICT[String(r.verdict)] ?? plain(r.verdict)}{r.note ? `: ${plain(r.note)}` : ''}</li>)}
          </ul>
        </div>
      )}
      <Input aria-label="Note" placeholder="Why? (optional)" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
      <Space wrap>
        <Button type="primary" loading={busy} onClick={() => onReview('would_ask', note.trim())}>I would ask this</Button>
        <Button loading={busy} onClick={() => onReview('would_not_ask', note.trim())}>I would not ask this</Button>
        <Text type="secondary">Buddy stops using a question you would not ask.</Text>
      </Space>
    </Space>
  );
};

const VERDICT: Record<string, string> = { would_ask: 'Would ask', would_not_ask: 'Would not ask', bad: 'Reported as bad', other_way: 'A good answer left this point out. Is there another right way?' };

const apart = (d?: Distance) => (d?.answers
  ? `${(d.distance ?? 0).toFixed(1)} points apart on average, over ${d.answers} answers` : 'no scores to compare yet');

const RatingResult: React.FC<{ sheet: RatingSheet }> = ({ sheet }) => {
  const { result, items } = sheet;
  if (!result) return null;
  const names = Object.keys(result.buddy);
  const discuss = items.filter((item) => result.discuss.includes(item.id));
  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <div><b>{names.join(' and ')}:</b> {apart(result.people)}</div>
      {names.map((name) => <div key={name}><b>Buddy and {name}:</b> {apart(result.buddy[name])}</div>)}
      <Text type="secondary">Buddy scores well when it is about as close to each person as the two people are to each other.</Text>
      {discuss.length > 0 && (
        <div>
          <b>Talk about these. You are more than one point apart.</b>
          <ul style={{ margin: 0, paddingLeft: 18 }}>{discuss.map((item) => <li key={item.id}>{item.question}</li>)}</ul>
        </div>
      )}
    </Space>
  );
};

/** One answer at a time, without Buddy's score or the other person's. */
const RateAnswers: React.FC<{ sheet: RatingSheet; rater: string; onSaved: (sheet: RatingSheet) => void }> = ({ sheet, rater, onSaved }) => {
  const { message } = App.useApp();
  const { items } = sheet;
  const firstOpen = items.findIndex((item) => item.score == null);
  const [at, setAt] = useState(Math.max(0, firstOpen));
  const [score, setScore] = useState<number | null>(items[at]?.score ?? null);
  const [note, setNote] = useState('');
  const go = (next: number, from: RatingSheet = sheet) => { setAt(next); setScore(from.items[next]?.score ?? null); setNote(''); };
  const save = useMutation((v: { id: string; score: number; note: string }) => questionApi.rate(v.id, { rater, score: v.score, note: v.note }), {
    onSuccess: (next) => {
      onSaved(next);
      // The next open answer, from here on and then from the start.
      const open = next.items.map((item, i) => (item.score == null ? i : -1)).filter((i) => i >= 0);
      if (open.length) go(open.find((i) => i > at) ?? open[0], next);
    },
    onError: (e) => void message.error(friendly(e)),
  });
  const item = items[at];
  if (!item) return <Text type="secondary">There are no answers to score yet.</Text>;
  const done = items.filter((x) => x.score != null).length;
  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Text type="secondary">Answer {at + 1} of {items.length}. You have scored {done}.</Text>
      <div><b>Question</b><div>{item.question}</div></div>
      <div><b>Answer</b><div style={{ whiteSpace: 'pre-wrap' }}>{item.answer}</div></div>
      <div>
        <b>What a good answer contains</b>
        <ul style={{ margin: 0, paddingLeft: 18 }}>{item.points.map((p, i) => <li key={i}>{p}</li>)}</ul>
      </div>
      <div>
        <div style={{ marginBottom: 6 }}>Your score: 1 is wrong or empty, 5 is excellent.</div>
        <Radio.Group aria-label="Your score" optionType="button" buttonStyle="solid" value={score} disabled={save.isLoading}
          options={[1, 2, 3, 4, 5].map((n) => ({ value: n, label: String(n) }))} onChange={(e) => setScore(e.target.value)} />
      </div>
      <Input aria-label="Note" placeholder="Why? (optional)" maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
      <Space wrap>
        <Button type="primary" loading={save.isLoading} disabled={score == null}
          onClick={() => score != null && save.mutate({ id: item.id, score, note: note.trim() })}>Save score</Button>
        <Button disabled={at === 0 || save.isLoading} onClick={() => go(at - 1)}>Back</Button>
        <Button disabled={at >= items.length - 1 || save.isLoading} onClick={() => go(at + 1)}>Next</Button>
      </Space>
    </Space>
  );
};

/** Two people score the same 40 answers. Then the page shows how far Buddy is from them. */
const Ratings: React.FC = () => {
  const qc = useQueryClient();
  const [name, setName] = useState('');
  const [rater, setRater] = useState('');
  const key = (who: string) => ['question-ratings', who];
  const { data, error, isLoading, refetch } = useQuery(key(rater), () => questionApi.ratings(rater), { refetchOnWindowFocus: false });
  const start = () => {
    const typed = name.trim();
    // "anna" and "Anna" are one person, not two.
    setRater(data?.raters.find((r) => r.name.toLowerCase() === typed.toLowerCase())?.name ?? typed);
  };
  if (error) return <Trouble error={error} onRetry={() => void refetch()} />;
  if (isLoading || !data) return <Skeleton active />;
  const total = data.items.length;
  const finished = total > 0 && data.items.every((item) => item.score != null);
  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Text type="secondary">
        Two people score the same {total} answers, each alone. Nobody sees Buddy’s score or the other person’s. Then you see how far Buddy is from you.
      </Text>
      {data.raters.length > 0 && <Space wrap>{data.raters.map((r) => <Tag key={r.name}>{r.name}: {r.done} of {total}</Tag>)}</Space>}
      <RatingResult sheet={data} />
      {!rater ? (
        <Space wrap>
          <AutoComplete aria-label="Your name" placeholder="Your name" style={{ width: 220 }} value={name} onChange={(v) => setName((v ?? '').slice(0, 40))}
            options={data.raters.map((r) => ({ value: r.name }))} />
          <Button type="primary" disabled={!name.trim()} onClick={start}>Start scoring</Button>
        </Space>
      ) : (
        <>
          <div className="co-between">
            <Text>You score as <b>{rater}</b>.</Text>
            <Button size="small" onClick={() => { setRater(''); setName(''); void qc.invalidateQueries(key('')); }}>Stop for now</Button>
          </div>
          {finished && !data.result && <Text>You have scored all of them. The result comes when a second person is done too.</Text>}
          <RateAnswers key={rater} sheet={data} rater={rater} onSaved={(sheet) => qc.setQueryData(key(rater), sheet)} />
        </>
      )}
    </Space>
  );
};

export const QuestionCheckPage: React.FC = () => {
  const { message } = App.useApp();
  const qc = useQueryClient();
  const [area, setArea] = useState<string>();
  const [label, setLabel] = useState<string>();
  const [q, setQ] = useState('');
  const list = useQuery(['question-check', 'list', label, area, q], () => questionApi.list({ label, area, q }), { keepPreviousData: true });
  const items = Array.isArray(list.data) ? list.data : list.data?.items ?? [];

  const review = useMutation((v: { id: string; verdict: Verdict; note: string }) => questionApi.review(v.id, { verdict: v.verdict, note: v.note }), {
    onSuccess: () => { void message.success('Saved.'); return qc.invalidateQueries(['question-check']); },
    onError: (e) => void message.error(friendly(e)),
  });

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <div>
        <Title level={4} style={{ marginBottom: 4 }}>Question check</Title>
        <Text type="secondary">What Buddy can ask, how each question did in its tests, and what people think of it.</Text>
      </div>
      <Card size="small" title="Questions for each topic"><Coverage /></Card>
      <Card size="small" title="All questions">
        <Space wrap style={{ marginBottom: 12 }}>
          <Input.Search allowClear placeholder="Search" aria-label="Search" style={{ width: 220 }} onSearch={setQ} />
          <Select allowClear placeholder="Area" aria-label="Area" style={{ width: 200 }} value={area} onChange={setArea}
            options={AREAS.map((a) => ({ value: a.id, label: a.label }))} />
          <Select allowClear placeholder="Label" aria-label="Label" style={{ width: 160 }} value={label} onChange={setLabel}
            options={Object.entries(LABELS).map(([value, name]) => ({ value, label: name }))} />
        </Space>
        {list.error ? <Trouble error={list.error} onRetry={() => void list.refetch()} /> : (
          <Table<CheckedQuestion> size="small" rowKey="id" loading={list.isFetching} dataSource={items} scroll={{ x: 760 }}
            locale={{ emptyText: <Empty description="No questions found." /> }} pagination={{ pageSize: 20, showSizeChanger: false }}
            expandable={{
              expandRowByClick: true,
              expandedRowRender: (row) => (
                <Details q={row} busy={review.isLoading && review.variables?.id === row.id}
                  onReview={(verdict, note) => review.mutate({ id: row.id, verdict, note })} />
              ),
            }}
            columns={[
              { title: 'Question', dataIndex: 'question' },
              { title: 'Topic', dataIndex: 'concept', width: 150, render: (v: string | null, row) => row.conceptLabel || (v ?? '').replace(/-/g, ' ') || '–' },
              { title: 'Family', dataIndex: 'family', width: 90, render: (v: string | null) => (v ? familyLabel(v) || v : '–') },
              { title: 'Level', dataIndex: 'level', width: 90, render: levelLabel },
              { title: 'Label', dataIndex: 'label', width: 120, render: (v: string) => v && <Tag>{LABELS[v] ?? words(v)}</Tag> },
              {
                title: 'Answers', width: 110, render: (_, row) => (row.used
                  ? <Tooltip title={`${row.used.withHint} with a hint`}>{row.used.answers}, average {row.used.average.toFixed(1)}</Tooltip> : '–'),
              },
              {
                title: 'Reviews', width: 90, render: (_, row) => {
                  const reviews = Array.isArray(row.reviews) ? (row.reviews as Row[]).filter((r) => r.verdict !== 'other_way') : [];
                  const yes = reviews.filter((r) => r.verdict === 'would_ask').length;
                  return reviews.length ? <Tooltip title="Would ask, of all reviews">{yes} of {reviews.length}</Tooltip> : '–';
                },
              },
            ]} />
        )}
      </Card>
      <Card size="small" title="Score 40 answers"><Ratings /></Card>
    </Space>
  );
};

export default QuestionCheckPage;
