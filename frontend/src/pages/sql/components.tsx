import React, { useMemo, useRef, useState } from 'react';
import { Alert, Button, Collapse, Popover } from 'antd';
import { CaretRightOutlined, InfoCircleOutlined, KeyOutlined, TableOutlined } from '@ant-design/icons';
import CodeMirror, { EditorView, Prec, keymap } from '@uiw/react-codemirror';
import { sqlCompletion, sqlLanguage } from '@/lib/sqlLanguage';
import { useThemeMode } from '@/theme';
import type { Cell, RunResult, SqlTable } from './api';
import '@/pages/practice/practice.css';
import './sql.css';

/** Editor with a Run button. Ctrl/Cmd+Enter runs the selection, or everything. */
export const SqlEditor: React.FC<{
  value: string;
  onChange: (value: string) => void;
  /** `line` is where the text that runs starts in the editor (0 = first line). */
  onRun: (sql: string, line: number) => void;
  running: boolean;
  tables: SqlTable[];
  height: string;
  /** Shown beside the Run button. */
  children?: React.ReactNode;
}> = ({ value, onChange, onRun, running, tables, height, children }) => {
  const { mode } = useThemeMode();
  const view = useRef<EditorView | null>(null);
  const [selected, setSelected] = useState(false);

  const run = () => {
    const v = view.current;
    if (!v || running) return;
    const { from, to } = v.state.selection.main;
    const part = v.state.sliceDoc(from, to);
    if (part.trim()) onRun(part, v.state.doc.lineAt(from).number - 1);
    else if (v.state.doc.toString().trim()) onRun(v.state.doc.toString(), 0);
  };
  const latestRun = useRef(run);
  latestRun.current = run;

  const extensions = useMemo(
    () => [
      sqlLanguage,
      sqlCompletion(tables),
      EditorView.lineWrapping,
      Prec.highest(keymap.of([{ key: 'Mod-Enter', run: () => (latestRun.current(), true) }])),
    ],
    [tables]
  );

  return (
    <>
      <div className="pr-editor-wrap">
        <CodeMirror
          value={value}
          height={height}
          theme={mode === 'dark' ? 'dark' : 'light'}
          extensions={extensions}
          onChange={onChange}
          onCreateEditor={(v) => (view.current = v)}
          onUpdate={(u) => u.selectionSet && setSelected(!u.state.selection.main.empty)}
          basicSetup={{ tabSize: 2 }}
          aria-label="SQL editor"
        />
      </div>
      <div className="sq-runbar">
        <Button icon={<CaretRightOutlined />} loading={running} onClick={run}>
          {selected ? 'Run selection' : 'Run'}
        </Button>
        {children}
        <span className="sq-muted">Ctrl+Enter runs the selected text, or everything</span>
      </div>
    </>
  );
};

