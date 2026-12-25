/** What to do with one question: a stronger answer, another try, a new question, or say that the question is bad. */
import { useRef, useState } from 'react';
import { Alert, Button, Input, Space, Tag, Typography } from 'antd';
import { useQueryClient } from '@tanstack/react-query';
import { errorMessage } from '@/api/client';
import { isScore, num, replayKey, reviewApi, type ReplayQuestion, type Retry, type Transfer } from './api';
import { MarksView } from './Marks';

const { Text } = Typography;
const MAX_ANSWER = 6000;

/** One action at a time. A second click while it runs does nothing. */
export function useAction() {
  const running = useRef(false);
  const [busy, setBusy] = useState<string>();
  const [error, setError] = useState<string>();
  const run = async (name: string, work: () => Promise<unknown>) => {
    if (running.current) return;
    running.current = true;
    setBusy(name);
    setError(undefined);
    try {
      await work();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      running.current = false;
      setBusy(undefined);
    }
  };
  return { busy, error, run };
}

function AnswerBox({ label, busy, onSend, onCancel }: {
  label: string; busy: boolean; onSend: (text: string) => void; onCancel: () => void;
}) {
  const [text, setText] = useState('');
  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Input.TextArea aria-label={label} placeholder={label} autoFocus rows={5} maxLength={MAX_ANSWER} value={text} disabled={busy}
        onChange={(e) => setText(e.target.value)} />
      <Space wrap>
        <Button type="primary" loading={busy} disabled={!text.trim()} onClick={() => onSend(text)}>Check my answer</Button>
        <Button disabled={busy} onClick={onCancel}>Cancel</Button>
        {busy && <Text type="secondary">Buddy is reading it. This can take up to a minute.</Text>}
      </Space>
    </Space>
  );
}

function RetryResult({ retry }: { retry: Retry }) {
  const { scoreBefore, nowSaid, leftOut } = retry.changes;
  return (
    <div>
      <Text strong>Your new try: {isScore(scoreBefore) ? `${num(scoreBefore)} → ` : ''}{num(retry.score)}</Text>
      <div><Text type="secondary">Practice only. It does not change your skill map.</Text></div>
      {nowSaid.length > 0 && <div>New this time: {nowSaid.join(' ')}</div>}
      {leftOut.length > 0 && <div>Left out this time: {leftOut.join(' ')}</div>}
      <MarksView marks={{ ...retry, right: [], lessons: [] }} />
    </div>
  );
}

function TransferResult({ transfer }: { transfer: Transfer }) {
  return (
    <div>
      <Text strong>New question: {num(transfer.result.score)}</Text>
      <div><Text>{transfer.question}</Text></div>
      <div><Text type="secondary">
        {transfer.counted ? 'This one counts for your skill map.' : 'Memory is off for this interview, so this was not saved to your skill map.'}
      </Text></div>
      <MarksView marks={transfer.result} />
    </div>
  );
}

export function Practise({ sessionId, question }: { sessionId: string; question: ReplayQuestion }) {
  const cache = useQueryClient();
  const { busy, error, run } = useAction();
  const [open, setOpen] = useState<'retry' | 'bad'>();
  const [outline, setOutline] = useState(question.stronger);
  const [note, setNote] = useState('');
  const [reported, setReported] = useState(false);
  const refresh = () => cache.invalidateQueries(replayKey(sessionId));
  const stronger = question.stronger ?? outline;
  const lastTry = question.retries[question.retries.length - 1];
  const waiting = question.transfers.find((t) => !t.result);
  const answered = question.transfers.filter((t) => t.result);

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Space wrap>
        {question.can.stronger && !stronger && (
          <Button loading={busy === 'stronger'} onClick={() => run('stronger', async () => {
            setOutline(await reviewApi.stronger(sessionId, question.id));
          })}>Show a stronger answer</Button>
        )}
        {question.can.retry && <Button onClick={() => setOpen(open === 'retry' ? undefined : 'retry')}>Try again</Button>}
        {question.can.transfer && !waiting && (
          <Button loading={busy === 'transfer'} onClick={() => run('transfer', async () => {
            await reviewApi.transfer(sessionId, question.id);
            await refresh();
          })}>New question</Button>
        )}
        {question.ref && !reported && (
          <Button type="text" onClick={() => setOpen(open === 'bad' ? undefined : 'bad')}>Bad question</Button>
        )}
        {reported && <Text type="secondary">Thanks. This question will be checked.</Text>}
      </Space>
      {error && <Alert type="error" showIcon message={error} />}

      {stronger && (
        <div>
          <Text strong>{stronger.kind === 'answer' ? 'A stronger answer, from your own words' : 'Build a stronger answer'}</Text>
          <div style={{ whiteSpace: 'pre-wrap' }}>{stronger.text}</div>
        </div>
      )}
      {open === 'retry' && (
        <AnswerBox label="Answer the question again, in your own words" busy={busy === 'retry'} onCancel={() => setOpen(undefined)}
          onSend={(text) => run('retry', async () => {
            await reviewApi.retry(sessionId, question.id, text);
            await refresh();
            setOpen(undefined);
          })} />
      )}
      {lastTry && open !== 'retry' && <RetryResult retry={lastTry} />}
      {answered.map((t) => <TransferResult key={t.ref} transfer={t} />)}
      {waiting && (
        <div>
          <Space wrap size={8}>
            <Text strong>A question you have not seen</Text>
            <Tag>{waiting.conceptLabel}</Tag>
            {waiting.familyLabel && <Tag>{waiting.familyLabel}</Tag>}
          </Space>
          <div style={{ margin: '4px 0 8px' }}>{waiting.question}</div>
          <AnswerNew busy={busy === 'answer'} onSend={(text) => run('answer', async () => {
            await reviewApi.answerTransfer(sessionId, waiting.ref, text);
            await refresh();
          })} />
        </div>
      )}
      {open === 'bad' && (
        <Space direction="vertical" style={{ width: '100%' }}>
          <Input.TextArea aria-label="What is wrong with this question?" placeholder="What is wrong with this question?" autoFocus rows={2}
            maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
          <Button loading={busy === 'bad'} onClick={() => run('bad', async () => {
            await reviewApi.reportQuestion(question.ref, note.trim());
            setReported(true);
            setOpen(undefined);
          })}>Send</Button>
        </Space>
      )}
    </Space>
  );
}

/** The box for a new question opens on a click, so a long page does not fill up with empty boxes. */
function AnswerNew({ busy, onSend }: { busy: boolean; onSend: (text: string) => void }) {
  const [open, setOpen] = useState(false);
  return open
    ? <AnswerBox label="Your answer. The first one counts." busy={busy} onSend={onSend} onCancel={() => setOpen(false)} />
    : <Button type="primary" onClick={() => setOpen(true)}>Answer it</Button>;
}
