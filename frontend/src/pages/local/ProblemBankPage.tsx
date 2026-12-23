/**
 * Buddy Tech problem bank: browse, verify, approve / retire, and edit or add
 * problems as JSON. Only `approved` problems are selected for interviews;
 * every save re-validates the entry and regenerates expected outputs from the
 * reference solution.
 */
import React, { useState } from 'react';
import { Alert, App, Button, Card, Descriptions, Drawer, Input, List, Modal, Space, Table, Tag, Typography } from 'antd';
import { CheckOutlined, EditOutlined, ExperimentOutlined, PlusOutlined, ReloadOutlined, StopOutlined } from '@ant-design/icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { errorMessage } from '@/api/client';
import { techApi, type TechBankProblem } from '@/api/tech';

const { Text, Paragraph, Title } = Typography;

const STATUS_COLOR: Record<string, string> = { approved: 'green', draft: 'gold', retired: 'default' };

const NEW_PROBLEM_TEMPLATE = {
  kind: 'coding',
  title: 'New problem',
  statement: 'Describe the task. Say exactly what the function receives and returns.',
  constraints: ['1 ≤ n ≤ 10^5'],
  examples: [{ input: 'nums = [1, 2, 3]', output: '6' }],
  difficulty: 2,
  topics: ['arrays'],
  levels: ['L3', 'L4'],
  expected_minutes: 20,
  optimal_complexity: { time: 'O(n)', space: 'O(1)' },
  clarifications: [
    { q: 'Can the input be empty?', a: 'No, it has at least one element.', keywords: ['empty'] },
    { q: 'Can values be negative?', a: 'Yes.', keywords: ['negative'] },
    { q: 'How large is the input?', a: 'Up to 100,000 numbers.', keywords: ['how large', 'size'] },
    { q: 'What should I return?', a: 'The sum as an integer.', keywords: ['return', 'output'] },
  ],
  hint_ladder: ['A guiding question (level 1).', 'A direction (level 2).', 'The technique (level 3).', 'The approach in words (level 4).'],
  follow_ups: [{ id: 'fu1', spoken: 'What if the data streamed in?', escalation: 2 }],
  rubric_anchors: {},
  pitfalls: [],
  signature: { python: 'solve', javascript: 'solve', params: ['nums'], compare: 'exact' },
  starter_code: { python: 'def solve(nums):\n    pass\n', javascript: 'function solve(nums) {\n}\n' },
  reference_solution: { approach: 'Single pass.', complexity: 'O(n) time, O(1) space', python: 'def solve(nums):\n    return sum(nums)\n' },
  tests: [
    { args: [[1, 2, 3]], visible: true },
    { args: [[-1, 1]], category: 'edge' },
    { args: [[5]], category: 'edge' },
    { args: [[2, 2, 2]] },
  ],
};