export const Grid: React.FC<{ columns: string[]; rows: Cell[][]; className?: string }> = ({ columns, rows, className = '' }) => (
  <div className={`sq-grid ${className}`} tabIndex={0}>
    <table>
      <thead>
        <tr>
          {columns.map((c, i) => (
            <th key={i} className={rows.some((r) => typeof r[i] === 'number') ? 'sq-num' : undefined}>
              {c}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={i}>
            {r.map((v, j) => (
              <td key={j} className={typeof v === 'number' ? 'sq-num' : undefined}>
                {v === null ? <span className="sq-null">NULL</span> : String(v)}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
    {rows.length === 0 && <div className="sq-norows">No rows</div>}
  </div>
);

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`;

/** Every statement's result, then the error that stopped the script, if any. */
export const RunOutput: React.FC<{ result: RunResult; line?: number }> = ({ result, line = 0 }) => (
  <div className="sq-output" aria-live="polite">
    {result.results.map((r, i) => (
      <div key={i}>
        <div className="sq-muted sq-result-head">
          {result.results.length > 1 && <b>#{i + 1}</b>}
          <span>{r.message ?? (r.truncated ? `First ${plural(r.rows.length, 'row')}, there are more` : plural(r.rows.length, 'row'))}</span>
          {result.results.length > 1 && <code title={r.sql}>{r.sql.replace(/\s+/g, ' ').slice(0, 90)}</code>}
        </div>
        {r.columns.length > 0 && <Grid columns={r.columns} rows={r.rows} />}
      </div>
    ))}
    {result.error && (
      <Alert type="error" showIcon message={`Line ${result.error.line + line}: ${result.error.message}`} />
    )}
    {!result.error && result.results.length === 0 && <span className="sq-muted">Nothing to run: there is no statement here.</span>}
    <span className="sq-muted">{result.elapsedMs} ms</span>
  </div>
);

/** Tables with their columns, and sample rows where we have them. */
export const SchemaBrowser: React.FC<{ tables: SqlTable[]; open?: boolean }> = ({ tables, open }) => (
  <Collapse
    size="small"
    className="sq-schema"
    defaultActiveKey={open ? tables.map((t) => t.name) : []}
    items={tables.map((t) => ({
      key: t.name,
      label: (
        <span className="sq-table-name">
          <TableOutlined /> {t.name}
          {t.rowCount !== null && <small>{plural(t.rowCount, 'row')}</small>}
        </span>
      ),
      children: (
        <>
          <div className="sq-columns">
            {t.columns.map((c) => (
              <span key={c.name}>
                {c.pk && <KeyOutlined title="Primary key" />} {c.name} <small>{c.type.toLowerCase()}</small>
              </span>
            ))}
          </div>
          {t.sample && <Grid columns={t.columns.map((c) => c.name)} rows={t.sample} />}
        </>
      ),
    }))}
  />
);

/** What differs from the SQL people know from other databases. */
export const DialectHelp: React.FC = () => (
  <Popover
    trigger="click"
    placement="bottomRight"
    content={
      <div className="sq-dialect">
        <p>
          <b>Queries run on SQLite.</b> Joins (also FULL), UNION / INTERSECT / EXCEPT, all window functions and frames, recursive CTEs,
          views, indexes, triggers, INSERT / UPDATE / DELETE, upserts and transactions work.
        </p>
        <p>Added here from MySQL and PostgreSQL:</p>
        <p>
          <code>DATEDIFF, DATE_TRUNC, YEAR, MONTH, DAY, QUARTER, LEFT, RIGHT, LPAD, RPAD, REPEAT, REVERSE, SPLIT_PART, GREATEST, LEAST,
          MEDIAN, STDDEV, VARIANCE</code>
        </p>
        <p>Not available, with what to write instead:</p>
        <table>
          <tbody>
            {[
              ["d + INTERVAL '1 day'", "date(d, '+1 day')"],
              ["TO_CHAR / DATE_FORMAT", "strftime('%Y-%m', d)"],
              ['EXTRACT(YEAR FROM d)', 'YEAR(d)'],
              ['NOW()', "datetime('now')"],
              ['x::int', 'CAST(x AS INTEGER)'],
              ['SELECT TOP 5', 'LIMIT 5'],
              ['ILIKE', 'LIKE (ignores case here)'],
              ['REGEXP', 'LIKE or GLOB'],
              ['QUALIFY', 'filter in an outer query'],
              ['PIVOT', 'SUM(CASE WHEN ...)'],
              ['ROLLUP / CUBE', 'UNION ALL'],
              ['TRUNCATE', 'DELETE FROM t'],
            ].map(([no, yes]) => (
              <tr key={no}>
                <td><code>{no}</code></td>
                <td><code>{yes}</code></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    }
  >
    <Button type="text" icon={<InfoCircleOutlined />}>
      Which SQL works?
    </Button>
  </Popover>
);

/** The backend serves the questions, so say so when it cannot be reached. */
export const CatalogError: React.FC<{ message: string; retry: () => void }> = ({ message, retry }) => (
  <Alert
    type="error"
    showIcon
    message="Could not load SQL practice"
    description={`${message}. If the page was just updated, restart the Alan server so it knows the new routes.`}
    action={<Button onClick={retry}>Try again</Button>}
  />
);
