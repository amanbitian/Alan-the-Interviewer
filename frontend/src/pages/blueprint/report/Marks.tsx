/** What was right, missing or wrong in one answer. Used for the interview, a second try and a new question. */
import type { ReactNode } from 'react';
import { Space, Typography } from 'antd';
import { Link } from 'react-router-dom';
import type { Marks } from './api';

const { Text } = Typography;

function Block({ title, children }: { title: string; children: ReactNode }) {
  return <div><Text strong>{title}</Text><ul style={{ margin: 0, paddingInlineStart: 20 }}>{children}</ul></div>;
}

export function MarksView({ marks }: { marks: Pick<Marks, 'right' | 'missing' | 'wrong' | 'lessons'> }) {
  return (
    <Space direction="vertical" size="small" style={{ width: '100%' }}>
      {marks.right?.length > 0 && (
        <Block title="What was right">
          {marks.right.map((p) => <li key={p.point}>{p.point}{p.quote && <div><Text type="secondary">“{p.quote}”</Text></div>}</li>)}
        </Block>
      )}
      {marks.missing?.length > 0 && <Block title="What was missing">{marks.missing.map((point) => <li key={point}>{point}</li>)}</Block>}
      {marks.wrong?.length > 0 && (
        <Block title="What was wrong">
          {marks.wrong.map((claim) => <li key={claim.quote}><Text type="secondary">“{claim.quote}”</Text><div>{claim.why}</div></li>)}
        </Block>
      )}
      {marks.lessons?.length > 0 && (
        <Space wrap size={[16, 4]}>
          <Text strong>Study</Text>
          {marks.lessons.map((link) => <Link key={link.path} to={link.path}>{link.label}</Link>)}
        </Space>
      )}
    </Space>
  );
}
