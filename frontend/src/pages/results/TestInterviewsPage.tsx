import { useState } from 'react';
import { Alert, Button, Card, Empty, Input, Select, Skeleton, Space, Table, Tag } from 'antd';
import { useQuery } from '@tanstack/react-query';
import dayjs from 'dayjs';
import { Link, useNavigate } from 'react-router-dom';
import { errorMessage } from '@/api/client';
import { testInterviewsApi, type TestInterview } from '@/api/testInterviews';
import { PageHeader } from '@/components/PageHeader';

const COLOUR: Record<string, string> = { pass: 'success', borderline: 'warning', not_yet: 'error' };

export function ResultTag({ verdict, result }: Pick<TestInterview, 'verdict' | 'result'>) {
  return result ? <Tag color={COLOUR[verdict ?? '']}>{result}</Tag> : <Tag>Lesson, no score</Tag>;
}

/** Every interview of Buddy's own test runs, the newest run first. */
export default function TestInterviewsPage() {
  const navigate = useNavigate();
  const { data, error, isLoading, refetch } = useQuery(['test-interviews'], testInterviewsApi.runs);
  const [text, setText] = useState('');
  const [result, setResult] = useState<string>();
  const total = data?.reduce((n, run) => n + run.interviews.length, 0) ?? 0;
  const fits = (one: TestInterview) => (!result || (one.result ?? 'Lesson, no score') === result)
    && `${one.title} ${one.name} ${one.candidate} ${one.sections.join(' ')}`.toLowerCase().includes(text.trim().toLowerCase());
  const runs = (data ?? []).map((run) => ({ ...run, interviews: run.interviews.filter(fits) })).filter((run) => run.interviews.length);
  const results = [...new Set((data ?? []).flatMap((run) => run.interviews.map((one) => one.result ?? 'Lesson, no score')))];

  return (
    <div className="buddy-page">
      <PageHeader title="Test interviews"
        description="Whole interviews Buddy had with made-up candidates in its test runs. They don't count as sessions or progress." />
      {error ? <Alert type="error" showIcon message={errorMessage(error)}
        action={<Button size="small" onClick={() => void refetch()}>Try again</Button>} /> : null}
      {isLoading && <Skeleton active />}
      {data && total === 0 && <Card><Empty description="No test interviews on this computer yet" /></Card>}
      {total > 0 && (
        <Space wrap>
          <Input.Search allowClear placeholder="Search job, section or candidate" aria-label="Search" style={{ width: 280 }}
            onChange={(e) => setText(e.target.value)} />
          <Select allowClear placeholder="Any result" aria-label="Result" style={{ width: 200 }} value={result} onChange={setResult}
            options={results.map((value) => ({ value, label: value }))} />
        </Space>
      )}
      {total > 0 && !runs.length && <Card><Empty description="No interview fits this search" /></Card>}
      {runs.map((run) => (
        <Card key={run.run} size="small" title={run.about} extra={<span className="buddy-crumb">{dayjs(run.date).format('D MMM YYYY')}</span>}
          styles={{ body: { padding: 0 } }}>
          <Table<TestInterview> size="middle" rowKey="name" dataSource={run.interviews} pagination={false} scroll={{ x: 760 }}
            onRow={(one) => ({ style: { cursor: 'pointer' }, onClick: () => navigate(`/admin/test-interviews/${run.run}/${one.name}`) })}
            columns={[
              { title: 'Interview', key: 'title', width: '28%',
                render: (_, one) => <Link to={`/admin/test-interviews/${run.run}/${one.name}`} onClick={(e) => e.stopPropagation()}>{one.title}</Link> },
              { title: 'Candidate', dataIndex: 'candidate', width: '18%' },
              { title: 'Sections', key: 'sections', render: (_, one) => one.sections.join(', ') },
              { title: 'Answers', dataIndex: 'answers', width: 90, align: 'right' },
              { title: 'Result', key: 'result', width: 180, render: (_, one) => <ResultTag {...one} /> },
              { title: 'Score', key: 'score', width: 80, align: 'right', render: (_, one) => one.score?.toFixed(2) ?? '—' },
            ]} />
        </Card>
      ))}
    </div>
  );
}
