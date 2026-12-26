import React from 'react';
import {
  Alert,
  Badge,
  Button,
  Card,
  Col,
  Collapse,
  Descriptions,
  Empty,
  Row,
  Space,
  Switch,
  Table,
  Tag,
  Typography,
} from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import { useQuery } from '@tanstack/react-query';
import dayjs from 'dayjs';
import { api, errorMessage } from '@/api/client';
import type { LocalJob } from '@/api/types';
import { PageHeader } from '@/components/PageHeader';

const { Text } = Typography;

const JOB_STATUS_COLOR: Record<string, string> = {
  completed: 'green',
  done: 'green',
  succeeded: 'green',
  failed: 'red',
  error: 'red',
  running: 'blue',
  active: 'blue',
  queued: 'default',
  waiting: 'default',
  delayed: 'gold',
  retrying: 'orange',
};

function fmtTime(v: unknown): string {
  if (v == null || v === '') return '—';
  const d = typeof v === 'number' ? dayjs(v > 1e12 ? v : v * 1000) : dayjs(String(v));
  return d.isValid() ? d.format('MMM D, HH:mm:ss') : String(v);
}

export const HealthPage: React.FC = () => {
  const [auto, setAuto] = React.useState(true);
  const health = useQuery(['local-health'], api.health, { refetchInterval: auto ? 15000 : false });
  const jobs = useQuery(['local-jobs'], api.jobs, { refetchInterval: auto ? 5000 : false });
  const metrics = useQuery(['buddy-metrics'], api.metrics, { refetchInterval: auto ? 15000 : false });
  const selfCheck = useQuery(['buddy-self-check'], api.selfCheck, { enabled: false, retry: false });

  const h = health.data;
  const jobRows: LocalJob[] = Array.isArray(jobs.data)
    ? jobs.data
    : ((jobs.data as any)?.jobs ?? []);

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      <PageHeader title="System health" description="The programs and models Buddy needs, and its background jobs.">
        <Space>
          <Text type="secondary">Auto-refresh</Text>
          <Switch checked={auto} onChange={setAuto} size="small" />
          <Button
            icon={<ReloadOutlined />}
            onClick={() => {
              health.refetch();
              jobs.refetch();
              metrics.refetch();
            }}
          >
            Refresh
          </Button>
        </Space>
      </PageHeader>

      {health.error && (
        <Alert type="error" showIcon message="Backend health check failed" description={errorMessage(health.error)} />
      )}

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={12}>
          <Card size="small" title="LLM (brain)" loading={health.isLoading}>
            {h && (
              <Descriptions column={1} size="small">
                <Descriptions.Item label="Status">
                  {h.llm?.reachable ? (
                    <Badge status="success" text="reachable" />
                  ) : (
                    <Badge status="error" text="unreachable" />
                  )}
                </Descriptions.Item>
                <Descriptions.Item label="Base URL">
                  <Text code>{h.llm?.baseUrl}</Text>
                </Descriptions.Item>
                <Descriptions.Item label="Default model">
                  <Tag color={h.llm?.models?.includes(h.llm?.defaultModel) ? 'green' : 'orange'}>
                    {h.llm?.defaultModel ?? '—'}
                  </Tag>
                </Descriptions.Item>
                <Descriptions.Item label="Fast model">
                  <Tag color={h.llm?.models?.includes(h.llm?.fastModel) ? 'green' : 'orange'}>
                    {h.llm?.fastModel ?? '—'}
                  </Tag>
                </Descriptions.Item>
                <Descriptions.Item label="Available models">
                  <Space size={4} wrap>
                    {(h.llm?.models ?? []).length ? (
                      h.llm.models.map((m) => <Tag key={m}>{m}</Tag>)
                    ) : (
                      <Text type="secondary">none reported</Text>
                    )}
                  </Space>
                </Descriptions.Item>
                {h.llm?.runtime === 'amd_dual_gpu' &&
                  (['live', 'background'] as const).map((tier) => {
                    const lane = (h.llm as any).lanes?.[tier];
                    return (
                      <Descriptions.Item key={tier} label={tier === 'live' ? 'Live lane (GPU 1)' : 'Background lane (GPU 2)'}>
                        {lane ? (
                          <Space size={4} wrap>
                            <Tag color="green">{String(lane.lane)}</Tag>
                            <Text>{String(lane.model ?? 'model unknown')}</Text>
                            <Text type="secondary">
                              {String(lane.device ?? '')} · context {String(lane.contextWindow ?? '?')}
                            </Text>
                          </Space>
                        ) : (
                          <Tag color="red">not ready</Tag>
                        )}
                      </Descriptions.Item>
                    );
                  })}
              </Descriptions>
            )}
            {h && h.llm?.runtime === 'amd_dual_gpu' && (h.llm as any).error && (
              <Alert
                type="error"
                showIcon
                style={{ marginTop: 8 }}
                message={`AMD dual-GPU deployment is not ready: ${String((h.llm as any).error)}`}
              />
            )}
            {h && h.llm && !(h.llm.models ?? []).includes(h.llm.defaultModel) && h.llm.reachable && (
              <Alert
                type="warning"
                showIcon
                style={{ marginTop: 8 }}
                message="The default model is not in the server's model list — pull it (e.g. `ollama pull <model>`)."
              />
            )}
          </Card>
        </Col>
        <Col xs={24} lg={12}>
          <Card size="small" title="Speech" loading={health.isLoading}>
            {h && (
              <Descriptions column={1} size="small">
                <Descriptions.Item label="Speech recognition">
                  {h.stt?.provider === 'whisper' ? (
                    <Tag color="green">on this server (Whisper)</Tag>
                  ) : (
                    <Tag color="gold">browser — needs internet in Chrome</Tag>
                  )}
                </Descriptions.Item>
                {h.stt?.configuredProvider != null && (
                  <Descriptions.Item label="BUDDY_STT_PROVIDER">
                    <Tag>{String(h.stt.configuredProvider)}</Tag>
                  </Descriptions.Item>
                )}
                <Descriptions.Item label="Whisper installed">
                  {h.stt?.whisperAvailable ? <Tag color="green">yes</Tag> : <Tag>no</Tag>}
                </Descriptions.Item>
                {h.stt?.provider === 'whisper' && (
                  <Descriptions.Item label="Whisper model">
                    <Space size={4} wrap>
                      <Tag>{String(h.stt?.model ?? '—')}</Tag>
                      {h.stt?.modelError ? (
                        <Tag color="red">failed to load</Tag>
                      ) : h.stt?.modelLoaded ? (
                        <Tag color="green">loaded</Tag>
                      ) : (
                        <Tag color="gold">{h.stt?.modelLoading ? 'loading…' : 'not loaded yet'}</Tag>
                      )}
                      {h.stt?.modelError ? <Text type="danger">{String(h.stt.modelError)}</Text> : null}
                    </Space>
                  </Descriptions.Item>
                )}
                {h.stt?.provider === 'whisper' && (
                  <Descriptions.Item label="Vocabulary hint">
                    {h.stt?.vocabularyHint ? (
                      <Tag color="green">on — names from each interview plan</Tag>
                    ) : (
                      <Tag>off (BUDDY_WHISPER_VOCABULARY)</Tag>
                    )}
                  </Descriptions.Item>
                )}
                <Descriptions.Item label="TTS provider">
                  <Tag color="blue">{h.tts?.provider ?? '—'}</Tag>
                </Descriptions.Item>
                {h.codeRunner && (
                  <Descriptions.Item label="Code runner">
                    <Space wrap>
                      <Tag>{h.codeRunner.backend}</Tag>
                      {Object.entries(h.codeRunner.languages).map(([language, ready]) => (
                        <Tag key={language} color={ready ? 'green' : 'red'}>
                          {language} {ready ? 'ready' : 'unavailable'}
                        </Tag>
                      ))}
                    </Space>
                  </Descriptions.Item>
                )}
                {h.admission && (
                  <Descriptions.Item label="New interviews">
                    <Space wrap>
                      <Tag color={h.admission.ok ? 'green' : 'red'}>{h.admission.ok ? 'can start' : h.admission.reason?.replace(/_/g, ' ')}</Tag>
                      <Text type="secondary">{h.admission.active} of {h.admission.limit || '∞'} interview slots in use</Text>
                    </Space>
                  </Descriptions.Item>
                )}
                {h.offline && (
                  <Descriptions.Item label="Strict offline">
                    <Space wrap>
                      <Tag color={h.offline.installed ? 'green' : 'default'}>{h.offline.installed ? 'on: only this computer' : 'off (BUDDY_OFFLINE_STRICT)'}</Tag>
                      {h.offline.blocked > 0 && <Tag color="red">{h.offline.blocked} blocked (last: {h.offline.lastBlocked})</Tag>}
                    </Space>
                  </Descriptions.Item>
                )}
                <Descriptions.Item label="Browser speech APIs">
                  <Space size={4} wrap>
                    <Tag color={'speechSynthesis' in window ? 'green' : 'red'}>speechSynthesis</Tag>
                    <Tag
                      color={
                        (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition
                          ? 'green'
                          : 'red'
                      }
                    >
                      SpeechRecognition
                    </Tag>
                    <Tag color={typeof MediaRecorder !== 'undefined' ? 'green' : 'red'}>MediaRecorder</Tag>
                    <Tag color={(window as any).FaceDetector ? 'green' : 'default'}>FaceDetector</Tag>
                  </Space>
                </Descriptions.Item>
              </Descriptions>
            )}
          </Card>
        </Col>
        <Col span={24}>
          <Card size="small" title="Fraud stack (post-interview checks)" loading={health.isLoading}>
            {h?.fraudStack && (
              <Descriptions column={{ xs: 1, md: 2 }} size="small">
                <Descriptions.Item label="Tiered scoring">
                  <Tag color={h.fraudStack.tieredScoring ? 'green' : 'default'}>
                    {h.fraudStack.tieredScoring ? 'on' : 'off'}
                  </Tag>
                </Descriptions.Item>
                <Descriptions.Item label="Location check">
                  <Tag color={h.fraudStack.locationV2 ? 'green' : 'default'}>{h.fraudStack.locationV2 ? 'on' : 'off'}</Tag>
                </Descriptions.Item>
                <Descriptions.Item label="Reviewer scorecard">
                  <Tag color={h.fraudStack.scorecard ? 'green' : 'default'}>{h.fraudStack.scorecard ? 'on' : 'off'}</Tag>
                </Descriptions.Item>
                <Descriptions.Item label="Vision model">
                  {h.fraudStack.visionModel ? (
                    <Tag color="green">{h.fraudStack.visionModel}</Tag>
                  ) : (
                    <Text type="secondary">
                      not set — add <Text code>BUDDY_LLM_VISION_MODEL</Text> to switch on the three image checks
                    </Text>
                  )}
                </Descriptions.Item>
                <Descriptions.Item label="Image checks">
                  <Space size={4} wrap>
                    <Tag color={h.fraudStack.faceVerification ? 'green' : 'default'}>Face verification</Tag>
                    <Tag color={h.fraudStack.backgroundAnalysis ? 'green' : 'default'}>Background analysis</Tag>
                    <Tag color={h.fraudStack.screenRecordingAnalysis ? 'green' : 'default'}>
                      Screen recording analysis
                    </Tag>
                  </Space>
                </Descriptions.Item>
                <Descriptions.Item label="Face-match models">
                  <Space size={4} wrap>
                    <Tag color={h.fraudStack.faceModels.present ? 'green' : 'default'}>
                      {h.fraudStack.faceModels.present ? 'model files found' : 'model files not found'}
                    </Tag>
                    <Tag color={h.fraudStack.faceModels.runtimeInstalled ? 'green' : 'default'}>
                      {h.fraudStack.faceModels.runtimeInstalled ? 'runtime installed' : 'runtime not installed'}
                    </Tag>
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      {h.fraudStack.faceModels.directory}
                    </Text>
                  </Space>
                </Descriptions.Item>
                <Descriptions.Item label="Voice analysis">
                  <Space size={4} wrap>
                    <Tag color={h.fraudStack.voiceAnalysis.enabled ? 'green' : 'default'}>
                      {h.fraudStack.voiceAnalysis.enabled ? 'on' : 'off (no API key)'}
                    </Tag>
                    <Tag color={h.fraudStack.voiceAnalysis.ffmpegAvailable ? 'green' : 'default'}>
                      {h.fraudStack.voiceAnalysis.ffmpegAvailable ? 'ffmpeg found' : 'ffmpeg not found'}
                    </Tag>
                  </Space>
                </Descriptions.Item>
              </Descriptions>
            )}
          </Card>
        </Col>
        <Col span={24}>
          <Card size="small" title="Brain prompts" loading={health.isLoading}>
            {h && (
              <Space direction="vertical" style={{ width: '100%' }}>
                {(h.prompts?.missingKeys ?? []).length > 0 ? (
                  <Alert
                    type="error"
                    showIcon
                    message={`${h.prompts.missingKeys.length} required prompt key(s) have no active prompt`}
                    description={
                      <Space size={4} wrap>
                        {h.prompts.missingKeys.map((k) => (
                          <Tag key={k} color="red">
                            {k}
                          </Tag>
                        ))}
                      </Space>
                    }
                  />
                ) : (
                  <Alert type="success" showIcon message="All required prompt keys have an active prompt" />
                )}
                <div>
                  <Text type="secondary">Active keys: </Text>
                  <Space size={4} wrap>
                    {(h.prompts?.activeKeys ?? []).map((k) => (
                      <Tag key={k} color="green">
                        {k}
                      </Tag>
                    ))}
                  </Space>
                </div>
              </Space>
            )}
          </Card>
        </Col>
        <Col span={24}>
          <Card
            size="small"
            title={`Background jobs (${jobRows.length})`}
            extra={<Text type="secondary">in-process queue history — GET /api/local/jobs</Text>}
          >
            {jobs.error ? (
              <Text type="danger">{errorMessage(jobs.error)}</Text>
            ) : (
              <Table
                size="small"
                rowKey={(r, i) => String(r.id ?? r.jobId ?? i)}
                loading={jobs.isLoading}
                dataSource={[...jobRows].reverse()}
                pagination={{ pageSize: 15 }}
                scroll={{ x: 900 }}
                columns={[
                  { title: 'Queue', dataIndex: 'queue', render: (v) => <Tag>{v ?? '—'}</Tag> },
                  {
                    title: 'Job',
                    key: 'job',
                    render: (_, r) => (
                      <Space direction="vertical" size={0}>
                        <Text>{r.name ?? r.fn ?? '—'}</Text>
                        <Text type="secondary" style={{ fontSize: 11 }}>
                          {String(r.jobId ?? r.id ?? '')}
                        </Text>
                      </Space>
                    ),
                  },
                  {
                    title: 'Status',
                    dataIndex: 'status',
                    render: (v) => <Tag color={JOB_STATUS_COLOR[String(v)] ?? 'default'}>{v ?? '—'}</Tag>,
                  },
                  {
                    title: 'Attempts',
                    key: 'att',
                    render: (_, r) => `${r.attemptsMade ?? '—'} / ${r.attempts ?? '—'}`,
                  },
                  { title: 'Enqueued', dataIndex: 'enqueuedAt', render: fmtTime },
                  { title: 'Started', dataIndex: 'startedAt', render: fmtTime },
                  { title: 'Finished', dataIndex: 'finishedAt', render: fmtTime },
                  {
                    title: 'Error',
                    dataIndex: 'error',
                    render: (v) =>
                      v ? (
                        <Text type="danger" ellipsis={{ tooltip: String(v) }} style={{ maxWidth: 280 }}>
                          {String(v)}
                        </Text>
                      ) : (
                        '—'
                      ),
                  },
                ]}
              />
            )}
          </Card>
        </Col>
        <Col span={24}>
          <Collapse
            items={[
              {
                key: 'self',
                label: 'Buddy self-check (GET /api/buddy/_self-check)',
                extra: (
                  <Button
                    size="small"
                    loading={selfCheck.isFetching}
                    onClick={(e) => {
                      e.stopPropagation();
                      selfCheck.refetch();
                    }}
                  >
                    Run
                  </Button>
                ),
                children: selfCheck.error ? (
                  <Text type="danger">{errorMessage(selfCheck.error)}</Text>
                ) : selfCheck.data ? (
                  <Table
                    size="small"
                    rowKey="name"
                    pagination={false}
                    dataSource={selfCheck.data.probes}
                    columns={[
                      { title: 'Probe', dataIndex: 'name' },
                      {
                        title: 'Status',
                        dataIndex: 'status',
                        render: (v) => (
                          <Tag color={v === 'ok' ? 'green' : v === 'fail' ? 'red' : 'default'}>{v}</Tag>
                        ),
                      },
                      { title: 'Latency', dataIndex: 'latencyMs', render: (v) => `${v} ms` },
                      { title: 'Detail', dataIndex: 'detail', render: (v) => v ?? '—' },
                    ]}
                  />
                ) : (
                  <Text type="secondary">Click Run to probe the dependencies.</Text>
                ),
              },
              {
                key: 'metrics',
                label: 'Metrics snapshot (GET /api/buddy/_metrics)',
                children: metrics.data ? (
                  <pre
                    style={{
                      background: 'var(--buddy-subtle)',
                      padding: 12,
                      borderRadius: 6,
                      fontSize: 12,
                      maxHeight: 480,
                      overflow: 'auto',
                    }}
                  >
                    {JSON.stringify(metrics.data, null, 2)}
                  </pre>
                ) : metrics.error ? (
                  <Text type="danger">{errorMessage(metrics.error)}</Text>
                ) : (
                  <Empty />
                ),
              },
            ]}
          />
        </Col>
      </Row>
    </Space>
  );
};
