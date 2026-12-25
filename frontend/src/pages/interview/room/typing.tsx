/** Typing an answer instead of speaking it, and "I'm finished" while coding. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Button, Input, Space, Typography } from 'antd';
import { CheckOutlined } from '@ant-design/icons';
import type { StartListening } from './listening';
import { KEYBOARD_NOISE_MS, type PendingSubmit } from './shared';
import type { Room } from './state';

const { Text } = Typography;

export function useTypedAnswers(
  room: Room,
  { startListening, submitAnswer, submitPayload }: {
    startListening: StartListening;
    submitAnswer: (finishAfterSubmit?: boolean) => Promise<void>;
    submitPayload: (p: PendingSubmit) => Promise<void>;
  },
) {
  const {
    phase, setCanContinuePrev, capture, currentTurn, ttsTimes, supersedeTarget, submitting, lastTypingAt,
  } = room;

  // ── typed answers (local addition) ─────────────────────────────────────────
  // When speaking is not possible (no microphone, a noisy room, a speech
  // difficulty) the candidate can type an answer. It goes through the same
  // route and is scored by the same standard; the report notes typed answers.
  const [typing, setTyping] = useState(false);
  const [typedText, setTypedText] = useState('');
  const typingStartedAt = useRef<Date>(new Date());

  const startTyping = useCallback(() => {
    if (phase !== 'listening' || submitting.current) return;
    capture.current?.cancel();     // stop listening so speech cannot end the turn meanwhile
    capture.current = null;
    typingStartedAt.current = new Date();
    setTyping(true);
  }, [phase]);

  const stopTyping = useCallback(() => {
    setTyping(false);
    setTypedText('');
    if (phase === 'listening' && !submitting.current) startListening();
  }, [phase, startListening]);

  // Buddy started speaking (a time limit, a re-ask): close the box; the answer was not sent.
  useEffect(() => {
    if (phase !== 'listening' && phase !== 'thinking') setTyping(false);
  }, [phase]);

  const sendTyped = useCallback(async (message?: string) => {
    const t = currentTurn.current;
    const text = (message ?? typedText).trim();
    if (!t || !text || submitting.current) return;
    const now = new Date();
    setTyping(false);
    setTypedText('');
    supersedeTarget.current = null;
    setCanContinuePrev(false);
    await submitPayload({
      result: {
        blob: new Blob([]), mimeType: '', transcript: text.slice(0, 4000),
        startedAt: typingStartedAt.current, endedAt: now, speechStartedAt: null, lastSpeechAt: null,
        stoppedAt: now, endKind: 'manual', noiseFloor: 0,
      },
      answeredTurn: t,
      tts: { ...ttsTimes.current },
      typed: true,
    });
  }, [submitPayload, typedText]);

  // Stable, so the microphone level (many updates a second) does not redraw the editor.
  const markTyping = useCallback((at: number) => { lastTypingAt.current = at; }, []);

  /** Blueprint coding: "I'm finished". Words said after the last keystroke are the answer itself. */
  const finishCode = useCallback(() => {
    const cap = capture.current;
    if (phase !== 'listening' || !cap || submitting.current) return;
    if ((cap.lastSpeechAtMs ?? 0) > lastTypingAt.current + KEYBOARD_NOISE_MS) {
      void submitAnswer();
      return;
    }
    const said = cap.transcript;
    cap.cancel();
    capture.current = null;
    typingStartedAt.current = new Date();
    void sendTyped(`${said} I have finished my code.`);
  }, [phase, sendTyped, submitAnswer]);

  const typedPanel = typing ? (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Input.TextArea autoFocus rows={4} maxLength={4000} showCount value={typedText}
        onChange={(e) => setTypedText(e.target.value)} placeholder="Type your answer here"
        onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) void sendTyped(); }} />
      <Space wrap>
        <Button type="primary" icon={<CheckOutlined />} disabled={!typedText.trim()} onClick={() => void sendTyped()}>
          Send answer
        </Button>
        <Button onClick={stopTyping}>Speak instead</Button>
        <Text type="secondary" style={{ fontSize: 12 }}>Ctrl+Enter sends. Typed answers are scored the same way.</Text>
      </Space>
    </Space>
  ) : null;

  return { typing, startTyping, markTyping, finishCode, typedPanel };
}
