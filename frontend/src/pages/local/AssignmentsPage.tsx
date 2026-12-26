import React, { useMemo, useState } from 'react';
import { App, Alert, Button, Card, Form, Input, Modal, Select, Space, Table, Tag, Tooltip, Typography } from 'antd';
import { EditOutlined, PlayCircleOutlined, ReloadOutlined, PlusOutlined, SendOutlined } from '@ant-design/icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { api, errorMessage } from '@/api/client';
import type { LocalAssignment, LocalDifficultyLayers } from '@/api/types';
import { startAsCandidate } from './startCandidate';
import { CodingTopicsSelect } from './CodingTopicsSelect';
import { groupedChallengeOptions } from '@/lib/roleGroups';
import { PageHeader } from '@/components/PageHeader';

const { Text } = Typography;

// Per-candidate difficulty (backend difficulty_layers.py). Leaving a layer on
// "Challenge default" keeps whatever the challenge says.
const LEVEL_OPTIONS = [
  { value: 'auto', label: 'Auto (from the job description)' },
  { value: 'easy', label: 'Easy' },
  { value: 'intermediate', label: 'Intermediate' },
  { value: 'hard', label: 'Hard' },
];
const CODING_OPTIONS = [
  { value: 'auto', label: 'Auto (from the job description)' },
  { value: 'L3', label: 'L3 · Entry' },
  { value: 'L4', label: 'L4 · Mid' },
  { value: 'L5', label: 'L5 · Senior' },
  { value: 'L6', label: 'L6 · Staff' },
];
const CODING_ROUND_OPTIONS = [
  { value: 'on', label: 'On' },
  { value: 'off', label: 'Off (no coding)' },
];
const LENGTH_OPTIONS = [15, 20, 30, 45, 60, 75, 90, 120].map((m) => ({
  value: m, label: m < 60 ? `${m} min` : m % 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m / 60} h`,
}));
const LAYER_FIELDS: { key: 'overall' | 'interview' | 'coding'; label: string; options: typeof LEVEL_OPTIONS; help: string }[] = [
  { key: 'overall', label: 'Overall', options: LEVEL_OPTIONS, help: 'Default for both rounds below' },
  { key: 'interview', label: 'Interview', options: LEVEL_OPTIONS, help: 'Spoken questions; overrides Overall' },
  { key: 'coding', label: 'Coding', options: CODING_OPTIONS, help: 'Coding round level; overrides Overall' },
];

/** Only the layers that were chosen; null clears a layer. */
function layersFrom(v: Record<string, unknown> | undefined): LocalDifficultyLayers {
  const out: LocalDifficultyLayers = {};
  for (const f of LAYER_FIELDS) (out as Record<string, unknown>)[f.key] = (v?.[f.key] as string | undefined) || null;
  out.codingTopics = (v?.codingTopics as string[] | undefined) ?? [];
  out.codingRound = (v?.codingRound as 'on' | 'off' | undefined) ?? null;
  out.durationMinutes = (v?.durationMinutes as number | undefined) ?? null;
  return out;
}

const TOPIC_LABELS: Record<string, string> = {};

const DifficultySelects: React.FC<{ prefix?: string; width?: number; topicsWidth?: number }> = ({ prefix, width = 190, topicsWidth }) => (
  <>
    {LAYER_FIELDS.map((f) => (
      <Form.Item key={f.key} name={prefix ? [prefix, f.key] : f.key} label={f.label} tooltip={f.help}>
        <Select allowClear placeholder="Challenge default" style={{ width }} options={f.options} />
      </Form.Item>
    ))}
    <Form.Item name={prefix ? [prefix, 'codingRound'] : 'codingRound'} label="Coding round"
      tooltip="On adds a short coding round to a spoken-only role; Off removes coding (a coding interview becomes a spoken technical screen). Empty = the challenge's setting.">
      <Select allowClear placeholder="Challenge default" style={{ width }} options={CODING_ROUND_OPTIONS} />
    </Form.Item>
    <Form.Item name={prefix ? [prefix, 'durationMinutes'] : 'durationMinutes'} label="Length"
      tooltip="How long this candidate's interview runs. Coding sections are rescaled; spoken interviews plan fewer or more questions and wrap up on time. Empty = the challenge's length.">
      <Select allowClear placeholder="Challenge default" style={{ width }} options={LENGTH_OPTIONS} />
    </Form.Item>
    <Form.Item name={prefix ? [prefix, 'codingTopics'] : 'codingTopics'} label="Coding topics"
      tooltip="Ask coding problems from these topics, the first listed first. Empty = the challenge's topics, or standard questions.">
      <CodingTopicsSelect width={topicsWidth ?? width * 1.6} placeholder="Challenge default (standard)" />
    </Form.Item>
  </>
);

const EffectiveDifficulty: React.FC<{ a: LocalAssignment }> = ({ a }) => {
  const e = a.effectiveDifficulty;
  if (!e) return <Text type="secondary">—</Text>;
  const own = a.difficulty && Object.values(a.difficulty).some((v) => (Array.isArray(v) ? v.length > 0 : Boolean(v)));
  return (
    <Space direction="vertical" size={0}>
      <Tooltip title={e.interviewSource ? `From: ${e.interviewSource}` : 'Not set: the planner uses its usual level'}>
        <Text>Interview: <Text strong>{e.interview ?? 'default'}</Text></Text>
      </Tooltip>
      {e.hasCodingRound ? (
        <Tooltip title={e.codingSource ? `From: ${e.codingSource}` : 'Not set: L4'}>
          <Text>Coding: <Text strong>{e.coding ?? 'L4'}</Text></Text>
        </Tooltip>
      ) : null}
      {e.hasCodingRound ? (
        <Text type="secondary" style={{ fontSize: 12 }}>
          Topics: {e.codingTopics?.length ? e.codingTopics.map((t) => TOPIC_LABELS[t] ?? t.replace(/_/g, ' ')).join(', ') : 'standard'}
          {e.codingTopics?.length && e.codingTopicsSource ? ` (${e.codingTopicsSource})` : ''}
        </Text>
      ) : (
        <Text type="secondary" style={{ fontSize: 12 }}>No coding round</Text>
      )}
      {e.durationMinutes ? (
        <Text type="secondary" style={{ fontSize: 12 }}>
          Length: {e.durationMinutes} min{e.durationSource === 'candidate' ? ' (candidate)' : ''}
        </Text>
      ) : null}
      {e.codingRoundSource === 'candidate' && (
        <Text type="secondary" style={{ fontSize: 12 }}>Coding round: {a.difficulty?.codingRound} (candidate)</Text>
      )}
      {own && <Tag color="blue" style={{ marginTop: 2 }}>set for this candidate</Tag>}
    </Space>
  );
};

export const AssignmentsPage: React.FC = () => {
  const { message } = App.useApp();
  const qc = useQueryClient();
  const [params] = useSearchParams();
  const initialUser = params.get('userId') ? Number(params.get('userId')) : undefined;
  const [filterUser, setFilterUser] = useState<number | undefined>(initialUser);
  const [form] = Form.useForm();
  const [editForm] = Form.useForm();
  const [editing, setEditing] = useState<LocalAssignment | null>(null);
  const [invite, setInvite] = useState<{ a: LocalAssignment; url: string; expiresAt: string | null; preparing: boolean } | null>(null);

  const candidates = useQuery(['local-candidates'], api.listCandidates);
  const challenges = useQuery(['local-challenges'], api.listChallenges);
  const assignments = useQuery(['local-assignments', filterUser], () => api.listAssignments(filterUser));

  const candById = useMemo(
    () => new Map((candidates.data ?? []).map((c) => [c.userId, c])),
    [candidates.data]
  );
  const chalById = useMemo(
    () => new Map((challenges.data ?? []).map((c) => [c.challengeId, c])),
    [challenges.data]
  );

  const create = useMutation(
    (v: { userId: number; challengeId: number; difficulty?: Record<string, unknown> }) =>
      api.createAssignment({ userId: v.userId, challengeId: v.challengeId, difficulty: layersFrom(v.difficulty) }), {
    onSuccess: (a) => {
      message.success(`Assigned — trackChallengeId ${a.trackChallengeId}`);
      qc.invalidateQueries(['local-assignments']);
    },
    onError: (e) => message.error(errorMessage(e)),
  });

  const saveDifficulty = useMutation(
    (v: { trackChallengeId: number; layers: LocalDifficultyLayers }) =>
      api.setAssignmentDifficulty(v.trackChallengeId, v.layers),
    {
      onSuccess: () => {
        message.success('Saved. It applies when this candidate starts the interview.');
        setEditing(null);
        qc.invalidateQueries(['local-assignments']);
      },
      onError: (e) => message.error(errorMessage(e)),
    }
  );

  const makeInvite = useMutation((a: LocalAssignment) => api.createInvite(a.trackChallengeId), {
    onSuccess: (r, a) => {
      setInvite({ a, url: `${window.location.origin}${r.path}`, expiresAt: r.expiresAt, preparing: r.preparation === 'queued' });
      qc.invalidateQueries(['local-assignments']);
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  const revoke = useMutation((a: LocalAssignment) => api.revokeInvite(a.trackChallengeId), {
    onSuccess: () => {
      message.success('Invite link revoked');
      qc.invalidateQueries(['local-assignments']);
    },
    onError: (e) => message.error(errorMessage(e)),
  });

  const openEdit = (a: LocalAssignment) => {
    setEditing(a);
    editForm.setFieldsValue({
      overall: a.difficulty?.overall ?? undefined,
      interview: a.difficulty?.interview ?? undefined,
      coding: a.difficulty?.coding ?? undefined,
      codingTopics: a.difficulty?.codingTopics ?? [],
      codingRound: a.difficulty?.codingRound ?? undefined,
      durationMinutes: a.difficulty?.durationMinutes ?? undefined,
    });
  };

  const start = async (userId: number, trackChallengeId: number) => {
    try {
      const url = await startAsCandidate(userId, trackChallengeId, candById.get(userId));
      window.open(url, '_blank', 'noopener');
    } catch (e) {
      message.error(`Could not log in as candidate: ${errorMessage(e)}`);
    }
  };

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      <PageHeader title="Assignments" description="Give a candidate an interview and send them their link." />
      <Card size="small" title="Assign a candidate to a challenge">
        <Form
          form={form}
          layout="inline"
          initialValues={{ userId: initialUser }}
          onFinish={(v) => create.mutate(v)}
          style={{ rowGap: 8 }}
        >
          <Form.Item name="userId" rules={[{ required: true, message: 'Pick a candidate' }]}>
            <Select
              showSearch
              placeholder="Candidate"
              style={{ width: 280 }}
              loading={candidates.isLoading}
              optionFilterProp="label"
              options={(candidates.data ?? []).map((c) => ({
                value: c.userId,
                label: `${c.fullName} <${c.email}> (#${c.userId})`,
              }))}
            />
          </Form.Item>
          <Form.Item name="challengeId" rules={[{ required: true, message: 'Pick a challenge' }]}>
            <Select
              showSearch
              placeholder="Challenge (type a role to search)"
              style={{ width: 440 }}
              listHeight={440}
              loading={challenges.isLoading}
              optionFilterProp="label"
              options={groupedChallengeOptions(challenges.data ?? [])}
            />
          </Form.Item>
          <DifficultySelects prefix="difficulty" width={170} />
          <Form.Item>
            <Button type="primary" htmlType="submit" icon={<PlusOutlined />} loading={create.isLoading}>
              Assign
            </Button>
          </Form.Item>
        </Form>
      </Card>

      <Space wrap>
        <Select
          allowClear
          showSearch
          placeholder="Filter by candidate"
          style={{ width: 280 }}
          value={filterUser}
          optionFilterProp="label"
          onChange={(v) => setFilterUser(v)}
          options={(candidates.data ?? []).map((c) => ({
            value: c.userId,
            label: `${c.fullName} (#${c.userId})`,
          }))}
        />
        <Button icon={<ReloadOutlined />} onClick={() => assignments.refetch()} />
      </Space>
      {assignments.error && <Text type="danger">{errorMessage(assignments.error)}</Text>}
      <Table
        rowKey="trackChallengeId"
        loading={assignments.isLoading}
        dataSource={assignments.data ?? []}
        columns={[
          { title: 'Track challenge', dataIndex: 'trackChallengeId', width: 130 },
          { title: 'Submit', dataIndex: 'submitId', width: 90 },
          {
            title: 'Candidate',
            dataIndex: 'userId',
            render: (id: number) => {
              const c = candById.get(id);
              return c ? (
                <Space direction="vertical" size={0}>
                  <Text strong>{c.fullName}</Text>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {c.email} · #{id}
                  </Text>
                </Space>
              ) : (
                `User #${id}`
              );
            },
          },
          {
            title: 'Challenge',
            dataIndex: 'challengeId',
            render: (id: number) => chalById.get(id)?.challengeName ?? `#${id}`,
          },
          { title: 'Job', dataIndex: 'jobId', width: 80, render: (v) => v ?? '—' },
          {
            title: 'Difficulty',
            key: 'difficulty',
            width: 210,
            render: (_, a: LocalAssignment) => (
              <Space align="start">
                <EffectiveDifficulty a={a} />
                <Tooltip title="Set this candidate's difficulty, coding round and length">
                  <Button size="small" icon={<EditOutlined />} onClick={() => openEdit(a)} />
                </Tooltip>
              </Space>
            ),
          },
          {
            title: '',
            key: 'start',
            width: 230,
            render: (_, a) => (
              <Space direction="vertical" size={4}>
                <Tooltip title="Logs in as this candidate (POST /api/local/login) and opens the candidate interview flow in a new tab">
                  <Button
                    type="primary"
                    ghost
                    icon={<PlayCircleOutlined />}
                    onClick={() => start(a.userId, a.trackChallengeId)}
                  >
                    Start interview as candidate
                  </Button>
                </Tooltip>
                <Space size={4} wrap>
                  <Tooltip title="A private link the candidate opens to take this interview (a new link replaces the old one)">
                    <Button size="small" icon={<SendOutlined />} loading={makeInvite.isLoading && makeInvite.variables?.trackChallengeId === a.trackChallengeId}
                      onClick={() => makeInvite.mutate(a)}>
                      {a.invite && a.invite.state !== 'revoked' && a.invite.state !== 'expired' ? 'New invite link' : 'Invite link'}
                    </Button>
                  </Tooltip>
                  {a.invite && (
                    <Tooltip title={a.invite.lastOpenedAt ? `Last opened ${new Date(a.invite.lastOpenedAt).toLocaleString()} · ${a.invite.openCount}×` : `Expires ${a.invite.expiresAt ? new Date(a.invite.expiresAt).toLocaleDateString() : ''}`}>
                      <Tag color={a.invite.state === 'opened' ? 'green' : a.invite.state === 'not opened' ? 'blue' : 'default'}>{a.invite.state}</Tag>
                    </Tooltip>
                  )}
                  {a.invite && (a.invite.state === 'opened' || a.invite.state === 'not opened') && (
                    <Button size="small" type="link" danger onClick={() => revoke.mutate(a)}>Revoke</Button>
                  )}
                </Space>
              </Space>
            ),
          },
        ]}
      />
      <Modal
        open={invite !== null}
        title="Invite link"
        footer={<Button type="primary" onClick={() => setInvite(null)}>Done</Button>}
        onCancel={() => setInvite(null)}
      >
        {invite && (
          <Space direction="vertical" style={{ width: '100%' }}>
            <Text>Send this link to {candById.get(invite.a.userId)?.fullName ?? 'the candidate'}. It opens their interview only, and works until {invite.expiresAt ? new Date(invite.expiresAt).toLocaleDateString() : 'it expires'} or you make a new one.</Text>
            <Input.TextArea readOnly autoSize value={invite.url} onFocus={(e) => e.target.select()} />
            {invite.preparing && <Text type="secondary">Buddy is preparing the questions now, so the candidate should not have to wait for them.</Text>}
            <Button onClick={() => navigator.clipboard?.writeText(invite.url).then(() => message.success('Link copied'))}>Copy link</Button>
            <Alert type="warning" showIcon message="This link is shown only once."
              description="Buddy stores only a fingerprint of it. The candidate's computer must be able to reach this Buddy (today it listens on this PC only)." />
          </Space>
        )}
      </Modal>
      <Modal
        open={editing !== null}
        title={editing ? `Interview settings for assignment #${editing.trackChallengeId}` : ''}
        okText="Save"
        confirmLoading={saveDifficulty.isLoading}
        onCancel={() => setEditing(null)}
        onOk={() =>
          editing &&
          saveDifficulty.mutate({ trackChallengeId: editing.trackChallengeId, layers: layersFrom(editForm.getFieldsValue()) })
        }
      >
        <Text type="secondary">
          Overall sets both rounds; Interview and Coding override it. Coding round turns coding on or off for this
          candidate, and Length sets how long the interview runs. Leave a field on “Challenge default” to use the
          challenge&apos;s setting. Changes apply to an interview that has not started yet.
        </Text>
        <Form form={editForm} layout="vertical" style={{ marginTop: 12 }}>
          <DifficultySelects width={320} topicsWidth={420} />
        </Form>
        {editing?.effectiveDifficulty && !editing.effectiveDifficulty.hasCodingRound && (
          <Text type="secondary" style={{ fontSize: 12 }}>No coding round for this candidate, so Coding and Coding topics have no effect. Set Coding round to On to add one.</Text>
        )}
      </Modal>
    </Space>
  );
};
