/**
 * The coding part of a blueprint interview: the problem, the editor and the test
 * results. It looks like the Buddy Tech workspace (TechWorkspace.tsx) but talks
 * to the mock interview's own workspace calls. Mount it with the problem id as
 * `key`, so a new problem starts clean.
 */
import { forwardRef, memo, useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState } from 'react';
import { Alert, Button, Card, Collapse, Select, Space, Typography } from 'antd';
import { CaretRightOutlined, CheckCircleTwoTone, CheckOutlined, CloseCircleTwoTone } from '@ant-design/icons';
import CodeMirror, { EditorView } from '@uiw/react-codemirror';
import { python } from '@codemirror/lang-python';
import { javascript } from '@codemirror/lang-javascript';
import { errorMessage } from '@/api/client';
import { blueprintApi, type CodeProblem, type CodeRunResult, type CodeWorkspace } from '@/api/blueprint';
import { sqlLanguage } from '@/lib/sqlLanguage';
import { useThemeMode } from '@/theme';

const { Text, Title, Paragraph } = Typography;

// Buddy judges the saved code, so what is on screen must reach the server before
// the pause that ends a spoken answer.
const SAVE_DEBOUNCE_MS = 1000;
const EDITOR_SETUP = { tabSize: 4, autocompletion: false };
const LANGUAGE_LABEL: Record<string, string> = { python: 'Python', javascript: 'JavaScript', sql: 'SQL' };

const show = (value: unknown) => {
  const text = typeof value === 'string' ? value : JSON.stringify(value) ?? '';
  return text.length > 400 ? `${text.slice(0, 399)}…` : text;
};

function Problem({ problem: p }: { problem: CodeProblem }) {
  return (
    <Card size="small" title={p.title} style={{ marginBottom: 16 }}>
      <div style={{ maxHeight: 240, overflow: 'auto' }}>
        <Paragraph style={{ whiteSpace: 'pre-wrap' }}>{p.statement}</Paragraph>
        {p.constraints?.length > 0 && (
          <>
            <Text strong>Constraints</Text>
            <ul style={{ marginTop: 4 }}>{p.constraints.map((c) => <li key={c}><Text code>{c}</Text></li>)}</ul>
          </>
        )}
        {p.examples?.length > 0 && (
          <>
            <Text strong>Examples</Text>
            {p.examples.map((e, i) => (
              <pre key={i} className="buddy-tech-example">{`Input:  ${show(e.input)}\nOutput: ${show(e.output)}`}</pre>
            ))}
          </>
        )}
        {p.schema ? (
          <>
            <Text strong>Tables (SQLite)</Text>
            <pre className="buddy-tech-example">{p.schema}</pre>
            <Text type="secondary">Write one SQL query (a SELECT). Each test builds these tables with its own rows.</Text>
          </>
        ) : p.functionName && (
          <Text type="secondary">Write <Text code>{p.functionName}({p.params?.join(', ')})</Text></Text>
        )}
      </div>
    </Card>
  );
}

function Results({ run }: { run: CodeRunResult }) {
  return (
    <div style={{ marginTop: 12 }}>
      <Title level={5} style={{ margin: '0 0 8px' }}>{run.passed}/{run.total} tests passed</Title>
      {run.error && (
        <Alert type="error" showIcon style={{ marginBottom: 8 }}
          message={<span style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>{run.error}</span>} />
      )}
      {run.cases?.length > 0 && (
        <Collapse size="small" items={run.cases.map((c, i) => ({
          key: i,
          label: (
            <Space>
              {c.passed ? <CheckCircleTwoTone twoToneColor="#52c41a" /> : <CloseCircleTwoTone twoToneColor="#ff4d4f" />}
              <span>{c.name || `Test ${i + 1}`}</span>
            </Space>
          ),
          children: (
            <pre className="buddy-tech-example">
              {`Input:    ${show(c.input)}\nExpected: ${show(c.expected)}\nOutput:   ${c.error || show(c.actual)}`}
            </pre>
          ),
        }))} />
      )}
    </div>
  );
}

export interface CodePanelHandle {
  /** Save now, before an answer about this code is sent. */
  flush: () => Promise<void>;
}

