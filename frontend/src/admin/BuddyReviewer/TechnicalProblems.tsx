/**
 * Local-only: microphone and voice failures the candidate's browser reported
 * (`GET /api/local/sessions/:id/technical_problems`). Shown only when there were
 * any, so a short or odd interview is not mistaken for a poor candidate.
 */
import React from 'react';
import { Alert, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import type { TechnicalProblem } from '@/api/types';

const { Text } = Typography;
const MAX_TIMES = 5;

const when = (p: TechnicalProblem): string =>
  p.secondsIn == null
    ? new Date(p.at).toLocaleTimeString()
    : `${Math.floor(p.secondsIn / 60)}:${String(p.secondsIn % 60).padStart(2, '0')}`;

export const TechnicalProblems: React.FC<{ sessionId: string }> = ({ sessionId }) => {
  const { data } = useQuery(['buddy-technical-problems', sessionId], () => api.technicalProblems(sessionId), { retry: false });
  const problems = data?.problems ?? [];
  if (!problems.length) return null;

  const byLabel = new Map<string, TechnicalProblem[]>();
  problems.forEach((p) => byLabel.set(p.label, [...(byLabel.get(p.label) ?? []), p]));
  const areas = new Set(problems.map((p) => p.area));
  const what = areas.size > 1 ? 'microphone and voice' : areas.has('mic') ? 'microphone' : 'voice';

  return (
    <Alert
      style={{ marginTop: 12 }}
      type="warning"
      showIcon
      message={`This interview had ${what} problems`}
      description={
        <>
          <ul style={{ margin: '4px 0', paddingLeft: 20 }}>
            {[...byLabel].map(([label, list]) => (
              <li key={label}>
                {label}
                {list.length > 1 ? ` (${list.length} times)` : ''}{' '}
                <Text type="secondary">
                  at {list.slice(0, MAX_TIMES).map(when).join(', ')}
                  {list.length > MAX_TIMES ? '…' : ''}
                  {list[0].detail ? ` · ${list[0].detail}` : ''}
                </Text>
              </li>
            ))}
          </ul>
          <Text type="secondary">Equipment faults are never counted as the candidate's behaviour, but answers may be missing or cut short.</Text>
        </>
      }
    />
  );
};
