/**
 * The full solution guide for a Blind 75 / Blind 150 question, opened from the
 * hint section. Content: tools/practice_guides (generated into ./guides).
 */
import React, { useEffect, useMemo, useState } from 'react';
import { Alert, Skeleton, Tabs, Typography } from 'antd';
import CodeMirror from '@uiw/react-codemirror';
import { python } from '@codemirror/lang-python';
import { useThemeMode } from '@/theme';
import { GuideDiagram, type Diagram } from './GuideDiagram';
import { guideGroup } from './lists';

interface GuideTable {
  head: string[];
  rows: string[][];
}

interface Primer {
  title: string;
  what: string;
  spot: string[];
  diagrams: Diagram[];
  table: GuideTable;
  code?: string;
}

interface Guide {
  title: string;
  example: string;
  idea: string;
  brute?: string;
  steps: string[];
  diagrams: Diagram[];
  /** Recorded from a real run of `code`. */
  trace?: GuideTable;
  table?: GuideTable;
  code: string;
  /** Cost, reason. */
  time: [string, string];
  space: [string, string];
  watch: string[];
}

interface GuideFile {
  primer: Primer;
  guides: Record<string, Guide>;
}

const FILES = import.meta.glob<{ default: GuideFile }>(['./guides/*.json', '!./guides/index.json']);

/** Text with `code` in backticks. */
const Rich: React.FC<{ text: string }> = ({ text }) => (
  <>{text.split('`').map((part, i) => (i % 2 ? <code key={i} className="gd-code">{part}</code> : part))}</>
);

const Table: React.FC<{ table: GuideTable }> = ({ table }) => (
  <div className="gd-scroll">
    <table className="gd-table">
      <thead>
        <tr>{table.head.map((h, i) => <th key={i}>{h}</th>)}</tr>
      </thead>
      <tbody>
        {table.rows.map((row, r) => (
          <tr key={r}>{row.map((c, i) => <td key={i}><Rich text={c} /></td>)}</tr>
        ))}
      </tbody>
    </table>
  </div>
);

const Code: React.FC<{ code: string }> = ({ code }) => {
  const { mode } = useThemeMode();
  const extensions = useMemo(() => [python()], []);
  return (
    <div className="gd-codebox">
      <Typography.Text className="gd-copy" copyable={{ text: code, tooltips: ['Copy the code', 'Copied'] }} />
      <CodeMirror
        value={code}
        theme={mode === 'dark' ? 'dark' : 'light'}
        extensions={extensions}
        editable={false}
        basicSetup={{ foldGutter: false, highlightActiveLine: false, highlightActiveLineGutter: false }}
        aria-label="Python solution"
      />
    </div>
  );
};

const Label: React.FC<{ children: React.ReactNode }> = ({ children }) => <div className="pr-section-label">{children}</div>;

export const Walkthrough: React.FC<{ guide: string }> = ({ guide }) => {
  const [file, setFile] = useState<GuideFile | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setFile(null);
    setError(null);
    FILES[`./guides/${guideGroup(guide)}.json`]()
      .then((m) => live && setFile(m.default))
      .catch((e: unknown) => live && setError(e instanceof Error ? e.message : String(e)));
    return () => {
      live = false;
    };
  }, [guide]);

  if (error) return <Alert type="error" showIcon message="Could not load the walkthrough" description={error} />;
  if (!file) return <Skeleton active paragraph={{ rows: 6 }} />;
  const g = file.guides[guide];
  const { primer } = file;

  return (
    <Tabs
      className="gd-tabs"
      items={[
        {
          key: 'approach',
          label: 'Approach',
          children: (
            <>
              <div className="gd-example"><b>Example</b> {g.example}</div>
              <Label>Key idea</Label>
              <div className="pr-hintbox"><Rich text={g.idea} /></div>
              {g.diagrams.map((d, i) => <GuideDiagram key={i} d={d} />)}
              <Label>Steps</Label>
              <ol className="pr-steps">
                {g.steps.map((s) => <li key={s}><Rich text={s} /></li>)}
              </ol>
              {g.brute && (
                <>
                  <Label>Simple approach first</Label>
                  <p className="gd-text"><Rich text={g.brute} /></p>
                </>
              )}
            </>
          ),
        },
        {
          key: 'run',
          label: 'Dry run',
          children: (
            <>
              <div className="gd-example"><b>Example</b> {g.example}</div>
              {g.trace && (
                <>
                  <Label>Values at each step</Label>
                  <Table table={g.trace} />
                  <p className="gd-text gd-muted">Recorded by running the Python solution on a small input.</p>
                </>
              )}
              {g.table && (
                <>
                  <Label>Step by step</Label>
                  <Table table={g.table} />
                </>
              )}
            </>
          ),
        },
        {
          key: 'code',
          label: 'Python code',
          children: (
            <>
              <Code code={g.code} />
              <Label>Complexity</Label>
              <Table table={{ head: ['', 'Cost', 'Why'], rows: [['Time', ...g.time], ['Space', ...g.space]] }} />
              <Label>Common mistakes</Label>
              <ul className="pr-list pr-list-warn">
                {g.watch.map((w) => <li key={w}><Rich text={w} /></li>)}
              </ul>
            </>
          ),
        },
        {
          key: 'topic',
          label: 'Learn the topic',
          children: (
            <>
              <h3 className="gd-title">{primer.title}</h3>
              <p className="gd-text"><Rich text={primer.what} /></p>
              {primer.diagrams.map((d, i) => <GuideDiagram key={i} d={d} />)}
              <Label>How to recognise it</Label>
              <ul className="pr-list">
                {primer.spot.map((s) => <li key={s}><Rich text={s} /></li>)}
              </ul>
              <Label>Quick reference</Label>
              <Table table={primer.table} />
              {primer.code && (
                <>
                  <Label>Python template</Label>
                  <Code code={primer.code} />
                </>
              )}
            </>
          ),
        },
      ]}
    />
  );
};
