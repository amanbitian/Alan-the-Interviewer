/** System design and LLM practice dashboard. */
import React from 'react';
import { Alert } from 'antd';
import { PracticeDashboard } from '@/pages/practice/PracticeDashboard';
import { BASE, METAS, useDesignTopics } from './content';
import { Gate } from './Gate';

export const DesignPracticePage: React.FC = () => {
  const { topics, error } = useDesignTopics();
  const count = topics?.reduce((n, t) => n + t.questions.length, 0);
  return (
    <Gate>
      {error && <Alert type="error" showIcon message="Could not load the questions" description={error} style={{ marginBottom: 16 }} />}
      <PracticeDashboard
        title="System design & LLM practice"
        intro={`${count ?? 'Many'} interview questions about building big systems and working with language models. Answer in your own words first, then compare with a model answer. The big design questions are full case studies, with the numbers, every step and the follow-up questions.`}
        shortcut={{ label: 'Most asked at big tech', tag: 'Most asked' }}
        basePath={BASE}
        metas={METAS}
        topics={topics}
      />
    </Gate>
  );
};

export default DesignPracticePage;
