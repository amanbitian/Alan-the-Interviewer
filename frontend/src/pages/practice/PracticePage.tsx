/** Coding practice dashboard. */
import React, { useEffect, useState } from 'react';
import { PracticeDashboard } from './PracticeDashboard';
import { TOPICS, loadAllTopics } from './registry';
import type { PracticeTopic } from './types';

export const PracticePage: React.FC = () => {
  const [topics, setTopics] = useState<PracticeTopic[] | null>(null);

  useEffect(() => {
    let live = true;
    void loadAllTopics().then((t) => live && setTopics(t));
    return () => {
      live = false;
    };
  }, []);

  return (
    <PracticeDashboard
      title="Coding practice"
      intro={`${TOPICS.length} topics, hand-picked interview questions with difficulty and company tags. Open a topic to read its cheatsheet first, then solve the questions in a suggested order.`}
      basePath="/practice"
      metas={TOPICS}
      topics={topics}
    />
  );
};

export default PracticePage;
