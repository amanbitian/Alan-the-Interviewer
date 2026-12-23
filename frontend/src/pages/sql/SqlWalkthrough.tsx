/**
 * The full solution guide for a SQL question. Every step shows the query so far
 * and its real result. Content: tools/practice_guides/sql (generated into ./guides).
 */
import React from 'react';
import { Tabs } from 'antd';
import { GuideDiagram, type Diagram } from '@/pages/practice/GuideDiagram';
import { Code, Label, LoadState, QueryResult, Rich, useGuideFile, type SqlResult } from '@/pages/practice/guideParts';
import { Lesson } from '@/pages/practice/Lesson';

interface SqlGuide {
  idea: string;
  diagrams: Diagram[];
  steps: { label: string; text: string; sql: string; result: SqlResult }[];
  watch: string[];
}

const FILES = import.meta.glob<{ default: Record<string, SqlGuide> }>('./guides/*.json');

export const SqlWalkthrough: React.FC<{ topicId: string; questionId: string }> = ({ topicId, questionId }) => {
  const { file, error } = useGuideFile(FILES[`./guides/${topicId}.json`]);
  const g = file?.[questionId];
  if (!g) return <LoadState error={file ? 'This question has no walkthrough yet.' : error} />;

  return (
    <Tabs
      className="gd-tabs gd-theme"
      items={[
        {
          key: 'approach',
          label: 'Approach',
          children: (
            <>
              <Label>Key idea</Label>
              <div className="pr-hintbox"><Rich text={g.idea} /></div>
              {g.diagrams.map((d, i) => <GuideDiagram key={i} d={d} />)}
              <Label>Steps</Label>
              <ol className="pr-steps">
                {g.steps.map((s) => <li key={s.label}><span><b>{s.label}.</b> <Rich text={s.text} /></span></li>)}
              </ol>
            </>
          ),
        },
        {
          key: 'steps',
          label: 'Step by step',
          children: g.steps.map((s, i) => (
            <div key={s.label} className="gd-part">
              <h4>{i + 1}. {s.label}</h4>
              <p className="gd-text"><Rich text={s.text} /></p>
              <Code code={s.sql} lang="sql" />
              <Label>Result on the sample data</Label>
              <QueryResult result={s.result} />
            </div>
          )),
        },
        {
          key: 'query',
          label: 'Full query',
          children: (
            <>
              <Code code={g.steps[g.steps.length - 1].sql} lang="sql" />
              <Label>Common mistakes</Label>
              <ul className="pr-list pr-list-warn">
                {g.watch.map((w) => <li key={w}><Rich text={w} /></li>)}
              </ul>
            </>
          ),
        },
        { key: 'topic', label: 'Learn the topic', children: <Lesson topicId={topicId} /> },
      ]}
    />
  );
};
