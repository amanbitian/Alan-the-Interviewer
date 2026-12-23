/** One system design or LLM topic: the lesson and its questions. */
import React from 'react';
import { Alert } from 'antd';
import { Link, useParams } from 'react-router-dom';
import { TopicView } from '@/pages/practice/TopicView';
import { BASE, METAS, useDesignTopics } from './content';
import { Gate } from './Gate';

export const DesignTopicPage: React.FC = () => {
  const { topicId } = useParams();
  const { topics, error } = useDesignTopics();
  const index = METAS.findIndex((t) => t.id === topicId);
  if (index < 0) {
    return <Alert type="warning" showIcon message="Unknown topic" description={<Link to={BASE}>Back to system design & LLM practice</Link>} />;
  }
  return (
    <Gate>
      <TopicView
        basePath={BASE}
        sectionLabel="System design & LLM practice"
        meta={METAS[index]}
        topic={topics?.[index] ?? null}
        nextTopic={METAS[index + 1]}
        error={error}
      />
    </Gate>
  );
};

export default DesignTopicPage;
