/**
 * Local-only: answers that a second listen understood differently
 * (`GET /api/local/sessions/:id/transcript_check`), so the reviewer knows which
 * recordings to play. Nothing is shown while the feature is off.
 */
import React from 'react';
import { Alert, Tag, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import type { TranscriptCheckResponse } from '@/api/types';

const { Text } = Typography;
const POLL_MS = 3000;

export const useTranscriptCheck = (sessionId: string) =>
  useQuery(['buddy-transcript-check', sessionId], () => api.transcriptCheck(sessionId), {
    retry: false,
    refetchInterval: (d) => (d?.state === 'running' ? POLL_MS : false),
  }).data;

const plural = (n: number) => `${n} answer${n === 1 ? '' : 's'}`;

export const TranscriptCheckNote: React.FC<{ check?: TranscriptCheckResponse }> = ({ check }) => {
  if (!check || check.state === 'off' || check.state === 'not_finished') return null;
  if (check.state === 'unavailable')
    return <Alert type="info" showIcon message="The transcript check needs speech recognition on this server, and that is off." />;
  if (check.state === 'running')
    return <Alert type="info" showIcon message={`Listening to the answers a second time: ${check.done} of ${check.total}`} />;
  const checked = check.total - check.unreadable;
  const missing = check.unreadable ? ` The recording of ${plural(check.unreadable)} could not be read.` : '';
  if (!checked) return <Alert type="info" showIcon message={`No spoken answers to check.${missing}`} />;
  return (
    <Alert
      type={check.answers.length ? 'warning' : 'success'}
      showIcon
      message={
        check.answers.length
          ? `${check.answers.length} of ${plural(checked)} may be written down wrong`
          : `The second listen agrees with ${checked === 1 ? 'the answer' : `all ${checked} answers`}`
      }
      description={`${check.answers.length ? 'Play the marked answers before you judge them. ' : ''}Both listens can make the same mistake, so this is a help and not proof.${missing}`}
    />
  );
};

export const DoubtfulAnswer: React.FC<{ check?: TranscriptCheckResponse; turnId: string }> = ({ check, turnId }) => {
  const found = check?.answers.find((a) => a.turnId === turnId);
  if (!found) return null;
  return (
    <div style={{ fontSize: 12 }}>
      <Tag color="orange">Play this answer</Tag>
      {found.differences.map((d, i) => (
        <Text key={i} type="secondary" style={{ fontSize: 12 }}>
          {i > 0 && '; '}
          written: “{d.wrote || 'nothing'}”, second listen: “{d.heard || 'nothing'}”
        </Text>
      ))}
      {found.more > 0 && <Text type="secondary" style={{ fontSize: 12 }}>; and {found.more} more</Text>}
    </div>
  );
};
