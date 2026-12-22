/** SQL practice dashboard. */
import React from 'react';
import { Button } from 'antd';
import { ConsoleSqlOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { PracticeDashboard } from '@/pages/practice/PracticeDashboard';
import { BASE, useCatalog } from './api';
import { CatalogError } from './components';

const NONE: never[] = [];

export const SqlPracticePage: React.FC = () => {
  const navigate = useNavigate();
  const { catalog, error, retry } = useCatalog();
  if (error) return <CatalogError message={error} retry={retry} />;
  const topics = catalog?.topics ?? null;
  const count = topics?.reduce((n, t) => n + t.questions.length, 0);
  return (
    <PracticeDashboard
      title="SQL practice"
      intro={`${count ?? 'Many'} interview questions, from SELECT to window functions, with difficulty and company tags. Your query runs on real tables and is checked against hidden data. Use the playground for anything else.`}
      basePath={BASE}
      metas={topics ?? NONE}
      topics={topics}
      actions={
        <Button
          size="large"
          ghost
          style={{ color: '#fff', borderColor: '#fff' }}
          icon={<ConsoleSqlOutlined />}
          onClick={() => navigate(`${BASE}/playground`)}
        >
          Open the playground
        </Button>
      }
    />
  );
};

export default SqlPracticePage;
