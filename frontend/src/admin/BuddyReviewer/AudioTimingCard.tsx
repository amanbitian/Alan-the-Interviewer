/**
 * Local-only: how long the candidate sat in silence before each of Buddy's
 * replies, and where that time went. Data comes from
 * `GET /api/local/sessions/:id/audio_timing` (the browser reports each reply
 * once it starts playing; the server adds its own share).
 */
import React from 'react';
import { Alert, Card, Space, Table, Tag, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import type { AudioTimingTurn } from '@/api/types';

const { Text } = Typography;

const sec = (ms?: number | null): string => (ms == null ? '—' : `${(ms / 1000).toFixed(1)} s`);

const VERDICT: Record<string, { color: string; label: string }> = {
  good: { color: 'green', label: 'Feels like a conversation' },
  slow: { color: 'gold', label: 'Noticeable pauses' },
  too_slow: { color: 'red', label: 'Pauses too long' },
  not_measured: { color: 'default', label: 'Not measured' },
};

export const AudioTimingCard: React.FC<{ sessionId?: string | null }> = ({ sessionId }) => {
  const { data, isLoading, isError } = useQuery(
    ['buddy-audio-timing', sessionId],
    () => api.audioTiming(sessionId as string),
    { enabled: Boolean(sessionId), retry: false }
  );
  if (!sessionId) return null;

  const summary = data?.summary;
  const verdict = VERDICT[summary?.verdict ?? 'not_measured'] ?? VERDICT.not_measured;
  const slowAbove = summary?.slowAboveMs ?? 6000;
  const goodBelow = summary?.goodBelowMs ?? 3000;
  const stt = data?.stt;

  return (
    <Card
      size="small"
      loading={isLoading}
      style={{ marginBottom: 16 }}
      title="Silence before Buddy replies"
      extra={<Tag color={verdict.color}>{verdict.label}</Tag>}
    >
      {isError && <Alert type="warning" showIcon message="Could not load the audio timing for this session." />}
      {data && (
        <Space direction="vertical" size="small" style={{ width: '100%' }}>
          <Space size={[8, 4]} wrap>
            <Tag color={stt?.provider === 'whisper' ? 'green' : 'gold'}>
              {stt?.provider === 'whisper'
                ? `Speech recognition: on this server (${stt?.model ?? 'Whisper'})`
                : "Speech recognition: the browser's online service"}
            </Tag>
            {summary && summary.totalSilence.count > 0 && (
              <Text>
                Median {sec(summary.totalSilence.medianMs)}, worst {sec(summary.totalSilence.maxMs)} over{' '}
                {summary.totalSilence.count} {summary.totalSilence.count === 1 ? 'reply' : 'replies'}.
                {summary.largestPartLabel ? ` Largest part: ${summary.largestPartLabel}.` : ''}
              </Text>
            )}
          </Space>
          {data.turns.length === 0 ? (
            <Text type="secondary">
              Nothing measured yet. Each reply is timed when the interview runs in a browser with a microphone.
            </Text>
          ) : (
            <Table<AudioTimingTurn>
              size="small"
              rowKey="interviewerTurnId"
              pagination={false}
              dataSource={data.turns}
              scroll={{ x: true }}
              columns={[
                { title: 'Reply (turn)', dataIndex: 'sequenceNum', width: 90 },
                {
                  title: 'Silence in total',
                  dataIndex: 'totalSilenceMs',
                  render: (v: number | null) => (
                    <Text strong type={v == null ? undefined : v > slowAbove ? 'danger' : v > goodBelow ? 'warning' : 'success'}>
                      {sec(v)}
                    </Text>
                  ),
                },
                { title: 'Waiting for the answer to end', dataIndex: 'endOfSpeechWaitMs', render: sec },
                { title: 'Speech recognition', dataIndex: 'sttLatencyMs', render: sec },
                { title: 'Model', dataIndex: 'brainProcessingMs', render: sec },
                { title: 'Voice starting', dataIndex: 'speechStartDelayMs', render: sec },
                {
                  title: 'Heard by',
                  dataIndex: 'transcriptSource',
                  render: (v: string | null) => (v === 'whisper' ? 'this server' : v === 'client' ? 'browser' : '—'),
                },
                {
                  title: "Buddy's voice",
                  dataIndex: 'voiceName',
                  render: (v: string | null, row) =>
                    v ? (
                      <Space size={4}>
                        <span>{v}</span>
                        {row.voiceLocal === false && <Tag color="gold">network</Tag>}
                      </Space>
                    ) : row.playbackVia === 'audio' ? (
                      'server audio'
                    ) : (
                      '—'
                    ),
                },
              ]}
            />
          )}
          <Text type="secondary" style={{ fontSize: 12 }}>
            Silence in total is from the candidate&apos;s last word to Buddy&apos;s first. Under {sec(goodBelow)} feels
            natural; over {sec(slowAbove)} feels broken.
          </Text>
        </Space>
      )}
    </Card>
  );
};

export default AudioTimingCard;
