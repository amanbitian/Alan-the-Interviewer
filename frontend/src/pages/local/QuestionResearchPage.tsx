/**
 * Trending questions: search the web for recent interview questions for a
 * company and role, and browse what has been saved.
 *
 * Buddy stays offline until "Go live" is pressed. Each live search starts a
 * local SearXNG (DuckDuckGo as backup), reads a handful of public pages, saves
 * the questions it finds, and goes offline again when it finishes.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert, Button, Card, Col, Form, Input, InputNumber, List, Modal, Row, Select, Space, Switch, Table, Tag, Typography,
} from 'antd';
import { CloudOutlined, DisconnectOutlined, LinkOutlined } from '@ant-design/icons';
import { errorMessage } from '@/api/client';
import {
  researchApi, type ResearchRun, type ResearchStatus, type ResearchTarget, type TrendingQuestion,
} from '@/api/research';

const { Title, Text, Paragraph } = Typography;

const ROUND_COLOR: Record<string, string> = {
  coding: 'blue', system_design: 'purple', behavioral: 'green', technical: 'cyan', domain: 'gold', other: 'default',
};

export const QuestionResearchPage: React.FC = () => {
  const [status, setStatus] = useState<ResearchStatus | null>(null);
  const [runs, setRuns] = useState<ResearchRun[]>([]);
  const [active, setActive] = useState<ResearchRun | null>(null);
  const [targets, setTargets] = useState<ResearchTarget[]>([]);
  const [filter, setFilter] = useState<{ company?: string; role?: string }>({});
  const [questions, setQuestions] = useState<TrendingQuestion[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [form] = Form.useForm<{ company: string; role: string; count: number }>();
  const poll = useRef<number | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [st, rs, ts] = await Promise.all([researchApi.status(), researchApi.runs(), researchApi.targets()]);
      setStatus(st);
      setRuns(rs);
      setTargets(ts);
    } catch (e) {
      setError(errorMessage(e));
    }
  }, []);

  const loadQuestions = useCallback(async () => {
    try {
      setQuestions(await researchApi.questions(filter.company, filter.role));
    } catch (e) {
      setError(errorMessage(e));
    }
  }, [filter]);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => { void loadQuestions(); }, [loadQuestions]);

  // Follow the running search until it finishes.
  useEffect(() => {
    if (!active || active.status === 'done' || active.status === 'failed') return;
    poll.current = window.setInterval(async () => {
      try {
        const r = await researchApi.run(active.runId);
        setActive(r);
        if (r.status === 'done' || r.status === 'failed') {
          void refresh();
          setFilter({ company: r.company, role: r.role });
        }
      } catch {
        /* keep polling */
      }
    }, 2000);
    return () => { if (poll.current) window.clearInterval(poll.current); };
  }, [active, refresh]);

  const goLive = (values: { company: string; role: string; count: number }) => {
    Modal.confirm({
      title: 'Go online for this search?',
      icon: <CloudOutlined />,
      content: (
        <Paragraph style={{ marginBottom: 0 }}>
          Buddy will connect to the internet only for this search: it starts a local SearXNG search (DuckDuckGo if that
          is not available), reads up to 8 public pages about <b>{values.company}</b> {values.role} interviews, and
          saves the questions it finds. It goes offline again as soon as the search ends. Interviews keep working
          offline the whole time.
        </Paragraph>
      ),
      okText: 'Go live',
      onOk: async () => {
        setStarting(true);
        setError(null);
        try {
          setActive(await researchApi.start({ ...values, live: true }));
          void refresh();
        } catch (e) {
          setError(errorMessage(e));
        } finally {
          setStarting(false);
        }
      },
    });
  };

  const running = Boolean(active && (active.status === 'queued' || active.status === 'running'));
  const online = running || Boolean(status?.online);

  const columns = useMemo(() => [
    { title: 'Question', dataIndex: 'question', key: 'q', render: (q: string, r: TrendingQuestion) => (
      <Text type={r.hidden ? 'secondary' : undefined} delete={r.hidden}>{q}</Text>
    ) },
    { title: 'Round', dataIndex: 'roundType', key: 'round', width: 130,
      render: (v: string) => <Tag color={ROUND_COLOR[v] ?? 'default'}>{v.replace('_', ' ')}</Tag> },
    { title: 'Topic', dataIndex: 'topic', key: 'topic', width: 130 },
    { title: 'Level', dataIndex: 'difficulty', key: 'diff', width: 90 },
    { title: 'Mentions', dataIndex: 'mentions', key: 'mentions', width: 90, sorter: (a: TrendingQuestion, b: TrendingQuestion) => a.mentions - b.mentions },
    { title: 'Sources', key: 'src', width: 90, render: (_: unknown, r: TrendingQuestion) => (
      <Space direction="vertical" size={0}>
        {r.sources.slice(0, 3).map((s) => (
          <a key={s.url} href={s.url} target="_blank" rel="noreferrer noopener" title={s.title}><LinkOutlined /> page</a>
        ))}
      </Space>
    ) },
    { title: 'Use', key: 'use', width: 80, render: (_: unknown, r: TrendingQuestion) => (
      <Switch size="small" checked={!r.hidden} onChange={async (on) => {
        const updated = await researchApi.setHidden(r.id, !on);
        setQuestions((qs) => qs.map((q) => (q.id === updated.id ? updated : q)));
      }} />
    ) },
  ], []);

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      <Space align="center" style={{ justifyContent: 'space-between', width: '100%' }} wrap>
        <Title level={3} style={{ margin: 0 }}>Trending questions</Title>
        {online
          ? <Tag icon={<CloudOutlined />} color="processing">Online — searching</Tag>
          : <Tag icon={<DisconnectOutlined />}>Offline</Tag>}
      </Space>
      {error && <Alert type="error" showIcon closable message={error} onClose={() => setError(null)} />}
      {status && !status.liveEnabled && (
        <Alert type="info" showIcon message="Live search is switched off on this server (BUDDY_LIVE_RESEARCH=false)." />
      )}
      {status && status.liveEnabled && !status.dockerInstalled && !status.ddgsInstalled && (
        <Alert type="warning" showIcon
          message="No search is available: start Docker (for SearXNG) or install the backup with “pip install ddgs”." />
      )}

      <Row gutter={16}>
        <Col xs={24} lg={10}>
          <Card title="Find recent questions" size="small">
            <Form form={form} layout="vertical" initialValues={{ count: 20 }} onFinish={goLive} disabled={running}>
              <Form.Item name="company" label="Company" rules={[{ required: true, message: 'Enter a company' }]}>
                <Input placeholder="e.g. Google" maxLength={120} />
              </Form.Item>
              <Form.Item name="role" label="Role" rules={[{ required: true, message: 'Enter a role' }]}>
                <Input placeholder="e.g. Backend Engineer" maxLength={120} />
              </Form.Item>
              <Form.Item name="count" label="Questions wanted">
                <InputNumber min={5} max={60} />
              </Form.Item>
              <Button type="primary" htmlType="submit" icon={<CloudOutlined />} loading={starting || running}
                disabled={!status?.liveEnabled}>
                Go live and search
              </Button>
            </Form>
            <Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0, fontSize: 12 }}>
              “Trending” means recently mentioned on public pages; every question links to where it was found.
              Sites that need a login (Glassdoor, LinkedIn, Blind, LeetCode) are not read.
            </Paragraph>
          </Card>
        </Col>
        <Col xs={24} lg={14}>
          <Card title={active ? `Search: ${active.company} · ${active.role}` : 'Last searches'} size="small">
            {active ? (
              <>
                <Space wrap style={{ marginBottom: 8 }}>
                  <Tag color={active.status === 'done' ? 'green' : active.status === 'failed' ? 'red' : 'blue'}>{active.status}</Tag>
                  {active.backend && <Tag>{active.backend}</Tag>}
                  <Text>{active.pagesRead} pages · {active.questionsFound} questions ({active.questionsNew} new)</Text>
                </Space>
                {active.error && <Alert type="error" showIcon message={active.error} style={{ marginBottom: 8 }} />}
                <List size="small" style={{ maxHeight: 220, overflow: 'auto' }} dataSource={[...active.log].reverse()}
                  renderItem={(l) => <List.Item><Text type="secondary" style={{ fontSize: 12 }}>{l.msg}</Text></List.Item>} />
              </>
            ) : (
              <List size="small" dataSource={runs.slice(0, 6)} locale={{ emptyText: 'No searches yet' }}
                renderItem={(r) => (
                  <List.Item onClick={() => setActive(r)} style={{ cursor: 'pointer' }}>
                    <Space wrap>
                      <Tag color={r.status === 'done' ? 'green' : r.status === 'failed' ? 'red' : 'blue'}>{r.status}</Tag>
                      <Text>{r.company} · {r.role}</Text>
                      <Text type="secondary">{r.questionsFound} questions</Text>
                    </Space>
                  </List.Item>
                )} />
            )}
          </Card>
        </Col>
      </Row>

      <Card size="small" title="Saved questions (used offline by mock interviews)"
        extra={
          <Select allowClear placeholder="All companies and roles" style={{ minWidth: 260 }}
            value={filter.company ? `${filter.company}|${filter.role}` : undefined}
            onChange={(v?: string) => setFilter(v ? { company: v.split('|')[0], role: v.split('|')[1] } : {})}
            options={targets.map((t) => ({ value: `${t.company}|${t.role}`, label: `${t.company} · ${t.role} (${t.questions})` }))} />
        }>
        <Table rowKey="id" size="small" columns={columns} dataSource={questions} pagination={{ pageSize: 20 }} />
        <Paragraph type="secondary" style={{ fontSize: 12, marginBottom: 0 }}>
          To use them in a mock interview, set the challenge’s configuration to
          <Text code>{'"mock_interview": true, "question_bank": "trending", "trending": {"company": "…", "role": "…", "count": 10}'}</Text>
          (domain track) or give a technical <Text code>tech_discussion</Text> section <Text code>{'"questions": "trending"'}</Text>.
        </Paragraph>
      </Card>
    </Space>
  );
};
