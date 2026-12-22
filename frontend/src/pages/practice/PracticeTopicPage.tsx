/** One topic: the cheatsheet first, then its questions. */
import React, { useEffect, useMemo, useState } from 'react';
import { Alert, Button, Skeleton, Tabs } from 'antd';
import { BookOutlined, LeftOutlined, UnorderedListOutlined } from '@ant-design/icons';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { CheatsheetView, ProgressRing } from './components';
import { QuestionExplorer } from './QuestionExplorer';
import { usePracticeProgress } from './progress';
import { TOPIC_BY_ID, TOPICS, loadTopic } from './registry';
import type { PracticeTopic } from './types';

export const PracticeTopicPage: React.FC = () => {
  const { topicId = '' } = useParams();
  const navigate = useNavigate();
  const [search, setSearch] = useSearchParams();
  const { map } = usePracticeProgress();
  const [topic, setTopic] = useState<PracticeTopic | null>(null);
  const [error, setError] = useState<string | null>(null);

  const meta = TOPIC_BY_ID[topicId];
  const tab = search.get('tab') === 'questions' ? 'questions' : 'cheatsheet';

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

  const labels = useMemo(() => ({ [topicId]: meta?.label ?? topicId }), [topicId, meta]);

  if (!meta) {
    return (
      <div className="pr-root">
        <Alert type="warning" showIcon message="Unknown topic" description={<Link to="/practice">Back to Coding practice</Link>} />
      </div>
    );
  }

  const qs = topic?.questions ?? [];
  const solved = qs.filter((q) => map[q.id]?.status === 'solved').length;
  const setTab = (key: string) => setSearch(key === 'questions' ? { tab: 'questions' } : {}, { replace: true });
  const idx = TOPICS.findIndex((t) => t.id === topicId);
  const nextTopic = TOPICS[idx + 1];

  return (
    <div className="pr-root" style={{ ['--pr-accent' as string]: meta.color }}>
      <div className="pr-crumbs">
        <button type="button" onClick={() => navigate('/practice')}>
          <LeftOutlined /> Coding practice
        </button>
        <span>/</span>
        <span>{meta.label}</span>
      </div>

      <section className="pr-topic-hero">
        <div>
          <h1>{meta.label}</h1>
          <p>{meta.blurb}</p>
        </div>
        <ProgressRing value={qs.length ? solved / qs.length : 0} size={96} stroke={10} color="#fff">
          <div>
            <b style={{ fontSize: 20 }}>{solved}</b>
            <span>of {qs.length || '…'}</span>
          </div>
        </ProgressRing>
      </section>

      {error && <Alert type="error" showIcon message="Could not load this topic" description={error} />}
      {!topic && !error && <Skeleton active paragraph={{ rows: 10 }} />}

      {topic && (
        <Tabs
          activeKey={tab}
          onChange={setTab}
          size="large"
          items={[
            {
              key: 'cheatsheet',
              label: (
                <span>
                  <BookOutlined /> Cheatsheet
                </span>
              ),
              children: (
                <div style={{ display: 'grid', gap: 20 }}>
                  <CheatsheetView sheet={topic.cheatsheet} color={meta.color} />
                  <div>
                    <Button type="primary" size="large" onClick={() => setTab('questions')}>
                      Show me the questions
                    </Button>
                  </div>
                </div>
              ),
            },
            {
              key: 'questions',
              label: (
                <span>
                  <UnorderedListOutlined /> Questions ({qs.length})
                </span>
              ),
              children: (
                <div style={{ display: 'grid', gap: 16 }}>
                  <QuestionExplorer
                    questions={qs}
                    progress={map}
                    topicLabels={labels}
                    singleTopic
                    from={`/practice/${topicId}?tab=questions`}
                  />
                  {nextTopic && (
                    <div style={{ textAlign: 'right' }}>
                      <Button onClick={() => navigate(`/practice/${nextTopic.id}`)}>Next topic: {nextTopic.label}</Button>
                    </div>
                  )}
                </div>
              ),
            },
          ]}
        />
      )}
    </div>
  );
};

export default PracticeTopicPage;
