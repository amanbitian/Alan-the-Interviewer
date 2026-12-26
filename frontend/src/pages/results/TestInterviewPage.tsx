import { Alert, Card, Collapse, Skeleton, Space, Tag, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import dayjs from 'dayjs';
import { Link, useParams } from 'react-router-dom';
import { errorMessage } from '@/api/client';
import { testInterviewsApi, type TestInterviewDetail } from '@/api/testInterviews';
import { PageHeader } from '@/components/PageHeader';
import { ResultTag } from './TestInterviewsPage';
import './transcript.css';

const { Text } = Typography;

function Conversation({ lines, goodbye }: Pick<TestInterviewDetail, 'lines' | 'goodbye'>) {
  let question = 0;
  return (
    <div className="ti-talk">
      {lines.map((line, index) => (
        <div key={index} className="ti-turn">
          {line.question !== null && (
            <div className="ti-question">
              <b>Question {(question += 1)}</b> {[line.section, line.skill].filter(Boolean).join(' · ')}
              {line.points.length > 0 && (
                <Collapse ghost size="small" items={[{
                  key: 'points', label: 'What a good answer shows',
                  children: <ul>{line.points.map((point) => <li key={point}>{point}</li>)}</ul>,
                }]} />
              )}
            </div>
          )}
          <div className="ti-line"><b>Buddy</b><p>{line.buddy}</p></div>
          <div className="ti-line ti-candidate"><b>Candidate</b>
            <div>
              <p>{line.candidate}</p>
              {line.shown.length > 0 && (
                <div className="ti-shown">Buddy noted:<ul>{line.shown.map((point) => <li key={point}>{point}</li>)}</ul></div>
              )}
            </div>
          </div>
        </div>
      ))}
      {goodbye && <div className="ti-line"><b>Buddy</b><p>{goodbye}</p></div>}
    </div>
  );
}

/** One test interview: the conversation on the left, its result and scores on the right. */
export default function TestInterviewPage() {
  const { run = '', name = '' } = useParams();
  const { data, error } = useQuery(['test-interview', run, name], () => testInterviewsApi.one(run, name));
  const back = <Link to="/admin/test-interviews">← Test interviews</Link>;
  if (error) return <div className="buddy-page">{back}<Alert type="error" showIcon message={errorMessage(error)} /></div>;
  if (!data) return <div className="buddy-page">{back}<Skeleton active paragraph={{ rows: 10 }} /></div>;
  return (
    <div className="buddy-page">
      {back}
      <PageHeader title={data.title}
        description={[data.candidate, data.level, `${data.answers} answers`, data.minutes ? `${Math.round(data.minutes)} min` : '',
          dayjs(data.finishedAt).format('D MMM YYYY, HH:mm')].filter(Boolean).join(' · ')} />
      <div className="ti-columns">
        <Card size="small" title="Transcript"><Conversation lines={data.lines} goodbye={data.goodbye} /></Card>
        <Space direction="vertical" size={16} className="ti-side">
          <Card size="small" title="Result">
            <Space direction="vertical" size={8}>
              <Space><ResultTag {...data} />{data.score !== null && <Text strong>{data.score.toFixed(2)} of 5</Text>}</Space>
              {data.why.map((why) => <Text key={why} type="secondary">{why}</Text>)}
            </Space>
          </Card>
          {data.scores.map((part) => (
            <Card key={part.section} size="small" title={part.section} extra={<Text strong>{part.score?.toFixed(2) ?? '—'}</Text>}>
              {part.items.map((item) => (
                <div key={item.label} className="ti-score">
                  <div><Text strong>{item.label}</Text><Tag>{item.score?.toFixed(2) ?? '—'}</Tag></div>
                  <Text type="secondary">{item.reason}</Text>
                </div>
              ))}
            </Card>
          ))}
        </Space>
      </div>
    </div>
  );
}
