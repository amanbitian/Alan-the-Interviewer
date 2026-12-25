import { useState, type ReactNode } from 'react';
import { Alert, Button, Card, Col, List, Radio, Row, Space, Spin, Table, Tag, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { errorMessage } from '@/api/client';
import { roomsApi } from '@/api/rooms';

const { Text } = Typography;
const percent = (share: number | null) => (share == null ? null : `${Math.round(share * 100)}%`);
const seconds = (ms: number | null) => (ms == null ? null : `${(ms / 1000).toFixed(1)} s`);
const SILENCE = { good: { color: 'green', label: 'Good' }, slow: { color: 'orange', label: 'Slow' }, too_slow: { color: 'red', label: 'Too slow' } };

/** One number. Without data it says so in grey: an empty week must not look like a perfect one. */
function Tile({ title, value, children }: { title: string; value: ReactNode; children?: ReactNode }) {
  return (
    <Col xs={24} sm={12} xl={6}>
      <Card size="small" style={{ height: '100%' }}>
        <Text type="secondary">{title}</Text>
        {value == null ? <div><Text type="secondary" style={{ fontSize: 18 }}>Not measured</Text></div>
          : <><div style={{ fontSize: 24 }}>{value}</div><Text type="secondary">{children}</Text></>}
      </Card>
    </Col>
  );
}

/** How good Buddy's own work was: scoring, hearing, speed, and the questions themselves. */
export default function QualityTab() {
  const [days, setDays] = useState(30);
  const { data, error, isLoading, refetch } = useQuery(['buddy-quality', days], () => roomsApi.quality(days), { keepPreviousData: true });
  if (isLoading) return <div style={{ padding: 24 }}><Spin /></div>;
  if (error || !data) {
    return <div style={{ padding: 24 }}><Alert type="error" showIcon message={errorMessage(error)}
      action={<Button size="small" onClick={() => void refetch()}>Try again</Button>} /></div>;
  }
  const { secondLook, transcript, backup, silence, failed, badQuestions, live, repeated, people } = data;
  return (
    <Space direction="vertical" size={16} style={{ width: '100%', padding: 24 }}>
      <Row justify="space-between" align="middle" gutter={[8, 8]}>
        <Col><Text type="secondary">{data.interviews} full interviews with a report in the last {data.days} days.</Text></Col>
        <Col>
          <Radio.Group value={days} onChange={(e) => setDays(e.target.value)} optionType="button" buttonStyle="solid"
            options={[7, 30, 90].map((d) => ({ value: d, label: `${d} days` }))} />
        </Col>
      </Row>
      <Row gutter={[16, 16]}>
        <Tile title="Scored answers" value={data.scoredAnswers} />
        <Tile title="Scored a second time" value={percent(secondLook.share)}>
          {secondLook.answers} answers{secondLook.differedShare != null && `, the two scores differed in ${percent(secondLook.differedShare)}`}
        </Tile>
        <Tile title="Answers not heard clearly" value={percent(transcript.doubt)}>
          On average per interview{transcript.differedShare != null && `. A second listen differed in ${percent(transcript.differedShare)} of ${transcript.listenedAgain}`}
        </Tile>
        <Tile title="Turns without the main model" value={backup.turns}>
          {percent(backup.share)} of {backup.allTurns} turns. The small model helped {backup.smallModel} times.
        </Tile>
        <Tile title="Silence before Buddy speaks" value={silence.typicalMs == null ? null : (
          <Space>{seconds(silence.typicalMs)}{silence.level && <Tag color={SILENCE[silence.level].color}>{SILENCE[silence.level].label}</Tag>}</Space>
        )}>
          Typical. Slow: {seconds(silence.slowMs)}, worst: {seconds(silence.worstMs)}, {silence.replies} replies.
        </Tile>
        <Tile title="Failed scorings" value={failed.interviews}>
          Of {failed.allInterviews} interviews{failed.answers != null && `. Single answers without a score: ${failed.answers}`}
        </Tile>
        <Tile title="Points heard while talking" value={percent(live.share)}>
          The same as in the report, for {live.points} points. A low number means Buddy asks about things people already said.
        </Tile>
        <Tile title="Interviews with a repeated question" value={repeated.interviews}>{percent(repeated.share)} of all, because nothing new was left</Tile>
        <Tile title="Buddy and people" value={people.buddy == null ? null : `${people.buddy} points apart`}>
          The two people are {people.eachOther} points apart.
        </Tile>
        <Tile title="Bad-question reports" value={badQuestions.reports}>About {badQuestions.questions} questions</Tile>
      </Row>
      {badQuestions.most.length > 0 && (
        <Card size="small" title="Most reported questions">
          <List size="small" dataSource={badQuestions.most} renderItem={(q) => <List.Item extra={<Tag>{q.reports}</Tag>}>{q.question}</List.Item>} />
        </Card>
      )}
      <Card size="small" title="Questions by label (now)">
        <Table size="small" pagination={false} rowKey="bank" dataSource={data.labels} scroll={{ x: true }} columns={[
          { title: 'Bank', dataIndex: 'title' },
          { title: 'Used in interviews', render: (_, row) => `${row.usable} of ${row.total}` },
          { title: 'Labels', render: (_, row) => <Space wrap>{row.labels.map((l) => <Tag key={l.key}>{l.label}: {l.count}</Tag>)}</Space> },
        ]} />
      </Card>
    </Space>
  );
}
