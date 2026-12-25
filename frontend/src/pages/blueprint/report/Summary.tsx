/** The top of the report: four answers, and three signs that say how far to trust the result. */
import { Button, Card, Space, Tag, Typography } from 'antd';
import { Link } from 'react-router-dom';
import type { FourAnswer, Sign, Signs } from './api';

const { Text } = Typography;

const LEVEL: Record<Sign['level'], { colour?: string; label: string }> = {
  green: { colour: 'success', label: 'Good' },
  yellow: { colour: 'warning', label: 'Fair' },
  red: { colour: 'error', label: 'Weak' },
  grey: { label: 'Not measured' },
};
const SIGNS: { key: keyof Signs; name: string; asks: string }[] = [
  { key: 'coverage', name: 'Coverage', asks: 'Was enough asked?' },
  { key: 'agreement', name: 'Agreement', asks: 'Do two looks at your answers agree?' },
  { key: 'transcript', name: 'Transcript', asks: 'Did Buddy hear you well?' },
];

export function FourAnswers({ answers, onOpen }: { answers: FourAnswer[]; onOpen: (questionId: string) => void }) {
  if (!answers?.length) return null;
  return (
    <Card size="small" title="Four answers">
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        {answers.map((answer) => (
          <div key={answer.key}>
            <Text strong>{answer.question}</Text>
            <div><Text type="secondary">{answer.text}</Text></div>
            {answer.items.length > 0 && (
              <ul style={{ margin: '4px 0 0', paddingInlineStart: 20 }}>
                {answer.items.map((item) => (
                  <li key={item.label}>
                    {item.questionId
                      ? <Button type="link" size="small" style={{ padding: 0, height: 'auto' }} onClick={() => onOpen(item.questionId)}>{item.label}</Button>
                      : <Text>{item.label}</Text>}
                    {item.text && <Text>: {item.text}</Text>}
                    {item.quote && <div><Text type="secondary">“{item.quote}”</Text></div>}
                    {item.links.length > 0 && (
                      <Space wrap size={[16, 0]} style={{ display: 'flex' }}>
                        {item.links.map((link) => <Link key={link.path} to={link.path}>{link.label}</Link>)}
                      </Space>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
      </Space>
    </Card>
  );
}

export function ThreeSigns({ signs, onOpen, onCheck }: {
  signs?: Signs; onOpen: (questionId: string) => void; onCheck: (answerId: number) => void;
}) {
  if (!signs || !SIGNS.some(({ key }) => signs[key])) return null;
  return (
    <Card size="small" title="How sure is this result?">
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        {SIGNS.filter(({ key }) => signs[key]).map(({ key, name, asks }) => {
          const sign = signs[key];
          return (
            <div key={key}>
              <Space wrap size={8}>
                <Text strong>{name}</Text>
                <Tag color={LEVEL[sign.level]?.colour}>{LEVEL[sign.level]?.label ?? sign.level}</Tag>
                <Text type="secondary">{asks}</Text>
              </Space>
              <div><Text>{sign.text}</Text></div>
              {sign.offer && <div><Text strong>{sign.offer}</Text></div>}
              {sign.level !== 'green' && sign.check?.length > 0 && (
                <Button size="small" style={{ marginTop: 4 }} onClick={() => onCheck(sign.check[0])}>Check what Buddy heard</Button>
              )}
              {sign.questionId && (
                <Button size="small" style={{ marginTop: 4 }} onClick={() => onOpen(sign.questionId)}>Show this answer</Button>
              )}
            </div>
          );
        })}
        <Text type="secondary" style={{ fontSize: 12 }}>These signs do not prove that a score is right. They show where to look twice.</Text>
      </Space>
    </Card>
  );
}
