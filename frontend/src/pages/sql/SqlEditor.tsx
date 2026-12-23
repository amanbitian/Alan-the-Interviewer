/** On its own so that pages without an editor do not load CodeMirror (about 410 KB). */
import React, { useMemo, useRef, useState } from 'react';
import { Button } from 'antd';
import { CaretRightOutlined } from '@ant-design/icons';
import CodeMirror, { EditorView, Prec, keymap } from '@uiw/react-codemirror';
import { sqlCompletion, sqlLanguage } from '@/lib/sqlLanguage';
import { useThemeMode } from '@/theme';
import type { SqlTable } from './api';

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
