import React, { useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  DatePicker,
  Radio,
  Row,
  Space,
  Statistic,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
} from 'antd';
import { InfoCircleOutlined, ReloadOutlined } from '@ant-design/icons';
import moment, { type Dayjs as Moment } from 'dayjs';
import Chart from 'chart.js/auto';
import { CategoryScale } from 'chart.js';
import { Bar, Line } from 'react-chartjs-2';
import {
  usePostApiAdminBuddyMonitoringOverview,
  MonitoringOverviewResponseDtoData,
} from '@/api/compat';
import QualityTab from '@/pages/rooms/QualityTab';
import { PageHeader } from '@/components/PageHeader';

Chart.register(CategoryScale);

const { Title, Text } = Typography;
const { RangePicker } = DatePicker;

type RangePreset = '24h' | '7d' | '30d' | 'custom';

function presetRange(preset: RangePreset): [Moment, Moment] {
  const to = moment();
  if (preset === '24h') return [to.clone().subtract(1, 'day'), to];
  if (preset === '7d') return [to.clone().subtract(7, 'day'), to];
  return [to.clone().subtract(30, 'day'), to];
}

function fmtUsd(n: number | null | undefined): string {
  if (n == null) return '—';
  if (n < 0.01) return `$${n.toFixed(4)}`;
  if (n < 100) return `$${n.toFixed(2)}`;
  return `$${n.toFixed(0)}`;
}

function fmtPct(n: number | null | undefined): string {
  if (n == null) return '—';
  return `${(n * 100).toFixed(1)}%`;
}

function fmtNum(n: number | null | undefined): string {
  if (n == null) return '—';
  return n.toLocaleString();
}

function fmtSec(n: number | null | undefined): string {
  if (n == null) return '—';
  if (n < 60) return `${n.toFixed(0)}s`;
  const m = Math.floor(n / 60);
  const s = Math.round(n % 60);
  return `${m}m ${s}s`;
}

function fmtMs(n: number | null | undefined): string {
  if (n == null) return '—';
  if (n < 1000) return `${n}ms`;
  return `${(n / 1000).toFixed(2)}s`;
}

/**
 * Chart.js y-axis tick formatter for USD values. We supply this ourselves
 * because chart.js's default `LinearScale.numeric` auto-detects precision
 * from tick spacing — when every datapoint is a tiny dollar value (e.g.
 * $0.0042) it can ask Intl.NumberFormat for >20 fraction digits, which
 * throws `minimumFractionDigits value is out of range` and breaks the page.
 */
function usdTick(value: number | string): string {
  const n = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(n)) return String(value);
  if (n === 0) return '$0';
  if (Math.abs(n) < 0.01) return `$${n.toFixed(4)}`;
  if (Math.abs(n) < 100) return `$${n.toFixed(2)}`;
  return `$${n.toFixed(0)}`;
}

/** Same protective wrapper for millisecond axes. */
function msTick(value: number | string): string {
  const n = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(n)) return String(value);
  if (n >= 1000) return `${(n / 1000).toFixed(1)}s`;
  return `${Math.round(n)}ms`;
}

/** Header text + hover tooltip (info icon). Use for jargon-y column titles. */
function colHdr(label: string, hint: string): React.ReactNode {
  return (
    <Tooltip title={hint}>
      <span>
        {label}{' '}
        <InfoCircleOutlined style={{ color: '#8c8c8c', fontSize: 12 }} />
      </span>
    </Tooltip>
  );
}

