import type { ReactNode } from 'react';
import { Alert, Button, Card, Space, Spin, Tag, Typography } from 'antd';
import type { BlueprintPreview } from '@/api/blueprint';
import { DIFFICULTY_LABEL } from './setup';

const { Text } = Typography;

/** What the interview will look like with the present choices. */
export function PreviewCard({ preview, loading, failed, onRetry, problems, aiRule, lesson, children }: {
  preview?: BlueprintPreview;
  loading: boolean;
  failed?: string;
  onRetry: () => void;
  /** Problems that have no field of their own on the screen. */
  problems: string[];
  aiRule?: string;
  /** Learn mode: one idea instead of sections. */
  lesson?: boolean;
  children: ReactNode;
}) {
  return (
    <Card size="small" title={lesson ? 'Your lesson' : 'Your interview'} extra={loading && <Spin size="small" />}>
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        {failed && (
          <Alert type="error" showIcon message={failed} action={<Button size="small" onClick={onRetry}>Try again</Button>} />
        )}
        {lesson && (
          <Text>
            Buddy asks what you know, explains one idea with an example, and lets you explain it back.
            Then you try a small new problem. It takes about 10 minutes.
          </Text>
        )}
        {!lesson && preview?.sections?.length > 0 && (
          <div>
            {preview.sections.map((s, index) => (
              <div key={`${s.section}-${index}`} style={{
                display: 'flex', justifyContent: 'space-between', gap: 8, padding: '6px 0',
                borderBottom: '1px solid var(--buddy-border)',
              }}>
                <span>
                  <Text strong>{s.label}</Text> <Tag>{DIFFICULTY_LABEL[s.difficulty] ?? s.difficulty}</Tag>
                  {s.questions > 0 && (
                    <Text type="secondary">{s.questions} {s.questions === 1 ? 'question' : 'questions'}</Text>
                  )}
                </span>
                <Text style={{ whiteSpace: 'nowrap' }}>{s.minutes} min</Text>
              </div>
            ))}
            <div style={{ textAlign: 'right', paddingTop: 6 }}><Text strong>{preview.totalMinutes} min</Text></div>
          </div>
        )}
        {!lesson && preview?.dropped?.length > 0 && (
          <div>
            <Text strong>Left out</Text>
            {preview.dropped.map((d, index) => (
              <div key={`${d.section}-${index}`}><Text type="secondary">{d.label}: {d.reason}</Text></div>
            ))}
          </div>
        )}
        {aiRule && <Text type="secondary">AI rule: {aiRule}</Text>}
        {!lesson && preview?.warnings?.map((w) => <Alert key={w} type="warning" showIcon message={w} />)}
        {problems.map((p) => <Alert key={p} type="error" showIcon message={p} />)}
        {children}
      </Space>
    </Card>
  );
}
