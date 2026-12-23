/**
 * Rough SQL editor. Any script runs in a private practice database that
 * keeps its changes (new tables, edited rows) until you reset it or the
 * server restarts. The text and history are saved in this browser.
 */
import React, { useEffect, useMemo, useState } from 'react';
import { App as AntApp, Button, Popconfirm, Select, Skeleton, Space } from 'antd';
import { LeftOutlined, ReloadOutlined } from '@ant-design/icons';
import { useLocation, useNavigate } from 'react-router-dom';
import { errorMessage } from '@/api/client';
import { useDeferredSave } from '@/pages/practice/progress';
import { BASE, sqlApi, useCatalog, type Dataset, type Example, type PlaygroundResult, type RunResult, type SqlTable } from './api';
import { CatalogError, DialectHelp, RunOutput, SchemaBrowser } from './components';
import { SqlEditor } from './SqlEditor';

const KEY = 'alan.sql.playground.v1';
const HISTORY = 30;
const EMPTY = 'empty';

interface Saved {
  workspaceId: string;
  dataset: string;
  sql: string;
  history: { dataset: string; sql: string }[];
}

function read(): Saved {
  let saved: Partial<Saved> = {};
  try {
    saved = JSON.parse(localStorage.getItem(KEY) ?? '{}') as Partial<Saved>;
  } catch {
    /* unreadable: start fresh */
  }
  return {
    workspaceId: saved.workspaceId ?? `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`,
    dataset: saved.dataset ?? 'shop',
    sql: saved.sql ?? 'SELECT *\nFROM orders\nLIMIT 10;\n',
    history: saved.history ?? [],
  };
}

export const SqlPlaygroundPage: React.FC = () => {
  const { catalog, error, retry } = useCatalog();
  if (error) return <CatalogError message={error} retry={retry} />;
  if (!catalog) return <Skeleton active paragraph={{ rows: 10 }} />;
  return <Playground datasets={catalog.datasets} examples={catalog.examples} />;
};

const NO_TABLES: SqlTable[] = [];

