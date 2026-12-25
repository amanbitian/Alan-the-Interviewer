import { Card, Space, Tag, Typography } from 'antd';
import { Link } from 'react-router-dom';
import type { LearnReport as Report } from '@/api/blueprint';

const { Text, Paragraph } = Typography;

function Points({ title, points }: { title: string; points: string[] }) {
  if (!points.length) return null;
  return (
    <div>
      <Text strong>{title}</Text>
      <ul style={{ margin: '4px 0', paddingInlineStart: 20 }}>{points.map((p) => <li key={p}>{p}</li>)}</ul>
    </div>
  );
}

/** What was learned in Learn mode. There is no score: only a new question on another day counts as proof. */
export function LearnReport({ report }: { report: Report }) {
  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      {report.lessons.map((lesson) => (
        <Card key={lesson.label} title={lesson.label} extra={!lesson.finished && <Tag>Stopped early</Tag>}>
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            {lesson.idea && <div><Text strong>The idea</Text><div>{lesson.idea}</div></div>}
            <Points title="You explained" points={lesson.explained} />
            <Points title="Look at this again" points={lesson.stillOpen} />
            {lesson.problem && (
              <div>
                <Text strong>The small new problem</Text>
                <Paragraph type="secondary" style={{ margin: '4px 0' }}>{lesson.problem.question}</Paragraph>
                {lesson.problem.answered ? (
                  <>
                    <Points title="You used" points={lesson.problem.solved} />
                    <Points title="Still missing" points={lesson.problem.missing} />
                  </>
                ) : <Text type="secondary">Not answered.</Text>}
              </div>
            )}
            {lesson.pages.length > 0 && (
              <Text>
                Read more:{' '}
                {lesson.pages.map((p, index) => (
                  <span key={p.path}>{index > 0 && ', '}<Link to={p.path}>lesson {index + 1}</Link></span>
                ))}
              </Text>
            )}
          </Space>
        </Card>
      ))}
      <Text strong>{report.nextStep}</Text>
    </Space>
  );
}
