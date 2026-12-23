/** A topic's cheatsheet: the beginner lesson, and a dense page for revision. */
import React from 'react';
import { Segmented } from 'antd';
import { Lesson } from './Lesson';
import type { Cheatsheet } from './types';

const QuickReference: React.FC<{ sheet: Cheatsheet }> = ({ sheet }) => (
  <div className="pr-sheet gd-theme">
    <p className="pr-sheet-summary">{sheet.summary}</p>

    <section className="pr-sheet-block">
      <h3>When to use this topic</h3>
      <ul className="pr-list">
        {sheet.recognise.map((x) => (
          <li key={x}>{x}</li>
        ))}
      </ul>
    </section>

    <section className="pr-sheet-block">
      <h3>Approaches and templates</h3>
      <div className="pr-pattern-grid">
        {sheet.patterns.map((p) => (
          <div key={p.name} className="pr-pattern">
            <div className="pr-pattern-name">{p.name}</div>
            <div className="pr-pattern-idea">{p.idea}</div>
            {p.code && <pre className="pr-code">{p.code}</pre>}
          </div>
        ))}
      </div>
    </section>

    <section className="pr-sheet-block">
      <h3>Methods worth knowing</h3>
      <div className="pr-table">
        {sheet.methods.map(([call, what]) => (
          <div key={call} className="pr-table-row">
            <code>{call}</code>
            <span>{what}</span>
          </div>
        ))}
      </div>
    </section>

    <section className="pr-sheet-block">
      <h3>Complexity cheat table</h3>
      <div className="pr-table">
        {sheet.complexity.map(([op, cost]) => (
          <div key={op} className="pr-table-row">
            <span>{op}</span>
            <code>{cost}</code>
          </div>
        ))}
      </div>
    </section>

    <section className="pr-sheet-block">
      <h3>Common pitfalls</h3>
      <ul className="pr-list pr-list-warn">
        {sheet.pitfalls.map((x) => (
          <li key={x}>{x}</li>
        ))}
      </ul>
    </section>

    <section className="pr-sheet-block">
      <h3>Suggested order</h3>
      <ol className="pr-steps">
        {sheet.roadmap.map((x) => (
          <li key={x}>{x}</li>
        ))}
      </ol>
    </section>
  </div>
);

/** The topic guide: used on the topic page and in the in-question drawer. */
export const CheatsheetView: React.FC<{ topicId: string; sheet?: Cheatsheet }> = ({ topicId, sheet }) => {
  const [view, setView] = React.useState<'lesson' | 'reference'>('lesson');
  if (!sheet) return <Lesson topicId={topicId} />;
  return (
    <div className="pr-sheet">
      <Segmented
        style={{ justifySelf: 'start' }}
        value={view}
        onChange={(v) => setView(v as typeof view)}
        options={[
          { value: 'lesson', label: 'Learn it step by step' },
          { value: 'reference', label: 'Quick reference' },
        ]}
      />
      {view === 'lesson' ? <Lesson topicId={topicId} /> : <QuickReference sheet={sheet} />}
    </div>
  );
};