const Playground: React.FC<{ datasets: Dataset[]; examples: Example[] }> = ({ datasets, examples }) => {
  const navigate = useNavigate();
  const location = useLocation();
  const { message } = AntApp.useApp();
  const [state, setState] = useState<Saved>(() => {
    const saved = read();
    // "Open in playground" on a question brings its query along.
    const incoming = location.state as { dataset?: string; sql?: string } | null;
    if (!incoming?.dataset) return saved;
    if (!incoming.sql?.trim() || incoming.sql === saved.sql) return { ...saved, dataset: incoming.dataset };
    return { ...remember(saved), dataset: incoming.dataset, sql: incoming.sql };
  });
  const [tables, setTables] = useState<SqlTable[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [output, setOutput] = useState<{ result: RunResult; line: number } | null>(null);
  const { dataset, workspaceId, sql, history } = state;

  // Taken over above; left in place, a page reload would bring it back over newer edits.
  useEffect(() => {
    if (location.state) navigate(location.pathname, { replace: true, state: null });
  }, [location, navigate]);

  const { defer } = useDeferredSave(KEY);
  useEffect(() => {
    defer(() => {
      try {
        localStorage.setItem(KEY, JSON.stringify(state));
      } catch {
        /* storage full or blocked: this tab still works */
      }
    });
  }, [state, defer]);

  useEffect(() => {
    let live = true;
    setTables(null);
    sqlApi.playgroundTables({ dataset, workspaceId }).then(
      (r) => live && setTables(r.tables),
      (e: unknown) => live && void message.error(errorMessage(e))
    );
    return () => {
      live = false;
    };
  }, [dataset, workspaceId, message]);

  const act = async (call: () => Promise<PlaygroundResult>, done: (r: PlaygroundResult) => void) => {
    setBusy(true);
    try {
      const r = await call();
      setTables(r.tables);
      done(r);
    } catch (e) {
      void message.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const run = (text: string, line: number) => {
    setState((s) => remember(s, text));
    void act(() => sqlApi.playgroundRun({ dataset, workspaceId }, text), (result) => setOutput({ result, line }));
  };
  const reset = () =>
    void act(() => sqlApi.playgroundReset({ dataset, workspaceId }), () => {
      setOutput(null);
      void message.success('Tables are back to their original state');
    });
  const open = (item: { dataset: string; sql: string }) => {
    setState((s) => ({ ...remember(s), dataset: item.dataset, sql: item.sql }));
    setOutput(null);
  };

  const options = useMemo(
    () => [...datasets.map((d) => ({ value: d.id, label: d.label })), { value: EMPTY, label: 'Empty database' }],
    [datasets]
  );
  const original = datasets.find((d) => d.id === dataset);

  return (
    <div className="pr-root">
      <div className="pr-crumbs">
        <button type="button" onClick={() => navigate(BASE)}>
          <LeftOutlined /> SQL practice
        </button>
        <span>/</span>
        <span>Playground</span>
      </div>

      <div className="sq-playground">
        <div className="sq-stack">
          <section className="pr-panel">
            <div className="pr-editor-bar">
              <Space wrap>
                <Select
                  value={dataset}
                  options={options}
                  disabled={busy}
                  style={{ width: 210 }}
                  aria-label="Dataset"
                  onChange={(value) => {
                    setState((s) => ({ ...s, dataset: value }));
                    setOutput(null);
                  }}
                />
                <Select
                  value={null}
                  placeholder="Load an example"
                  style={{ width: 270 }}
                  disabled={busy}
                  aria-label="Load an example"
                  options={examples.map((e, i) => ({ value: i, label: e.label }))}
                  onChange={(i: number | null) => i !== null && open(examples[i])}
                />
              </Space>
              <DialectHelp />
            </div>
            <SqlEditor
              value={sql}
              onChange={(value) => setState((s) => ({ ...s, sql: value }))}
              onRun={run}
              running={busy}
              tables={tables ?? NO_TABLES}
              height="340px"
            />
          </section>
          <section className="pr-panel">
            {output ? (
              <RunOutput result={output.result} line={output.line} />
            ) : (
              <span className="sq-muted">
                Results appear here. Write several statements separated by semicolons, or select one to run it alone.
              </span>
            )}
          </section>
        </div>

        <div className="sq-stack">
          <section className="pr-panel">
            <div className="sq-panel-head">
              <b>Tables</b>
              <Popconfirm
                title="Reset this database?"
                description="Tables you created and rows you changed here are lost."
                okText="Reset"
                onConfirm={reset}
              >
                <Button size="small" icon={<ReloadOutlined />} disabled={busy}>
                  Reset
                </Button>
              </Popconfirm>
            </div>
            {original && <p className="sq-muted">{original.blurb}</p>}
            {!tables && <Skeleton active />}
            {tables?.length === 0 && <span className="sq-muted">No tables yet. Create one with CREATE TABLE.</span>}
            {tables && tables.length > 0 && <SchemaBrowser key={dataset} tables={tables} />}
          </section>
          <section className="pr-panel">
            <div className="sq-panel-head">
              <b>History</b>
              {history.length > 0 && (
                <Button size="small" type="text" onClick={() => setState((s) => ({ ...s, history: [] }))}>
                  Clear
                </Button>
              )}
            </div>
            {history.length === 0 && <span className="sq-muted">Queries you run are listed here.</span>}
            <div className="sq-history">
              {history.map((h) => (
                <button key={h.dataset + h.sql} type="button" title={h.sql} onClick={() => open(h)}>
                  {h.sql.replace(/\s+/g, ' ')}
                </button>
              ))}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
};

/** Put a query on top of the history: by default the editor text, so that replacing it loses nothing. */
function remember(s: Saved, sql = s.sql): Saved {
  if (!sql.trim()) return s;
  const rest = s.history.filter((h) => h.sql !== sql || h.dataset !== s.dataset);
  return { ...s, history: [{ dataset: s.dataset, sql }, ...rest].slice(0, HISTORY) };
}

export default SqlPlaygroundPage;
