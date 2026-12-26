import React, { useState } from 'react';
import { App, Button, Card, Empty, InputNumber, List, Select, Space, Typography } from 'antd';
import { PlayCircleOutlined } from '@ant-design/icons';
import { useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { api, errorMessage } from '@/api/client';
import { startAsCandidate } from './startCandidate';
import { PageHeader } from '@/components/PageHeader';

const { Text } = Typography;

/** Candidate side entry: pick who you are and which assignment to take. */
export const StartInterviewPage: React.FC = () => {
  const { message } = App.useApp();
  const navigate = useNavigate();
  const [userId, setUserId] = useState<number | undefined>();
  const [manualTc, setManualTc] = useState<number | null>(null);
  const candidates = useQuery(['local-candidates'], api.listCandidates);
  const challenges = useQuery(['local-challenges'], api.listChallenges);
  const assignments = useQuery(['local-assignments', userId], () => api.listAssignments(userId), {
    enabled: !!userId,
  });
  const candidate = (candidates.data ?? []).find((c) => c.userId === userId);

  const go = async (trackChallengeId: number) => {
    if (!userId) return;
    try {
      navigate(await startAsCandidate(userId, trackChallengeId, candidate));
    } catch (e) {
      message.error(errorMessage(e));
    }
  };

  return (
    <Space direction="vertical" size="large" style={{ width: '100%', maxWidth: 860 }}>
      <PageHeader title="Assigned interviews"
        description="Choose a candidate, then start one of the interviews they were given under Assignments." />
      <Card size="small" title="1. Candidate">
        <Select
          showSearch
          placeholder="Select candidate"
          style={{ width: '100%' }}
          value={userId}
          onChange={setUserId}
          loading={candidates.isLoading}
          optionFilterProp="label"
          options={(candidates.data ?? []).map((c) => ({
            value: c.userId,
            label: `${c.fullName} <${c.email}>`,
          }))}
        />
      </Card>
      <Card size="small" title="2. Interview">
        {!userId ? (
          <Text type="secondary">Select a candidate first.</Text>
        ) : assignments.isLoading ? (
          <Text type="secondary">Loading…</Text>
        ) : (assignments.data ?? []).length === 0 ? (
          <Empty description="No assignments for this candidate" />
        ) : (
          <List
            dataSource={assignments.data ?? []}
            renderItem={(a) => (
              <List.Item
                actions={[
                  <Button
                    key="go"
                    type="primary"
                    icon={<PlayCircleOutlined />}
                    onClick={() => go(a.trackChallengeId)}
                  >
                    Start
                  </Button>,
                ]}
              >
                <List.Item.Meta
                  title={
                    (challenges.data ?? []).find((c) => c.challengeId === a.challengeId)?.challengeName ??
                    `Challenge #${a.challengeId}`
                  }
                  description={`Assignment ${a.trackChallengeId}`}
                />
              </List.Item>
            )}
          />
        )}
        <Space wrap style={{ display: 'flex', marginTop: 12 }}>
          <Text type="secondary">Or open an assignment by its number:</Text>
          <InputNumber aria-label="Assignment number" min={1} value={manualTc} onChange={(v) => setManualTc(v)} />
          <Button disabled={!userId || !manualTc} onClick={() => manualTc && go(manualTc)}>
            Open
          </Button>
        </Space>
      </Card>
    </Space>
  );
};