export const CodePanel = memo(forwardRef<CodePanelHandle, {
  sessionId: string;
  workspace: CodeWorkspace;
  disabled?: boolean;
  /** Typing counts as activity: Buddy must not take it as the end of an answer. */
  onTyping: (at: number) => void;
  /** "I'm finished": tells Buddy without having to say it. */
  onDone: () => void;
  /** Buddy is speaking or thinking, so it cannot take an answer now. */
  doneDisabled?: boolean;
}>(function CodePanel({ sessionId, workspace, disabled, onTyping, onDone, doneDisabled }, ref) {
  const { mode } = useThemeMode();
  const { problem } = workspace;
  const languages = problem.languages?.length ? problem.languages : ['python'];
  const starter = (lang: string) => problem.starterCode?.[lang] ?? '';
  const [language, setLanguage] = useState(() =>
    (languages.includes(workspace.language) ? workspace.language : languages[0]));
  const [code, setCode] = useState(() => workspace.code || starter(language));
  const [run, setRun] = useState(workspace.lastRun);
  const [running, setRunning] = useState(false);
  const [finishing, setFinishing] = useState(false);
  const [runError, setRunError] = useState<string>();
  const [saveError, setSaveError] = useState<string>();

  const latest = useRef({ language, code });
  const saved = useRef(workspace.code ? JSON.stringify(latest.current) : '');
  const drafts = useRef<Record<string, string>>({});
  const timer = useRef<number>();
  // One save at a time, so an older copy never lands after a newer one.
  const queue = useRef<Promise<void>>(Promise.resolve());

  const flush = useCallback(() => {
    window.clearTimeout(timer.current);
    queue.current = queue.current.then(async () => {
      const body = latest.current;
      const key = JSON.stringify(body);
      if (key === saved.current) return;
      try {
        await blueprintApi.saveCode(sessionId, { ...body, problemId: problem.id });
        saved.current = key;
        setSaveError(undefined);
      } catch (e) {
        setSaveError(errorMessage(e));
      }
    });
    return queue.current;
  }, [sessionId, problem.id]);

  useImperativeHandle(ref, () => ({ flush }), [flush]);
  // Not saved on unmount: by then the server may be on another problem.
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const onChange = useCallback((value: string) => {
    setCode(value);
    latest.current = { ...latest.current, code: value };
    onTyping(Date.now());
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => void flush(), SAVE_DEBOUNCE_MS);
  }, [flush, onTyping]);

  const switchLanguage = (next: string) => {
    drafts.current[language] = code;
    const nextCode = drafts.current[next] ?? starter(next);
    latest.current = { language: next, code: nextCode };
    setLanguage(next);
    setCode(nextCode);
    setRun(null);
    onTyping(Date.now());
    void flush();
  };

  const runTests = async () => {
    setRunning(true);
    setRunError(undefined);
    onTyping(Date.now());
    try {
      await flush();
      setRun(await blueprintApi.runCode(sessionId, { ...latest.current, problemId: problem.id }));
    } catch (e) {
      setRunError(errorMessage(e));
    } finally {
      setRunning(false);
      // Reading the results is still work on the code.
      onTyping(Date.now());
    }
  };

  const finish = async () => {
    setFinishing(true);
    await flush();
    setFinishing(false);
    onDone();
  };

  const extensions = useMemo(() => [
    language === 'python' ? python() : language === 'sql' ? sqlLanguage : javascript(),
    EditorView.lineWrapping,
  ], [language]);

  return (
    <>
      <Problem problem={problem} />
      <Card size="small"
        title={(
          <Select size="small" value={language} onChange={switchLanguage} disabled={disabled || running}
            options={languages.map((l) => ({ value: l, label: LANGUAGE_LABEL[l] ?? l }))} style={{ width: 120 }}
            aria-label="Language" />
        )}
        extra={(
          <Space>
            <Button type="primary" size="small" icon={<CaretRightOutlined />} loading={running} disabled={disabled}
              onClick={() => void runTests()}>
              Run tests
            </Button>
            <Button size="small" icon={<CheckOutlined />} loading={finishing} disabled={disabled || running || doneDisabled}
              onClick={() => void finish()}>
              I&apos;m finished
            </Button>
          </Space>
        )}>
        <CodeMirror value={code} height="280px" theme={mode === 'dark' ? 'dark' : 'light'} extensions={extensions}
          onChange={onChange} editable={!disabled} basicSetup={EDITOR_SETUP}
          aria-label="Code editor" />
        {saveError && <Alert style={{ marginTop: 8 }} type="warning" showIcon message={`Your code could not be saved: ${saveError}`} />}
        {runError && <Alert style={{ marginTop: 8 }} type="error" showIcon message={runError} />}
        {run && <Results run={run} />}
      </Card>
    </>
  );
}));
