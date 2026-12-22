/** One Coding practice topic. */
import React, { useEffect, useState } from 'react';
import { Alert } from 'antd';
import { Link, useParams } from 'react-router-dom';
import { TopicView } from './TopicView';
import { TOPIC_BY_ID, TOPICS, loadTopic } from './registry';
import type { PracticeTopic } from './types';

export const PracticeTopicPage: React.FC = () => {
  const { topicId = '' } = useParams();
  const [topic, setTopic] = useState<PracticeTopic | null>(null);
  const [error, setError] = useState<string | null>(null);
  const meta = TOPIC_BY_ID[topicId];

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

  if (!meta) {
    return (
      <div className="pr-root">
        <Alert type="warning" showIcon message="Unknown topic" description={<Link to="/practice">Back to Coding practice</Link>} />
      </div>
    );
  }
  return (
    <TopicView
      basePath="/practice"
      sectionLabel="Coding practice"
      meta={meta}
      topic={topic}
      nextTopic={TOPICS[TOPICS.findIndex((t) => t.id === topicId) + 1]}
      error={error}
    />
  );
};

export default PracticeTopicPage;
