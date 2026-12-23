import React, { useState } from 'react';
import { App, Button, Card, Empty, InputNumber, List, Select, Space, Typography } from 'antd';
import { PlayCircleOutlined } from '@ant-design/icons';
import { useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { api, errorMessage } from '@/api/client';
import { startAsCandidate } from './startCandidate';

const { Title, Text, Paragraph } = Typography;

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
    <Space direction="vertical" size="large" style={{ width: '100%', maxWidth: 760 }}>
      <div>
        <Title level={4} style={{ marginBottom: 4 }}>
          Start an interview
        </Title>
        <Paragraph type="secondary" style={{ margin: 0 }}>
          Choose the candidate you are acting as, then one of their assigned Buddy interviews. Create
          candidates and assignments on the admin side first.
        </Paragraph>
      </div>
      <Card size="small" title="1. Who are you?">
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
      <Card size="small" title="2. Pick an interview">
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
                  description={`trackChallengeId ${a.trackChallengeId} · submitId ${a.submitId}`}
                />
              </List.Item>
            )}
          />
        )}
        <Space style={{ marginTop: 12 }}>
          <Text type="secondary">Or enter a trackChallengeId:</Text>
          <InputNumber min={1} value={manualTc} onChange={(v) => setManualTc(v)} />
          <Button disabled={!userId || !manualTc} onClick={() => manualTc && go(manualTc)}>
            Open
          </Button>
        </Space>
      </Card>
    </Space>
  );
};