const ProblemDetail: React.FC<{ id: string; onEdit: (p: TechBankProblem) => void }> = ({ id, onEdit }) => {
  const { message } = App.useApp();
  const qc = useQueryClient();
  const { data: p, isLoading } = useQuery(['tech-problem', id], () => techApi.problem(id));
  const verify = useMutation(() => techApi.verifyProblem(id));
  const status = useMutation((s: 'draft' | 'approved' | 'retired') => techApi.setProblemStatus(id, s), {
    onSuccess: () => {
      qc.invalidateQueries(['tech-problem', id]);
      qc.invalidateQueries(['tech-problems']);
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  if (isLoading || !p) return <Text type="secondary">Loading…</Text>;
  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Space wrap>
        <Tag color={STATUS_COLOR[p.status]}>{p.status}</Tag>
        <Tag>{p.kind}</Tag>
        <Tag>difficulty {p.difficulty}</Tag>
        {p.levels.map((l) => <Tag key={l} color="blue">{l}</Tag>)}
        <Text type="secondary">used {p.exposureCount}×</Text>
      </Space>
      <Space wrap>
        <Button size="small" icon={<EditOutlined />} onClick={() => onEdit(p)}>Edit JSON</Button>
        {p.kind === 'coding' && (
          <Button size="small" icon={<ExperimentOutlined />} loading={verify.isLoading} onClick={() => verify.mutate()}>
            Verify reference solution
          </Button>
        )}
        {p.status !== 'approved' && <Button size="small" icon={<CheckOutlined />} onClick={() => status.mutate('approved')}>Approve</Button>}
        {p.status !== 'retired' && <Button size="small" danger icon={<StopOutlined />} onClick={() => status.mutate('retired')}>Retire</Button>}
      </Space>
      {verify.data && (
        <Alert
          type={verify.data.ok ? 'success' : 'error'}
          showIcon
          message={verify.data.ok ? 'Reference solution passes every test' : 'Reference solution fails some tests'}
          description={Object.entries(verify.data.results ?? {}).map(([lang, r]) => `${lang}: ${r.passed}/${r.total} in ${r.runtimeMs} ms${r.error ? ` (${r.error})` : ''}`).join(' · ')}
        />
      )}
      <Paragraph style={{ whiteSpace: 'pre-wrap' }}>{p.statement}</Paragraph>
      <Descriptions size="small" column={1} bordered>
        <Descriptions.Item label="Optimal">{p.optimalComplexity.time} time, {p.optimalComplexity.space} space</Descriptions.Item>
        <Descriptions.Item label="Topics">{p.topics.join(', ')}</Descriptions.Item>
        <Descriptions.Item label="Reference">{p.referenceSolution?.approach}</Descriptions.Item>
      </Descriptions>
      <Title level={5}>Clarification table</Title>
      <List size="small" bordered dataSource={p.clarifications} renderItem={(c) => (
        <List.Item><div><Text strong>{c.q}</Text><br />{c.a}<br /><Text type="secondary">keywords: {(c.keywords ?? []).join(', ')}</Text></div></List.Item>
      )} />
      <Title level={5}>Hint ladder</Title>
      <List size="small" bordered dataSource={p.hintLadder} renderItem={(h, i) => <List.Item><Tag color="gold">L{i + 1}</Tag>{h}</List.Item>} />
      <Title level={5}>Follow-ups</Title>
      <List size="small" bordered dataSource={p.followUps} renderItem={(f) => <List.Item><Tag>esc {f.escalation}</Tag>{f.spoken}</List.Item>} />
      {p.tests.length > 0 && (
        <>
          <Title level={5}>Tests</Title>
          <Table
            size="small"
            rowKey="idx"
            pagination={false}
            dataSource={p.tests}
            columns={[
              { title: '#', dataIndex: 'idx', width: 40 },
              { title: 'Visible', dataIndex: 'visible', width: 70, render: (v: boolean) => (v ? <Tag color="blue">visible</Tag> : <Tag>hidden</Tag>) },
              { title: 'Category', dataIndex: 'category', width: 80 },
              { title: 'Args', dataIndex: 'args', render: (a: unknown) => <Text code style={{ fontSize: 11 }}>{typeof a === 'string' ? a : JSON.stringify(a)}</Text> },
              { title: 'Expected', dataIndex: 'expected', render: (a: unknown) => <Text code style={{ fontSize: 11 }}>{typeof a === 'string' ? a : JSON.stringify(a)}</Text> },
            ]}
          />
        </>
      )}
    </Space>
  );
};

export const ProblemBankPage: React.FC = () => {
  const { message } = App.useApp();
  const qc = useQueryClient();
  const { data, isLoading, refetch } = useQuery(['tech-problems'], techApi.problems);
  const [open, setOpen] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ id: string; json: string } | null>(null);
  const save = useMutation(async () => {
    if (!editing) return null;
    const body = JSON.parse(editing.json);
    return techApi.saveProblem(editing.id, body);
  });

  const editExisting = (p: TechBankProblem) => {
    const { id: _id, exposureCount: _e, visibleTests: _v, hiddenTests: _h, ...rest } = p as TechBankProblem & { tests?: unknown };
    delete (rest as Record<string, unknown>).tests; // tests are regenerated only when you include them
    setEditing({ id: p.id, json: JSON.stringify(rest, null, 2) });
  };

  return (
    <Card
      title="Problem bank"
      extra={
        <Space>
          <Button icon={<ReloadOutlined />} onClick={() => refetch()} />
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setEditing({ id: '', json: JSON.stringify(NEW_PROBLEM_TEMPLATE, null, 2) })}>
            New problem
          </Button>
        </Space>
      }
    >
      <Paragraph type="secondary">
        Problems Buddy Tech chooses from. Selection is done in code: closest difficulty to the target level, never a problem the
        candidate has seen, lowest exposure first. Clarifications are answered verbatim, hints are spoken from the ladder, and
        expected outputs are computed from the reference solution when you save.
      </Paragraph>
      <Table
        size="small"
        rowKey="id"
        loading={isLoading}
        dataSource={data ?? []}
        onRow={(p) => ({ onClick: () => setOpen(p.id), style: { cursor: 'pointer' } })}
        columns={[
          { title: 'Title', dataIndex: 'title', render: (t: string, p) => <Space direction="vertical" size={0}><Text strong>{t}</Text><Text type="secondary" style={{ fontSize: 12 }}>{p.id}</Text></Space> },
          { title: 'Kind', dataIndex: 'kind', filters: ['coding', 'discussion', 'design', 'behavioral'].map((k) => ({ text: k, value: k })), onFilter: (v, p) => p.kind === v },
          { title: 'Difficulty', dataIndex: 'difficulty', sorter: (a, b) => a.difficulty - b.difficulty },
          { title: 'Levels', dataIndex: 'levels', render: (l: string[]) => l.map((x) => <Tag key={x}>{x}</Tag>) },
          { title: 'Topics', dataIndex: 'topics', render: (l: string[]) => l.slice(0, 3).join(', ') },
          { title: 'Tests (visible / hidden)', render: (_, p) => (p.kind === 'coding' ? `${p.visibleTests ?? 0} / ${p.hiddenTests ?? 0}` : '—') },
          { title: 'Used', dataIndex: 'exposureCount' },
          { title: 'Status', dataIndex: 'status', render: (s: string) => <Tag color={STATUS_COLOR[s]}>{s}</Tag> },
        ]}
      />
      <Drawer open={Boolean(open)} width={760} title={data?.find((p) => p.id === open)?.title} onClose={() => setOpen(null)} destroyOnClose>
        {open && <ProblemDetail id={open} onEdit={editExisting} />}
      </Drawer>
      <Modal
        open={Boolean(editing)}
        width={900}
        title={editing?.id ? `Edit ${editing.id}` : 'New problem'}
        okText="Save"
        confirmLoading={save.isLoading}
        onCancel={() => setEditing(null)}
        onOk={() =>
          save.mutate(undefined, {
            onSuccess: () => {
              message.success('Saved');
              qc.invalidateQueries(['tech-problems']);
              if (editing?.id) qc.invalidateQueries(['tech-problem', editing.id]);
              setEditing(null);
            },
            onError: (e) => message.error(e instanceof SyntaxError ? `Invalid JSON: ${e.message}` : errorMessage(e)),
          })
        }
        destroyOnClose
      >
        {editing && !editing.id && (
          <Input
            addonBefore="Problem id"
            placeholder="snake_case_id"
            style={{ marginBottom: 8 }}
            onChange={(e) => setEditing({ ...editing, id: e.target.value.trim() })}
          />
        )}
        <Text type="secondary">
          Include a <Text code>tests</Text> array to replace the tests (expected values are computed from{' '}
          <Text code>reference_solution.python</Text>). Leave it out to keep the current tests.
        </Text>
        <Input.TextArea
          rows={24}
          value={editing?.json}
          onChange={(e) => editing && setEditing({ ...editing, json: e.target.value })}
          style={{ fontFamily: 'monospace', fontSize: 12, marginTop: 8 }}
        />
      </Modal>
    </Card>
  );
};
