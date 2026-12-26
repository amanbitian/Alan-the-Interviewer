/** One topic of a practice section: the cheatsheet first, then its questions. */
import React, { useMemo } from 'react';
import { Alert, Button, Skeleton, Tabs } from 'antd';
import { BookOutlined, LeftOutlined, UnorderedListOutlined } from '@ant-design/icons';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { CheatsheetView } from './CheatsheetView';
import { ProgressRing } from './components';
import { QuestionExplorer } from './QuestionExplorer';
import { usePracticeProgress } from './progress';
import { useLessonRead } from '@/pages/coach/useLessonRead';
import type { PracticeTopic, TopicMeta } from './types';

export const TopicView: React.FC<{
  basePath: string;
  sectionLabel: string;
  meta: TopicMeta;
  topic: PracticeTopic | null;
  nextTopic?: TopicMeta;
  error?: string | null;
}> = ({ basePath, sectionLabel, meta, topic, nextTopic, error }) => {
  const navigate = useNavigate();
  const [search, setSearch] = useSearchParams();
  const { map } = usePracticeProgress();

  const tab = search.get('tab') === 'questions' ? 'questions' : 'cheatsheet';
  useLessonRead(tab === 'cheatsheet' && topic ? meta.id : undefined);
  const setTab = (key: string) => setSearch(key === 'questions' ? { tab: 'questions' } : {}, { replace: true });
  const labels = useMemo(() => ({ [meta.id]: meta.label }), [meta]);
  const qs = topic?.questions ?? [];
  const solved = qs.filter((q) => map[q.id]?.status === 'solved').length;

  return (
    <div className="pr-root" style={{ ['--pr-accent' as string]: meta.color }}>
      <div className="pr-crumbs">
        <button type="button" onClick={() => navigate(basePath)}>
          <LeftOutlined /> {sectionLabel}
        </button>
        <span>/</span>
        <span>{meta.label}</span>
      </div>

      <section className="pr-topic-hero">
        <div>
          <h1>{meta.label}</h1>
          <p>{meta.blurb}</p>
        </div>
        <ProgressRing value={qs.length ? solved / qs.length : 0} size={96} stroke={10} color={meta.color}>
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
                  <CheatsheetView topicId={meta.id} sheet={topic.cheatsheet} />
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
                    from={`${basePath}/${meta.id}?tab=questions`}
                    basePath={basePath}
                  />
                  {nextTopic && (
                    <div style={{ textAlign: 'right' }}>
                      <Button onClick={() => navigate(`${basePath}/${nextTopic.id}`)}>Next topic: {nextTopic.label}</Button>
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
