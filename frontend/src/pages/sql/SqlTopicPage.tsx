/** One SQL practice topic. */
import React from 'react';
import { Alert, Skeleton } from 'antd';
import { Link, useParams } from 'react-router-dom';
import { TopicView } from '@/pages/practice/TopicView';
import { BASE, useCatalog } from './api';
import { CatalogError } from './components';

export const SqlTopicPage: React.FC = () => {
  const { topicId } = useParams();
  const { catalog, error, retry } = useCatalog();
  if (error) return <CatalogError message={error} retry={retry} />;
  if (!catalog) return <Skeleton active paragraph={{ rows: 10 }} />;
  const index = catalog.topics.findIndex((t) => t.id === topicId);
  if (index < 0) {
    return <Alert type="warning" showIcon message="Unknown topic" description={<Link to={BASE}>Back to SQL practice</Link>} />;
  }
  const topic = catalog.topics[index];
  return <TopicView basePath={BASE} sectionLabel="SQL practice" meta={topic} topic={topic} nextTopic={catalog.topics[index + 1]} />;
};

export default SqlTopicPage;