const BuddyMonitoring: React.FC = () => {
  const [preset, setPreset] = useState<RangePreset>('7d');
  const [customRange, setCustomRange] = useState<[Moment, Moment]>(() =>
    presetRange('7d')
  );
  const [data, setData] = useState<MonitoringOverviewResponseDtoData | null>(
    null
  );
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [from, to] = useMemo<[Moment, Moment]>(() => {
    if (preset === 'custom') return customRange;
    return presetRange(preset);
  }, [preset, customRange]);

  const { mutate, isLoading } = usePostApiAdminBuddyMonitoringOverview({
    mutation: {
      onSuccess: (res) => {
        setData(res.data ?? null);
        setErrorMsg(null);
      },
      onError: (err: unknown) => {
        const msg =
          err instanceof Error
            ? err.message
            : (err as { message?: string })?.message || 'Failed to load';
        setErrorMsg(msg);
      },
    },
  });

  const refresh = React.useCallback(() => {
    mutate({
      data: {
        from: from.toISOString(),
        to: to.toISOString(),
      },
    });
  }, [mutate, from, to]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  return (
    <div style={{ paddingTop: 16 }}>
      <Row align="middle" justify="space-between" style={{ marginBottom: 16 }}>
        <Col>
          <Title level={5} style={{ margin: 0 }}>
            Overview
          </Title>
          <Text type="secondary">
            Cross-session operational health, cost, latency, and funnel.
          </Text>
        </Col>
        <Col>
          <Space>
            <Radio.Group
              value={preset}
              onChange={(e) => setPreset(e.target.value)}
              buttonStyle="solid"
            >
              <Radio.Button value="24h">24h</Radio.Button>
              <Radio.Button value="7d">7d</Radio.Button>
              <Radio.Button value="30d">30d</Radio.Button>
              <Radio.Button value="custom">Custom</Radio.Button>
            </Radio.Group>
            {preset === 'custom' && (
              <RangePicker
                showTime
                value={customRange}
                onChange={(vals) => {
                  if (vals && vals[0] && vals[1]) {
                    setCustomRange([vals[0], vals[1]]);
                  }
                }}
              />
            )}
            <Button
              icon={<ReloadOutlined />}
              onClick={refresh}
              loading={isLoading}
            >
              Refresh
            </Button>
          </Space>
        </Col>
      </Row>

      {errorMsg && (
        <Alert
          type="error"
          message="Failed to load monitoring data"
          description={errorMsg}
          style={{ marginBottom: 16 }}
        />
      )}

      <HeroTiles data={data} loading={isLoading} />
      <VoiceLatencySection data={data} />
      <CostSection data={data} />
      <FunnelSection data={data} />
      <LatencySection data={data} />
      <TokensSection data={data} />
      <FeedbackSection data={data} />
    </div>
  );
};
/**
 * Executive hero row — 4 tiles you should see first. Latency lives in the
 * dedicated Voice pipeline section below; keep the hero row focused on
 * completion, cost, duration, and in-flight volume.
 */
const HeroTiles: React.FC<{
  data: MonitoringOverviewResponseDtoData | null;
  loading: boolean;
}> = ({ data, loading }) => {
  const t = data?.tiles;
  const feedbackRate =
    t && t.sessionsCompleted
      ? (t.feedbackSubmittedCount ?? 0) / t.sessionsCompleted
      : 0;
  return (
    <Row gutter={[16, 16]} align="stretch" style={{ marginBottom: 16 }}>
      <HeroTile
        title="Completion"
        value={`${fmtNum(t?.sessionsCompleted)} / ${fmtNum(
          t?.sessionsStarted
        )}`}
        highlight={fmtPct(t?.completionRate)}
        secondary={`interviews started → completed · ${fmtPct(
          feedbackRate
        )} left feedback`}
        loading={loading}
      />
      <HeroTile
        title="Avg cost / interview"
        value={fmtUsd(t?.avgCostUsd)}
        highlight={`total ${fmtUsd(t?.totalCostUsd)}`}
        secondary=" "
        loading={loading}
      />
      <HeroTile
        title="Interview duration"
        value={`${fmtSec(t?.avgDurationSeconds ?? null)} avg`}
        highlight={`p75 ${fmtSec(t?.p75DurationSeconds ?? null)}`}
        secondary=" "
        loading={loading}
      />
      <HeroTile
        title="In progress"
        value={fmtNum(t?.sessionsInProgress)}
        secondary="sessions currently in an interview"
        loading={loading}
      />
    </Row>
  );
};

const HeroTile: React.FC<{
  title: string;
  value: React.ReactNode;
  highlight?: React.ReactNode;
  secondary?: string;
  loading?: boolean;
}> = ({ title, value, highlight, secondary, loading }) => (
  <Col xs={24} sm={12} md={12} lg={6} style={{ display: 'flex' }}>
    <Card size="small" loading={loading} style={{ width: '100%' }}>
      <div style={{ fontSize: 12, color: '#8c8c8c' }}>{title}</div>
      <div
        style={{
          fontSize: 24,
          fontWeight: 600,
          lineHeight: 1.2,
          marginTop: 4,
        }}
      >
        {value}
      </div>
      {highlight != null && (
        <div style={{ marginTop: 6 }}>
          <Tag color="blue" style={{ fontSize: 12 }}>
            {highlight}
          </Tag>
        </div>
      )}
      <Text
        type="secondary"
        style={{ fontSize: 12, minHeight: 18, display: 'block', marginTop: 4 }}
      >
        {secondary || ' '}
      </Text>
    </Card>
  </Col>
);

const Tile: React.FC<{
  title: string;
  value: React.ReactNode;
  secondary?: string;
  loading?: boolean;
}> = ({ title, value, secondary, loading }) => (
  <Col xs={24} sm={12} md={8} lg={6} style={{ display: 'flex' }}>
    <Card size="small" loading={loading} style={{ width: '100%' }}>
      {/* Use `formatter` so antd Statistic skips its Intl.NumberFormat path
          entirely — we pre-format every tile value (e.g. "$0.0042", "5m 33s")
          and a formatted-string value sent to the default path can crash with
          "minimumFractionDigits out of range". */}
      <Statistic title={title} value={0} formatter={() => value} />
      <Text
        type="secondary"
        style={{ fontSize: 12, minHeight: 18, display: 'block' }}
      >
        {secondary || ' '}
      </Text>
    </Card>
  </Col>
);

const FunnelSection: React.FC<{
  data: MonitoringOverviewResponseDtoData | null;
}> = ({ data }) => {
  const funnel = data?.funnel ?? [];
  const instrumented = funnel.filter((s) => s.instrumented);
  const peak = Math.max(1, ...instrumented.map((s) => s.count));

  const dropoffs = funnel.map((stage, i) => {
    if (i === 0 || !stage.instrumented) return null;
    // find previous instrumented stage with count > 0
    let prev = null;
    for (let j = i - 1; j >= 0; j--) {
      if (funnel[j].instrumented && funnel[j].count > 0) {
        prev = funnel[j];
        break;
      }
    }
    if (!prev || prev.count === 0) return null;
    return stage.count / prev.count;
  });

  return (
    <Card title="Funnel" style={{ marginBottom: 16 }} size="small">
      <Table
        size="small"
        rowKey="key"
        pagination={false}
        dataSource={funnel}
        columns={[
          {
            title: 'Stage',
            dataIndex: 'label',
            render: (label: string, row) =>
              row.instrumented ? (
                label
              ) : (
                <Space>
                  {label}
                  <Tag color="orange">not instrumented</Tag>
                </Space>
              ),
          },
          {
            title: 'Count',
            dataIndex: 'count',
            align: 'right',
            width: 100,
            render: (c: number, row) => (row.instrumented ? fmtNum(c) : '—'),
          },
          {
            title: 'Bar',
            render: (_, row) => {
              if (!row.instrumented) return null;
              const w = (row.count / peak) * 100;
              return (
                <div
                  style={{
                    width: `${w}%`,
                    background: '#1890ff',
                    height: 12,
                    borderRadius: 2,
                  }}
                />
              );
            },
          },
          {
            title: 'Drop-off',
            align: 'right',
            width: 120,
            render: (_, _row, idx) => {
              const r = dropoffs[idx];
              if (r == null) return '—';
              const pct = r * 100;
              // >100% flags a data anomaly (later stage exceeds earlier one)
              // — instrumentation gap or emit-order drift. Red so it's visible.
              const color =
                pct > 100
                  ? 'red'
                  : pct >= 80
                  ? 'green'
                  : pct >= 50
                  ? 'orange'
                  : 'red';
              return <Tag color={color}>{`${pct.toFixed(1)}%`}</Tag>;
            },
          },
        ]}
      />
    </Card>
  );
};

const CostSection: React.FC<{
  data: MonitoringOverviewResponseDtoData | null;
}> = ({ data }) => {
  const breakdown = data?.costBreakdown ?? [];
  const trend = data?.costTrend ?? [];
  const byJob = data?.costByJob ?? [];

  // Roll surfaces into brain / voice / recording supermetrics. Excludes the
  // TOTAL row (would double-count).
  const supermetrics = useMemo(() => {
    let brain = 0;
    let voice = 0;
    let recording = 0;
    breakdown.forEach((row) => {
      if (!row.surface || row.surface === 'TOTAL') return;
      if (row.surface.startsWith('brain:')) brain += row.totalCostUsd ?? 0;
      else if (row.surface.startsWith('voice:')) voice += row.totalCostUsd ?? 0;
      else if (row.surface.startsWith('recording:'))
        recording += row.totalCostUsd ?? 0;
    });
    return { brain, voice, recording, total: brain + voice + recording };
  }, [breakdown]);

  const trendData = useMemo(
    () => ({
      labels: trend.map((p) => p.date),
      datasets: [
        {
          label: 'Total $',
          data: trend.map((p) => p.totalCostUsd),
          borderColor: '#1890ff',
          backgroundColor: 'rgba(24,144,255,0.15)',
          tension: 0.3,
          yAxisID: 'y',
        },
        {
          label: 'Avg $/session',
          data: trend.map((p) => p.avgCostPerSession),
          borderColor: '#52c41a',
          backgroundColor: 'rgba(82,196,26,0.15)',
          tension: 0.3,
          yAxisID: 'y1',
        },
      ],
    }),
    [trend]
  );

  return (
    <Card title="Cost" style={{ marginBottom: 16 }} size="small">
      <Row gutter={[16, 16]} align="stretch" style={{ marginBottom: 16 }}>
        <Tile
          title="Brain (LLM)"
          value={fmtUsd(supermetrics.brain)}
          secondary={`${fmtPct(
            supermetrics.total ? supermetrics.brain / supermetrics.total : 0
          )} of total`}
        />
        <Tile
          title="Voice (STT + TTS)"
          value={fmtUsd(supermetrics.voice)}
          secondary={`${fmtPct(
            supermetrics.total ? supermetrics.voice / supermetrics.total : 0
          )} of total`}
        />
        <Tile
          title="Recording (RTK)"
          value={fmtUsd(supermetrics.recording)}
          secondary={`${fmtPct(
            supermetrics.total ? supermetrics.recording / supermetrics.total : 0
          )} of total`}
        />
        <Tile title="Total" value={fmtUsd(supermetrics.total)} secondary=" " />
      </Row>
      <Title level={5}>Breakdown</Title>
      <Table
        size="small"
        rowKey="surface"
        pagination={false}
        dataSource={breakdown}
        columns={[
          {
            title: colHdr(
              'Surface',
              'brain:* = reasoning LLM call types from alan_llm_calls. voice:stt_audio_input_minutes = candidate speech transcribed by gpt-4o-transcribe (audio-token billing). voice:tts_synthesis_chars = assistant speech generated by the configured TTS provider (per-character estimate). voice:rtk_video_minutes = Cloudflare RealtimeKit video. voice:rtk_recording_minutes = recording at 2× video minutes. TOTAL = sum of all rows.'
            ),
            dataIndex: 'surface',
          },
          {
            title: colHdr(
              'Calls / Minutes',
              'For brain:* rows this is the LLM call count. For voice:* rows it is total minutes (candidate-speech, assistant-speech, or session) across all sessions in the window.'
            ),
            dataIndex: 'callsOrUnits',
            align: 'right',
            render: fmtNum,
          },
          {
            title: colHdr(
              'Input tok',
              'Sum of input_tokens on alan_llm_calls for this call type. Includes cached tokens.'
            ),
            dataIndex: 'inputTokens',
            align: 'right',
            render: fmtNum,
          },
          {
            title: colHdr(
              'Cached tok',
              'Sum of cache_read_input_tokens — the portion served from prompt cache at the reduced rate.'
            ),
            dataIndex: 'cachedTokens',
            align: 'right',
            render: fmtNum,
          },
          {
            title: colHdr(
              'Output tok',
              'Sum of output_tokens generated by the model for this call type.'
            ),
            dataIndex: 'outputTokens',
            align: 'right',
            render: fmtNum,
          },
          {
            title: colHdr(
              'Avg $/session',
              'Total cost of this surface ÷ count of sessions created in the window. Use the TOTAL row to compare against the headline "Avg cost / interview" tile.'
            ),
            dataIndex: 'avgCostPerSession',
            align: 'right',
            render: fmtUsd,
          },
          {
            title: colHdr(
              'Total $',
              'Total USD cost for this surface across the date window.'
            ),
            dataIndex: 'totalCostUsd',
            align: 'right',
            render: (v: number, row) => (
              <Text strong={row.surface === 'TOTAL'}>{fmtUsd(v)}</Text>
            ),
          },
        ]}
      />

      <Title level={5} style={{ marginTop: 24 }}>
        Trend
      </Title>
      <div style={{ height: 240 }}>
        <Line
          data={trendData}
          options={{
            maintainAspectRatio: false,
            interaction: { mode: 'index', intersect: false },
            scales: {
              y: {
                type: 'linear',
                position: 'left',
                title: { display: true, text: 'Total $' },
                // Chart.js auto-computes tick precision from spacing — when
                // all values are tiny ($0.0042 etc.) it can request >20
                // fraction digits, which crashes Intl.NumberFormat. Cap it.
                ticks: { callback: usdTick },
              },
              y1: {
                type: 'linear',
                position: 'right',
                title: { display: true, text: 'Avg $/session' },
                grid: { drawOnChartArea: false },
                ticks: { callback: usdTick },
              },
            },
          }}
        />
      </div>

      <Title level={5} style={{ marginTop: 24 }}>
        Cost by job
      </Title>
      <Table
        size="small"
        rowKey={(r) => String(r.jobId ?? 'unknown')}
        pagination={{ pageSize: 10 }}
        dataSource={byJob}
        columns={[
          {
            title: 'Job ID',
            dataIndex: 'jobId',
            render: (v: number | null) => (v == null ? '—' : v),
          },
          {
            title: 'Started',
            dataIndex: 'sessionsStarted',
            align: 'right',
            render: fmtNum,
          },
          {
            title: 'Completed',
            dataIndex: 'sessionsCompleted',
            align: 'right',
            render: fmtNum,
          },
          {
            title: 'In progress',
            dataIndex: 'sessionsInProgress',
            align: 'right',
            render: fmtNum,
          },
          {
            title: 'Avg $/session',
            dataIndex: 'avgCostPerSession',
            align: 'right',
            render: fmtUsd,
          },
          {
            title: 'Total $',
            dataIndex: 'totalCostUsd',
            align: 'right',
            render: fmtUsd,
          },
        ]}
      />
    </Card>
  );
};

// Stable hue per model so the same line stays the same color across refreshes.
const SERIES_COLORS = [
  '#1890ff', // blue
  '#52c41a', // green
  '#fa8c16', // orange
  '#722ed1', // purple
  '#eb2f96', // pink
  '#13c2c2', // cyan
  '#faad14', // gold
  '#f5222d', // red
];
const colorForModel = (model: string): string => {
  let hash = 0;
  for (let i = 0; i < model.length; i++) {
    hash = (hash * 31 + model.charCodeAt(i)) >>> 0;
  }
  return SERIES_COLORS[hash % SERIES_COLORS.length];
};

const LatencySection: React.FC<{
  data: MonitoringOverviewResponseDtoData | null;
}> = ({ data }) => {
  const rows = data?.latencyByCallType ?? [];
  const trend = data?.latencyTrendByModel ?? [];

  const chartData = useMemo(
    () => ({
      labels: rows.map((r) => r.callType),
      datasets: [
        {
          label: 'p50 ms',
          data: rows.map((r) => r.p50Ms ?? 0),
          backgroundColor: 'rgba(24,144,255,0.6)',
        },
        {
          label: 'p95 ms',
          data: rows.map((r) => r.p95Ms ?? 0),
          backgroundColor: 'rgba(250,140,22,0.6)',
        },
      ],
    }),
    [rows]
  );

  // Build the per-model latency trend: pivot flat rows into one dataset per
  // model with `null`-padded y-values for missing days. We also enumerate
  // every day in the window (not just days with data) so a model called on
  // a single day renders as one labelled dot in the right position, and a
  // sparse model's spanGaps line still shows the surrounding empty days.
  const trendData = useMemo(() => {
    const dates = Array.from(new Set(trend.map((r) => r.date))).sort();
    const models = Array.from(new Set(trend.map((r) => r.model))).sort();
    const byKey = new Map<string, number>();
    trend.forEach((r) => byKey.set(`${r.date}|${r.model}`, r.avgMs));
    return {
      labels: dates.map((d) => moment(d).format('MMM D')),
      datasets: models.map((model) => ({
        label: model,
        data: dates.map((d) => byKey.get(`${d}|${model}`) ?? null),
        borderColor: colorForModel(model),
        backgroundColor: colorForModel(model),
        tension: 0.3,
        spanGaps: true,
      })),
    };
  }, [trend]);

  return (
    <Card
      title="LLM call latency + reliability"
      style={{ marginBottom: 16 }}
      size="small"
    >
      <Title level={5}>Latency trend by model (avg)</Title>
      <div style={{ height: 260, marginBottom: 16 }}>
        <Line
          data={trendData}
          options={{
            maintainAspectRatio: false,
            interaction: { mode: 'index', intersect: false },
            scales: {
              y: {
                title: { display: true, text: 'Avg latency (ms)' },
                ticks: { callback: msTick },
              },
            },
          }}
        />
      </div>
      <Title level={5} style={{ marginTop: 16 }}>
        Per call type (in-window p50 / p95)
      </Title>
      <div style={{ height: 220, marginBottom: 16 }}>
        <Bar
          data={chartData}
          options={{
            maintainAspectRatio: false,
            scales: {
              y: {
                title: { display: true, text: 'Latency (ms)' },
                ticks: { callback: msTick },
              },
            },
          }}
        />
      </div>
      <Table
        size="small"
        rowKey="callType"
        pagination={false}
        dataSource={rows}
        columns={[
          {
            title: colHdr(
              'Call type',
              'Logical brain stage: m1_plan = pre-interview plan generation; m4_evaluator_fast = per-turn answer evaluation; m5_scorer = post-interview scoring; cx_scorer = communication clarity; dynamic_followup = follow-up question generation; claim_extraction / evidence_extraction / contradiction_detection / track_scoring / interview_summary = post-session pipeline; answer_classification = real-time intent.'
            ),
            dataIndex: 'callType',
          },
          {
            title: colHdr(
              'Calls',
              'Total LLM calls of this type in the date window.'
            ),
            dataIndex: 'callCount',
            align: 'right',
            render: fmtNum,
          },
          {
            title: colHdr(
              'Error rate',
              '% of calls that failed (network, timeout, schema validation, or provider error). is_error=1 in alan_llm_calls.'
            ),
            dataIndex: 'errorRate',
            align: 'right',
            render: (v: number) => {
              const pct = v * 100;
              const color = pct >= 10 ? 'red' : pct >= 1 ? 'orange' : 'green';
              return <Tag color={color}>{fmtPct(v)}</Tag>;
            },
          },
          {
            title: colHdr(
              'Cache hit',
              '% of calls that read at least one cached input token from the provider (OpenAI/Anthropic prompt caching). Higher = larger cost savings on the input side.'
            ),
            dataIndex: 'cacheHitRate',
            align: 'right',
            render: fmtPct,
          },
          {
            title: colHdr(
              'p50',
              'Median end-to-end latency of successful calls — half the calls finish faster than this. Errors are excluded so a fast-failing model does not pull p50 down.'
            ),
            dataIndex: 'p50Ms',
            align: 'right',
            render: fmtMs,
          },
          {
            title: colHdr(
              'p95',
              '95th percentile latency of successful calls — only 1 in 20 calls is slower. The tail signal; watch this for regressions.'
            ),
            dataIndex: 'p95Ms',
            align: 'right',
            render: fmtMs,
          },
        ]}
      />
    </Card>
  );
};

const TokensSection: React.FC<{
  data: MonitoringOverviewResponseDtoData | null;
}> = ({ data }) => {
  const rows = data?.tokenUsage ?? [];
  const totals = rows.reduce(
    (acc, r) => ({
      input: acc.input + (r.inputTokens ?? 0),
      cached: acc.cached + (r.cachedTokens ?? 0),
      output: acc.output + (r.outputTokens ?? 0),
      cost: acc.cost + (r.totalCostUsd ?? 0),
    }),
    { input: 0, cached: 0, output: 0, cost: 0 }
  );
  const cacheSavingsPct = totals.input ? totals.cached / totals.input : 0;

  return (
    <Card title="Token usage" style={{ marginBottom: 16 }} size="small">
      <Row gutter={[16, 16]} align="stretch" style={{ marginBottom: 16 }}>
        <Tile title="Input tokens" value={fmtNum(totals.input)} />
        <Tile
          title="Cached tokens"
          value={fmtNum(totals.cached)}
          secondary={`${fmtPct(cacheSavingsPct)} of input — cache savings`}
        />
        <Tile title="Output tokens" value={fmtNum(totals.output)} />
        <Tile title="Total brain $" value={fmtUsd(totals.cost)} />
      </Row>
      <Table
        size="small"
        rowKey="callType"
        pagination={false}
        dataSource={rows}
        columns={[
          {
            title: colHdr(
              'Call type',
              'Same brain stage labels as the latency table.'
            ),
            dataIndex: 'callType',
          },
          {
            title: colHdr(
              'Calls',
              'Total LLM calls of this type in the date window.'
            ),
            dataIndex: 'callCount',
            align: 'right',
            render: fmtNum,
          },
          {
            title: colHdr(
              'Input',
              'Total input tokens (prompt + system) sent to the model across all calls. Includes the cached portion — see "Cached" column.'
            ),
            dataIndex: 'inputTokens',
            align: 'right',
            render: fmtNum,
          },
          {
            title: colHdr(
              'Cached',
              'Input tokens served from the provider prompt cache (re-used system prompt). Billed at the cached rate, which is 4–10x cheaper than uncached input.'
            ),
            dataIndex: 'cachedTokens',
            align: 'right',
            render: fmtNum,
          },
          {
            title: colHdr(
              'Output',
              'Total output tokens generated by the model (the assistant completion). Billed at the most expensive rate.'
            ),
            dataIndex: 'outputTokens',
            align: 'right',
            render: fmtNum,
          },
          {
            title: colHdr(
              'Input $',
              'Approximated USD cost of input tokens (uncached + cached). Split derived from per-call model rate and token volume.'
            ),
            dataIndex: 'inputCostUsd',
            align: 'right',
            render: fmtUsd,
          },
          {
            title: colHdr(
              'Output $',
              'Approximated USD cost of output tokens for this call type.'
            ),
            dataIndex: 'outputCostUsd',
            align: 'right',
            render: fmtUsd,
          },
          {
            title: colHdr(
              'Total $',
              'Sum of input + output cost for this call type, computed per-row via the LLM_CALL_COST_EXPR CASE statement on alan_llm_calls.'
            ),
            dataIndex: 'totalCostUsd',
            align: 'right',
            render: (v: number) => <Text strong>{fmtUsd(v)}</Text>,
          },
        ]}
      />
    </Card>
  );
};

const VoiceLatencySection: React.FC<{
  data: MonitoringOverviewResponseDtoData | null;
}> = ({ data }) => {
  const v = data?.voiceLatency;
  const buckets = v?.candidateAnswerBuckets ?? [];
  const ttsByProvider = v?.ttsByProvider ?? [];
  const totalTurns = buckets.reduce((s, b) => s + (b?.count ?? 0), 0);
  const peakBucket = Math.max(1, ...buckets.map((b) => b?.count ?? 0));
  return (
    <Card
      title="Voice pipeline latency"
      style={{ marginBottom: 16 }}
      size="small"
    >
      <Row gutter={[16, 16]} align="stretch">
        <Tile
          title="Human → AI"
          value={`${fmtMs(v?.avgHumanToAiMs ?? null)} avg`}
          secondary={`p95 ${fmtMs(
            v?.p95HumanToAiMs ?? null
          )} · candidate last token → Buddy first token`}
        />
        <Tile
          title="AI → Human"
          value={`${fmtMs(v?.avgAiToHumanMs ?? null)} avg`}
          secondary={`p95 ${fmtMs(
            v?.p95AiToHumanMs ?? null
          )} · Buddy last token → candidate first token`}
        />
        <Tile
          title="TTS generation"
          value={`${fmtMs(v?.avgTtsGeneratedMs ?? null)} avg`}
          secondary={`p95 ${fmtMs(v?.p95TtsGeneratedMs ?? null)}`}
        />
        <Tile
          title="Turns per interview"
          value={
            v?.avgTurnsPerInterview != null
              ? v.avgTurnsPerInterview.toFixed(1)
              : '—'
          }
          secondary="avg answered candidate turns per session — low counts suggest early wrap-up"
        />
      </Row>

      <div style={{ marginTop: 16 }}>
        <Text strong>TTS by provider</Text>
        <Text type="secondary" style={{ marginLeft: 8 }}>
          Uses the provider recorded on each turn, including fallback usage.
        </Text>
        <Table
          size="small"
          rowKey="provider"
          pagination={false}
          style={{ marginTop: 8, marginBottom: 16 }}
          dataSource={ttsByProvider}
          columns={[
            {
              title: 'Provider',
              dataIndex: 'provider',
              render: (provider: string) => <Tag>{provider}</Tag>,
            },
            {
              title: 'Turns',
              dataIndex: 'turns',
              align: 'right' as const,
              render: fmtNum,
            },
            {
              title: 'Avg generation',
              dataIndex: 'avgTtsGeneratedMs',
              align: 'right' as const,
              render: fmtMs,
            },
            {
              title: 'Characters',
              dataIndex: 'ttsCharacters',
              align: 'right' as const,
              render: fmtNum,
            },
            {
              title: 'Est. cost',
              dataIndex: 'estimatedCostUsd',
              align: 'right' as const,
              render: fmtUsd,
            },
          ]}
        />

        <Text strong>Candidate answer duration</Text>
        <Text type="secondary" style={{ marginLeft: 8 }}>
          {`${fmtNum(
            totalTurns
          )} turns · <15s = short answer or VAD cut them off early · 110s+ = hit the ~2-min timer cap`}
        </Text>
        <Table
          size="small"
          rowKey="key"
          pagination={false}
          style={{ marginTop: 8 }}
          dataSource={buckets}
          columns={[
            {
              title: 'Bucket',
              dataIndex: 'label',
              width: 140,
            },
            {
              title: 'Turns',
              dataIndex: 'count',
              align: 'right',
              width: 100,
              render: (c: number) => fmtNum(c),
            },
            {
              title: 'Share',
              dataIndex: 'pct',
              align: 'right',
              width: 100,
              render: (p: number) => fmtPct(p),
            },
            {
              title: 'Distribution',
              render: (_, row) => {
                const w = (row.count / peakBucket) * 100;
                const isEdge = row.key === 'lt5' || row.key === 'timer';
                return (
                  <div
                    style={{
                      width: `${w}%`,
                      background: isEdge ? '#faad14' : '#1890ff',
                      height: 12,
                      borderRadius: 2,
                    }}
                  />
                );
              },
            },
          ]}
        />
      </div>
    </Card>
  );
};

const FeedbackSection: React.FC<{
  data: MonitoringOverviewResponseDtoData | null;
}> = ({ data }) => {
  const fb = data?.feedback;
  const distribution = fb?.distribution ?? [];
  const totalRatings = fb?.totalRatings ?? 0;
  const maxCount = Math.max(1, ...distribution.map((b) => b?.count ?? 0));

  // Simple sentiment split from the 1..5 distribution: 4–5 positive, 3
  // neutral, 1–2 negative. Executive-level signal.
  const positive = distribution
    .filter((b) => b.rating >= 4)
    .reduce((s, b) => s + b.count, 0);
  const neutral = distribution
    .filter((b) => b.rating === 3)
    .reduce((s, b) => s + b.count, 0);
  const negative = distribution
    .filter((b) => b.rating <= 2)
    .reduce((s, b) => s + b.count, 0);

  return (
    <Card title="Candidate feedback" style={{ marginBottom: 16 }} size="small">
      <Row gutter={[16, 16]} align="stretch" style={{ marginBottom: 16 }}>
        <Tile
          title="Avg rating"
          value={fb?.avgRating != null ? `${fb.avgRating.toFixed(2)} / 5` : '—'}
          secondary={`${fmtNum(totalRatings)} ratings · ${fmtNum(
            fb?.totalResponses ?? 0
          )} responses`}
        />
        <Tile
          title="Positive (4–5★)"
          value={`${fmtNum(positive)}`}
          secondary={`${fmtPct(
            totalRatings ? positive / totalRatings : 0
          )} of rated`}
        />
        <Tile
          title="Neutral (3★)"
          value={`${fmtNum(neutral)}`}
          secondary={`${fmtPct(
            totalRatings ? neutral / totalRatings : 0
          )} of rated`}
        />
        <Tile
          title="Negative (1–2★)"
          value={`${fmtNum(negative)}`}
          secondary={`${fmtPct(
            totalRatings ? negative / totalRatings : 0
          )} of rated`}
        />
      </Row>

      <Title level={5}>Rating distribution</Title>
      <Table
        size="small"
        rowKey="rating"
        pagination={false}
        dataSource={[...distribution].sort((a, b) => b.rating - a.rating)}
        columns={[
          {
            title: 'Stars',
            dataIndex: 'rating',
            width: 90,
            render: (r: number) => `${r}★`,
          },
          {
            title: 'Count',
            dataIndex: 'count',
            width: 90,
            align: 'right',
            render: fmtNum,
          },
          {
            title: 'Bar',
            render: (_: unknown, row: { count: number }) => {
              const w = (row.count / maxCount) * 100;
              return (
                <div
                  style={{
                    width: `${w}%`,
                    background: '#1890ff',
                    height: 12,
                    borderRadius: 2,
                  }}
                />
              );
            },
          },
        ]}
      />

      <Title level={5} style={{ marginTop: 24 }}>
        Top tags
      </Title>
      {fb?.topTags && fb.topTags.length > 0 ? (
        <Space wrap size={[8, 8]}>
          {fb.topTags.map((t) => (
            <Tag key={t.tag} color="blue" style={{ fontSize: 13 }}>
              {t.tag}
              <span style={{ marginLeft: 6, color: '#8c8c8c' }}>
                × {t.count}
              </span>
            </Tag>
          ))}
        </Space>
      ) : (
        <Text type="secondary">No tags submitted in this window.</Text>
      )}

      <Title level={5} style={{ marginTop: 24 }}>
        Recent comments
      </Title>
      {fb?.recentComments && fb.recentComments.length > 0 ? (
        <Table
          size="small"
          rowKey={(r, i) => r.sessionId ?? String(i ?? 0)}
          pagination={{
            pageSize: 10,
            showSizeChanger: true,
            pageSizeOptions: ['10', '20', '50', '100'],
            showTotal: (t) => `${t} comments`,
          }}
          dataSource={fb.recentComments}
          columns={[
            {
              title: 'Rating',
              dataIndex: 'rating',
              width: 90,
              render: (r: number | null) => (r != null ? `${r}★` : '—'),
            },
            {
              title: 'Comment',
              dataIndex: 'comment',
              render: (c: string) => <Text>{c}</Text>,
            },
            {
              title: 'When',
              dataIndex: 'createdAt',
              width: 150,
              render: (v: string) => moment(v).format('MMM D, HH:mm'),
            },
            {
              title: 'Session',
              dataIndex: 'matchingScoreDetailUrl',
              width: 120,
              render: (url: string) =>
                url ? (
                  <a href={url} target="_blank" rel="noreferrer">
                    View ↗
                  </a>
                ) : (
                  <Text type="secondary">—</Text>
                ),
            },
          ]}
        />
      ) : (
        <Text type="secondary">No comments submitted in this window.</Text>
      )}
    </Card>
  );
};

const MonitoringTabs: React.FC = () => (
  <>
  <PageHeader title="Monitoring" description="How interviews run: speed, cost, quality and where people stop." />
  <Tabs
    tabBarStyle={{ marginBottom: 0 }}
    items={[
      { key: 'overview', label: 'Overview', children: <BuddyMonitoring /> },
      { key: 'quality', label: 'Quality', children: <QualityTab /> },
    ]}
  />
  </>
);

export default MonitoringTabs;
