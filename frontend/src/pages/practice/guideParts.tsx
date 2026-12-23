/** Building blocks shared by the walkthroughs and the topic lessons. */
import React, { useEffect, useState } from 'react';
import { Alert, Skeleton, Typography } from 'antd';
import CodeMirror, { EditorView } from '@uiw/react-codemirror';
import { python } from '@codemirror/lang-python';
import { sqlLanguage } from '@/lib/sqlLanguage';
import { useThemeMode } from '@/theme';

export interface GuideTable {
  head: string[];
  rows: string[][];
}

/** Text with `code` in backticks. */
export const Rich: React.FC<{ text: string }> = ({ text }) => (
  <>{text.split('`').map((part, i) => (i % 2 ? <code key={i} className="gd-code">{part}</code> : part))}</>
);

export const Table: React.FC<{ table: GuideTable }> = ({ table }) => (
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

const EXTENSIONS = { python: [python()], sql: [sqlLanguage, EditorView.lineWrapping] };

export const Code: React.FC<{ code: string; lang?: keyof typeof EXTENSIONS }> = ({ code, lang = 'python' }) => {
  const { mode } = useThemeMode();
  return (
    <div className="gd-codebox">
      <Typography.Text className="gd-copy" copyable={{ text: code, tooltips: ['Copy the code', 'Copied'] }} />
      <CodeMirror
        value={code}
        theme={mode === 'dark' ? 'dark' : 'light'}
        extensions={EXTENSIONS[lang]}
        editable={false}
        basicSetup={{ foldGutter: false, highlightActiveLine: false, highlightActiveLineGutter: false }}
        aria-label={lang === 'sql' ? 'SQL query' : 'Python code'}
      />
    </div>
  );
};

export const Label: React.FC<{ children: React.ReactNode }> = ({ children }) => <div className="pr-section-label">{children}</div>;

export interface SqlResult extends GuideTable {
  /** All rows of the result; `rows` holds only the first ones. */
  total: number;
}

export const QueryResult: React.FC<{ result: SqlResult }> = ({ result: { head, rows, total } }) => (
  <div>
    <Table table={{ head, rows }} />
    <p className="gd-text gd-muted">
      {total === 0
        ? 'No rows'
        : total > rows.length
          ? `First ${rows.length} of ${total} rows`
          : `${total} row${total === 1 ? '' : 's'}`}
    </p>
  </div>
);

/** Load one generated JSON file; `load` comes from import.meta.glob, so it never changes. */
export function useGuideFile<T>(load: (() => Promise<{ default: T }>) | undefined) {
  const [state, setState] = useState<{ file?: T; error?: string }>({});
  useEffect(() => {
    let live = true;
    setState(load ? {} : { error: 'There is no file for it.' });
    load?.().then(
      (m) => live && setState({ file: m.default }),
      (e: unknown) => live && setState({ error: e instanceof Error ? e.message : String(e) })
    );
    return () => {
      live = false;
    };
  }, [load]);
  return state;
}

export const LoadState: React.FC<{ error?: string }> = ({ error }) =>
  error ? (
    <Alert type="error" showIcon message="Could not load this explanation" description={error} />
  ) : (
    <Skeleton active paragraph={{ rows: 6 }} />
  );
