/**
 * Buddy Tech shared workspace: the problem on the left, the editor and test
 * results on the right.
 *
 * Code reaches the server as debounced snapshots (3 s after the last
 * keystroke, plus on language change and before every run). The largest
 * paste since the previous snapshot rides along so reviewers can see it.
 * Typing is reported to the room through `onTyping` — typing counts as
 * activity, so Buddy never interrupts someone who is coding.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Card, Collapse, Empty, Select, Space, Tag, Tooltip, Typography } from 'antd';
import { BulbOutlined, CaretRightOutlined, CheckCircleTwoTone, CheckOutlined, CloseCircleTwoTone } from '@ant-design/icons';
import CodeMirror, { EditorView } from '@uiw/react-codemirror';
import { python } from '@codemirror/lang-python';
import { javascript } from '@codemirror/lang-javascript';
import { errorMessage } from '@/api/client';
import { techApi, type TechLanguage, type TechRunResult, type TechState } from '@/api/tech';
import { sqlLanguage } from '@/lib/sqlLanguage';
import { useThemeMode } from '@/theme';

const { Text, Title, Paragraph } = Typography;

const SNAPSHOT_DEBOUNCE_MS = 3000;
const SNAPSHOT_DEBOUNCE_NEAR_LIMIT_MS = 500;
const LANG_LABEL: Record<TechLanguage, string> = { python: 'Python', javascript: 'JavaScript', sql: 'SQL' };

const fmt = (v: unknown) => {
  const s = JSON.stringify(v);
  return s && s.length > 160 ? `${s.slice(0, 159)}…` : s;
};

export const TechProblemPanel: React.FC<{ state: TechState }> = ({ state }) => {
  const p = state.current.problem;
  if (!p) return null;
  return (
    <Card size="small" title={<Space wrap><span>{p.title}</span><Tag>{state.current.type}</Tag></Space>}>
      <Paragraph style={{ whiteSpace: 'pre-wrap' }}>{p.statement}</Paragraph>
      {p.constraints?.length > 0 && (
        <>
          <Text strong>Constraints</Text>
          <ul style={{ marginTop: 4 }}>
            {p.constraints.map((c) => (
              <li key={c}>
                <Text code>{c}</Text>
              </li>
            ))}
          </ul>
        </>
      )}
      {p.examples?.length > 0 && (
        <>
          <Text strong>Examples</Text>
          {p.examples.map((e, i) => (
            <pre key={i} className="buddy-tech-example">
              {`Input:  ${e.input}\nOutput: ${e.output}`}
            </pre>
          ))}
        </>
      )}
      {p.schema && (
        <>
          <Text strong>Tables (SQLite)</Text>
          <pre className="buddy-tech-example">{p.schema}</pre>
          <Text type="secondary">Write one SQL query (a SELECT). Each test builds these tables with its own rows.</Text>
        </>
      )}
      {p.functionName && !p.schema && (
        <Text type="secondary">
          Implement <Text code>{p.functionName}({p.params.join(', ')})</Text>
        </Text>
      )}
    </Card>
  );
};

export const TechEditor: React.FC<{
  sessionId: string;
  state: TechState;
  disabled?: boolean;
  onTyping: (at: number) => void;
  onHint: () => void;
  hintBusy?: boolean;
  /** "I'm finished" with this problem (saves the code first). */
  onDone?: () => void;
  doneBusy?: boolean;
  /** Buddy is speaking or thinking: a hint request would be dropped. */
  hintDisabled?: boolean;
}> = ({ sessionId, state, disabled, onTyping, onHint, hintBusy, hintDisabled, onDone, doneBusy }) => {
  const { mode } = useThemeMode();
  const cur = state.current;
  const problem = cur.problem;
  const languages = cur.languages?.length ? cur.languages
    : state.languages.length ? state.languages : (['python'] as TechLanguage[]);
  const [language, setLanguage] = useState<TechLanguage>(cur.language ?? languages[0]);
  const [code, setCode] = useState<string>('');
  const [run, setRun] = useState<TechRunResult | null>(null);
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  const drafts = useRef<Record<string, string>>({});
  const sectionRef = useRef(cur.sectionId);
  const pending = useRef<number | null>(null);
  const pasteMax = useRef(0);
  const keystrokes = useRef(0);
  const lastSent = useRef<string>('');

  // New section (or first mount / resume): restore the server copy, else starter code.
  useEffect(() => {
    sectionRef.current = cur.sectionId;
    const lang = cur.language ?? languages[0];
    setLanguage(lang);
    const initial = cur.code ?? problem?.starterCode?.[lang] ?? '';
    drafts.current = { [`${cur.sectionId}:${lang}`]: initial };
    setCode(initial);
    lastSent.current = cur.code ?? '';
    setRun(null);
    setRunError(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cur.sectionId, problem?.id]);

  const flush = useCallback(
    async (reason: 'debounce' | 'language' | 'final' = 'debounce', value?: string, lang?: TechLanguage) => {
      if (pending.current) {
        window.clearTimeout(pending.current);
        pending.current = null;
      }
      const body = value ?? drafts.current[`${sectionRef.current}:${lang ?? language}`] ?? code;
      if (reason === 'debounce' && body === lastSent.current) return;
      try {
        await techApi.snapshot(sessionId, {
          sectionId: sectionRef.current,
          language: lang ?? language,
          code: body,
          pasteChars: pasteMax.current,
          keystrokes: keystrokes.current,
          reason,
        });
        lastSent.current = body;
        pasteMax.current = 0;
        keystrokes.current = 0;
        setSaveError(null);
      } catch (e) {
        setSaveError(errorMessage(e));
      }
    },
    [code, language, sessionId]
  );

  useEffect(
    () => () => {
      if (pending.current) window.clearTimeout(pending.current);
    },
    []
  );

  const onChange = useCallback(
    (value: string) => {
      setCode(value);
      drafts.current[`${sectionRef.current}:${language}`] = value;
      keystrokes.current += 1;
      onTyping(Date.now());
      if (pending.current) window.clearTimeout(pending.current);
      // offline_plan 5.4: in the last minute save almost at once, so the code
      // stored when the section's time runs out is what was on screen.
      const wait = cur.minutesLeft <= 1 ? SNAPSHOT_DEBOUNCE_NEAR_LIMIT_MS : SNAPSHOT_DEBOUNCE_MS;
      pending.current = window.setTimeout(() => void flush('debounce', value), wait);
    },
    [cur.minutesLeft, flush, language, onTyping]
  );

  const switchLanguage = useCallback(
    (lang: TechLanguage) => {
      void flush('debounce');
      const key = `${sectionRef.current}:${lang}`;
      const next = drafts.current[key] ?? problem?.starterCode?.[lang] ?? '';
      drafts.current[key] = next;
      setLanguage(lang);
      setCode(next);
      setRun(null);
      void flush('language', next, lang);
    },
    [flush, problem]
  );

  const runTests = useCallback(async () => {
    setRunning(true);
    setRunError(null);
    try {
      await flush('debounce');
      setRun(await techApi.run(sessionId, { sectionId: sectionRef.current, language, code }));
    } catch (e) {
      setRunError(errorMessage(e));
    } finally {
      setRunning(false);
    }
  }, [code, flush, language, sessionId]);

  const finish = useCallback(async () => {
    await flush('final');
    onDone?.();
  }, [flush, onDone]);

  const extensions = useMemo(
    () => [
      language === 'python' ? python() : language === 'sql' ? sqlLanguage : javascript(),
      EditorView.lineWrapping,
      EditorView.domEventHandlers({
        paste: (ev) => {
          const n = ev.clipboardData?.getData('text')?.length ?? 0;
          if (n > pasteMax.current) pasteMax.current = n;
          return false;
        },
      }),
    ],
    [language]
  );

  if (!problem) return <Empty description="No problem in this section" />;
  return (
    <Card
      size="small"
      title={
        <Space wrap>
          <Select<TechLanguage>
            size="small"
            value={language}
            onChange={switchLanguage}
            disabled={disabled}
            options={languages.map((l) => ({ value: l, label: LANG_LABEL[l] }))}
            style={{ width: 130 }}
            aria-label="Language"
          />
          {cur.hintsUsed > 0 && <Tag color="gold">{cur.hintsUsed} hint{cur.hintsUsed > 1 ? 's' : ''}</Tag>}
        </Space>
      }
      extra={
        <Space>
          <Tooltip title="Asking for a hint is a normal part of the interview.">
            <Button size="small" icon={<BulbOutlined />} onClick={onHint} loading={hintBusy} disabled={disabled || hintDisabled}>
              Ask for a hint
            </Button>
          </Tooltip>
          <Button type="primary" size="small" icon={<CaretRightOutlined />} onClick={runTests} loading={running} disabled={disabled}>
            Run tests
          </Button>
          {onDone && (
            <Tooltip title="Tell Buddy you have finished this problem.">
              <Button size="small" icon={<CheckOutlined />} onClick={finish} loading={doneBusy} disabled={disabled || hintDisabled}>
                I&apos;m finished
              </Button>
            </Tooltip>
          )}
        </Space>
      }
    >
      <CodeMirror
        value={code}
        height="420px"
        theme={mode === 'dark' ? 'dark' : 'light'}
        extensions={extensions}
        onChange={onChange}
        editable={!disabled}
        basicSetup={{ tabSize: 4, autocompletion: false }}
        aria-label="Code editor"
      />
      {saveError && <Alert style={{ marginTop: 8 }} type="warning" showIcon message={`Your code could not be saved: ${saveError}`} />}
      {runError && <Alert style={{ marginTop: 8 }} type="error" showIcon message={runError} />}
      {run && (
        <div style={{ marginTop: 12 }}>
          <Space style={{ marginBottom: 8 }}>
            <Title level={5} style={{ margin: 0 }}>
              {run.errorKind === 'sandbox_error' ? 'Test results unavailable' : `${run.passed}/${run.total} tests passed`}
            </Title>
            <Text type="secondary">{run.runtimeMs} ms</Text>
          </Space>
          {run.errorKind && (
            <Alert
              type={run.errorKind === 'timeout' ? 'warning' : 'error'}
              showIcon
              style={{ marginBottom: 8 }}
              message={run.errorKind === 'sandbox_error' ? 'Code runner unavailable' :
                run.errorKind === 'timeout' ? 'Time limit exceeded' : run.errorKind.replace('_', ' ')}
              description={run.error}
            />
          )}
          <Collapse
            size="small"
            items={run.results.map((r) => ({
              key: r.idx,
              label: (
                <Space>
                  {r.passed ? <CheckCircleTwoTone twoToneColor="#52c41a" /> : <CloseCircleTwoTone twoToneColor="#ff4d4f" />}
                  <span>Test {r.idx + 1}</span>
                  <Text type="secondary">{r.runtimeMs} ms</Text>
                </Space>
              ),
              children: (
                <pre className="buddy-tech-example">
                  {`Input:    ${fmt(r.args)}\nExpected: ${fmt(r.expected)}\nOutput:   ${r.error ? r.error : fmt(r.actual)}${r.stdout ? `\nPrinted:  ${r.stdout}` : ''}`}
                </pre>
              ),
            }))}
          />
        </div>
      )}
    </Card>
  );
};
