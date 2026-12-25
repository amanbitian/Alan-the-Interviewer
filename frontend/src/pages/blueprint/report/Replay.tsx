/** Every question again: what was said, with the recording, why Buddy asked further, and what to do next. */
import { useState } from 'react';
import { Alert, Button, Card, Collapse, Input, Space, Spin, Tag, Typography } from 'antd';
import { useQueryClient } from '@tanstack/react-query';
import { withToken } from '@/api/client';
import { isScore, num, replayKey, reviewApi, type Replay, type ReplayLine, type ReplayQuestion } from './api';
import { MarksView } from './Marks';
import { Practise, useAction } from './Practise';

const { Text } = Typography;

export const questionAnchor = (id: string) => `question-${id}`;

function YourLine({ sessionId, line, canCorrect, onCorrected }: {
  sessionId: string; line: Extract<ReplayLine, { who: 'you' }>; canCorrect: boolean; onCorrected: () => Promise<unknown>;
}) {
  const cache = useQueryClient();
  const { busy, error, run } = useAction();
  const [text, setText] = useState<string>();
  const [noSound, setNoSound] = useState(false);
  const send = () => run('correct', async () => {
    await reviewApi.correct(sessionId, line.answerId, text);
    await Promise.all([cache.invalidateQueries(replayKey(sessionId)), onCorrected()]);
    setText(undefined);
  });
  return (
    <div>
      <Space wrap size={8}>
        <Text strong>You</Text>
        {line.unclear && <Tag color="warning">Not heard clearly</Tag>}
        {line.original !== null && <Tag>Corrected by you</Tag>}
      </Space>
      {text === undefined ? <div style={{ whiteSpace: 'pre-wrap' }}>{line.text}</div> : (
        <Input.TextArea aria-label="What you really said" autoSize={{ minRows: 3 }} maxLength={6000} value={text} disabled={!!busy}
          onChange={(e) => setText(e.target.value)} />
      )}
      {line.original !== null && <div><Text type="secondary">Buddy first heard: “{line.original}”</Text></div>}
      {line.heard.length > 0 && (
        <div><Text type="secondary">
          Worth checking: {line.heard.slice(0, 3).map((d) => `“${d.wrote || '(nothing)'}” may be “${d.heard || '(nothing)'}”`).join(', ')}
        </Text></div>
      )}
      {line.audio && !noSound && (
        <audio controls preload="none" src={withToken(line.audio)} onError={() => setNoSound(true)} style={{ height: 32, maxWidth: '100%', marginTop: 4 }} />
      )}
      {noSound && <div><Text type="secondary">This recording can’t be played.</Text></div>}
      {canCorrect && (text === undefined
        ? <div><Button type="link" size="small" style={{ padding: 0 }} onClick={() => setText(line.text)}>Buddy heard this wrongly</Button></div>
        : (
          <Space wrap style={{ marginTop: 8 }}>
            <Button type="primary" loading={!!busy} disabled={!text.trim() || text === line.text} onClick={send}>Save and score again</Button>
            <Button disabled={!!busy} onClick={() => setText(undefined)}>Cancel</Button>
            <Text type="secondary">
              {busy ? 'Buddy is scoring this question again. This can take up to two minutes.' : 'Only fix words Buddy got wrong. Both versions are kept.'}
            </Text>
          </Space>
        ))}
      {error && <Alert type="error" showIcon message={error} style={{ marginTop: 8 }} />}
    </div>
  );
}

function BuddyLine({ line }: { line: Extract<ReplayLine, { who: 'buddy' }> }) {
  return (
    <div>
      <Text strong>Buddy</Text>
      <div>{line.text}</div>
      {line.why && <div><Text type="secondary">Why: {line.why} {line.point}</Text></div>}
    </div>
  );
}

function Question({ sessionId, question, real, onCorrected }: {
  sessionId: string; question: ReplayQuestion; real: boolean; onCorrected: () => Promise<unknown>;
}) {
  const help = [question.hints > 0 && `${question.hints} ${question.hints === 1 ? 'hint' : 'hints'}`,
    question.explanations > 0 && `${question.explanations} ${question.explanations === 1 ? 'explanation' : 'explanations'}`].filter(Boolean);
  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      {question.reason && <Text type="secondary">Why you got this question: {question.reason}</Text>}
      {question.corrected && isScore(question.firstScore) && (
        <Text type="secondary">
          {real ? `First score: ${num(question.firstScore)}. ` : ''}Scored again after you corrected the transcript.
        </Text>
      )}
      {question.lines.map((line, index) => (
        line.who === 'buddy' ? <BuddyLine key={index} line={line} />
          : <YourLine key={index} sessionId={sessionId} line={line} canCorrect={isScore(question.score) || line.unclear} onCorrected={onCorrected} />
      ))}
      {question.code && (
        <div>
          <Text strong>Your code</Text>
          <pre style={{ margin: 0, padding: 8, overflowX: 'auto', background: 'var(--buddy-subtle)' }}>{question.code}</pre>
        </div>
      )}
      {help.length > 0 && <Text type="secondary">With {help.join(' and ')}, which lowers the score.</Text>}
      <MarksView marks={question} />
      {/* A new key after a correction: a stronger answer made from the wrong words must go. */}
      <Practise key={question.lines.map((line) => line.text).join('|')} sessionId={sessionId} question={question} />
    </Space>
  );
}

export function ReplayCard({ sessionId, replay, loading, open, onOpen, onCorrected }: {
  sessionId: string; replay?: Replay; loading: boolean; open: string[]; onOpen: (ids: string[]) => void; onCorrected: () => Promise<unknown>;
}) {
  if (loading) return <Card size="small" title="Question by question"><Spin size="small" /></Card>;
  if (!replay?.questions.length) return null;
  return (
    <Card size="small" title="Question by question">
      <Collapse size="small" ghost activeKey={open} onChange={(keys) => onOpen([keys].flat())} items={replay.questions.map((question) => ({
        key: question.id,
        label: (
          <div id={questionAnchor(question.id)}>
            <Text strong>{question.question || question.conceptLabel}</Text>
            <Space wrap size={8} style={{ display: 'flex' }}>
              <Text>{isScore(question.score) ? num(question.score) : 'Not scored'}</Text>
              {question.conceptLabel && <Tag>{question.conceptLabel}</Tag>}
              {question.familyLabel && <Tag>{question.familyLabel}</Tag>}
              {question.corrected && <Tag>Corrected</Tag>}
            </Space>
          </div>
        ),
        children: <Question sessionId={sessionId} question={question} real={replay.mode === 'real'} onCorrected={onCorrected} />,
      }))} />
    </Card>
  );
}
