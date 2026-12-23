/** Reviewers' approve / reject decisions next to Buddy's recommendation (switch `reviewer_tracking`). */
import React from 'react';
import { Alert, Card, Col, Empty, Row, Space, Statistic, Table, Tag, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api, errorMessage } from '@/api/client';
import type { ReviewerDecisions } from '@/api/types';

const { Text } = Typography;
type Item = ReviewerDecisions['interviews'][number];
const SAID: Record<Item['buddy'], string> = { advance: 'Advance', review: 'Review', do_not_advance: 'Do not advance' };
const OUTCOME: Record<Item['outcome'], [string, string]> = {
  overruled: ['Overruled', 'orange'],
  agreed: ['Agreed', 'green'],
  left_to_reviewer: ['Left to the reviewer', 'default'],
};

export const ReviewerDecisionsTab: React.FC = () => {
  const { data: r, error, isLoading } = useQuery(['reviewer-decisions'], api.reviewerDecisions);
  if (isLoading) return <Card loading />;
  if (!r) return <Alert type="error" showIcon message={errorMessage(error)} />;
  if (!r.on) return <Alert type="info" showIcon message="This is turned off" description={<Link to="/admin/features">Open Feature switches</Link>} />;
  if (!r.decided) return <Empty description="No approve or reject decisions yet. Make them on a session's page." />;
  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Alert
        type="info"
        showIcon
        message="How often reviewers overrule Buddy"
        description="Reviewers have already seen Buddy's result when they decide, so they agree more often than in the blind ratings. Use the blind ratings to judge how accurate Buddy is."
      />
      <Row gutter={16}>
        <Col xs={12} md={6}><Statistic title="Decisions" value={r.decided} /></Col>
        <Col xs={12} md={6}>
          <Statistic title="Buddy overruled" value={r.overruledRate == null ? '—' : `${Math.round(r.overruledRate * 100)}%`}
            suffix={<Text type="secondary" style={{ fontSize: 12 }}>{r.overruled} of {r.comparable}</Text>} />
        </Col>
        <Col xs={12} md={6}><Statistic title="Buddy too kind" value={r.rejectedAdvance} /></Col>
        <Col xs={12} md={6}><Statistic title="Buddy too strict" value={r.approvedNonAdvance} /></Col>
      </Row>
      {r.comparable < r.minSample && <Text type="secondary">Wait for about {r.minSample} decisions before you trust the percentage.</Text>}
      <Table<Item>
        size="small"
        rowKey="sessionId"
        scroll={{ x: 720 }}
        dataSource={r.interviews}
        columns={[
          { title: 'Interview', render: (_, i) => <Link to={`/admin/buddy/sessions/${i.sessionId}`}>{i.role ?? i.sessionId.slice(0, 8)}</Link> },
          { title: 'Buddy said', dataIndex: 'buddy', render: (v: Item['buddy']) => SAID[v] },
          { title: 'Reviewer said', dataIndex: 'reviewer', render: (v: Item['reviewer'], i) => `${SAID[v]} (#${i.reviewerId})` },
          { title: 'Result', dataIndex: 'outcome', render: (v: Item['outcome']) => <Tag color={OUTCOME[v][1]}>{OUTCOME[v][0]}</Tag> },
          { title: 'Notes', dataIndex: 'notes', render: (v) => v ?? '—' },
          { title: 'When', dataIndex: 'at', render: (v: string) => new Date(v).toLocaleString() },
        ]}
      />
    </Space>
  );
};
