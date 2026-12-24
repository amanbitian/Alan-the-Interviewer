/**
 * The beginner lesson of a topic: plain words, diagrams, tables and examples
 * with real results. Content: tools/practice_guides/lessons (generated into ./lessons).
 */
import React from 'react';
import { GuideDiagram, type Diagram } from './GuideDiagram';
import { Code, Label, LoadState, QueryResult, Rich, Table, useGuideFile, type GuideTable, type SqlResult } from './guideParts';

export type Block =
  | { t: 'h' | 'p' | 'tip' | 'warn' | 'code'; x: string }
  | { t: 'ul' | 'ol'; x: string[] }
  | { t: 'diagram'; d: Diagram }
  | ({ t: 'table' } & GuideTable)
  | { t: 'run'; call: string; result: string; trace?: GuideTable }
  | { t: 'sql'; x: string; result: SqlResult };

interface LessonFile {
  short: string;
  like: string;
  blocks: Block[];
}

const FILES = import.meta.glob<{ default: LessonFile }>('./lessons/*.json');

export const BlockView: React.FC<{ b: Block }> = ({ b }) => {
  switch (b.t) {
    case 'h':
      return null; // drawn by the section
    case 'p':
      return <p className="gd-text"><Rich text={b.x} /></p>;
    case 'tip':
    case 'warn':
      return (
        <div className={`gd-note gd-note-${b.t}`}>
          <b>{b.t === 'tip' ? 'Tip' : 'Watch out'}</b> <Rich text={b.x} />
        </div>
      );
    case 'code':
      return <Code code={b.x} />;
    case 'ul':
      return <ul className="pr-list">{b.x.map((x) => <li key={x}><Rich text={x} /></li>)}</ul>;
    case 'ol':
      return <ol className="pr-steps">{b.x.map((x) => <li key={x}><Rich text={x} /></li>)}</ol>;
    case 'diagram':
      return <GuideDiagram d={b.d} />;
    case 'table':
      return <Table table={b} />;
    case 'run':
      return (
        <div>
          <div className="gd-example">{b.call} → <b>{b.result}</b></div>
          {b.trace && (
            <>
              <Label>What happens step by step</Label>
              <Table table={b.trace} />
            </>
          )}
        </div>
      );
    case 'sql':
      return (
        <div>
          <Code code={b.x} lang="sql" />
          <Label>Result</Label>
          <QueryResult result={b.result} />
        </div>
      );
  }
};

export const Lesson: React.FC<{ topicId: string }> = ({ topicId }) => {
  const { file, error } = useGuideFile(FILES[`./lessons/${topicId}.json`]);
  const root = React.useRef<HTMLDivElement>(null);
  if (!file) return <LoadState error={error} />;

  const sections: { title: string; blocks: Block[] }[] = [];
  for (const b of file.blocks) {
    if (b.t === 'h') sections.push({ title: b.x, blocks: [] });
    else sections[sections.length - 1].blocks.push(b);
  }
  const jump = (i: number) => root.current?.querySelectorAll('section')[i]?.scrollIntoView({ behavior: 'smooth', block: 'start' });

  return (
    <div ref={root} className="gd-lesson gd-theme">
      <p className="pr-sheet-summary"><Rich text={file.short} /></p>
      <div className="gd-like"><b>Think of it like this</b><Rich text={file.like} /></div>
      <nav className="gd-toc" aria-label="In this lesson">
        {sections.map((s, i) => (
          <button key={s.title} type="button" onClick={() => jump(i)}>{s.title}</button>
        ))}
      </nav>
      {sections.map((s) => (
        <section key={s.title} className="gd-section">
          <h3><Rich text={s.title} /></h3>
          {s.blocks.map((b, i) => <BlockView key={i} b={b} />)}
        </section>
      ))}
    </div>
  );
};
