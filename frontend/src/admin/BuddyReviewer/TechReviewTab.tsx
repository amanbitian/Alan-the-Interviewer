/**
 * Reviewer view of a Buddy Tech session: the locked hire level and why, the
 * per-dimension score card with evidence and every rule code applied, a code
 * replay of the editor snapshots, test runs, hints and the live-decision
 * timeline.
 */
import React, { useMemo, useState } from 'react';
import { Alert, Card, Col, Descriptions, Empty, List, Row, Select, Slider, Space, Statistic, Table, Tag, Typography } from 'antd';
import type { TechReview, TechReviewSection } from '@/api/tech';

const { Text, Paragraph, Title } = Typography;

const LEVEL_COLOR: Record<string, string> = {
  strong_hire: 'green',
  hire: 'green',
  lean_hire: 'gold',
  lean_no_hire: 'orange',
  no_hire: 'red',
};

const label = (s: string) => s.replace(/_/g, ' ');

const ScoreCard: React.FC<{ section: TechReviewSection }> = ({ section }) => {
  const rows = Object.keys(section.final).map((d) => ({
    key: d,
    dimension: d,
    model: section.ratings[d],
    final: section.final[d],
    rules: section.rules.filter((r) => r.dimension === d),
    rationale: section.rationale[d],
    evidence: section.evidence[d] ?? [],
  }));
  return (
    <Card
      size="small"
      title={
        <Space wrap>
          <Text strong>{section.problemTitle}</Text>
          <Tag>{section.sectionId}</Tag>
          {section.language && <Tag color="blue">{section.language}</Tag>}
          <Text type="secondary">{section.weighted == null ? 'Section score unavailable' : `Section score ${section.weighted}`}</Text>
        </Space>
      }
      style={{ marginBottom: 16 }}
    >
      <Descriptions size="small" column={{ xs: 1, md: 3 }} style={{ marginBottom: 12 }}>
        <Descriptions.Item label="Hidden tests">
          {section.hiddenPassRate === null ? '—' : `${Math.round(section.hiddenPassRate * 100)}%`}
          {section.largeFailed && <Tag color="orange" style={{ marginLeft: 8 }}>large inputs failed</Tag>}
        </Descriptions.Item>
        <Descriptions.Item label="Visible runs">{section.visibleRuns}</Descriptions.Item>
        <Descriptions.Item label="Hints">
          {section.hints.length ? section.hints.map((h, i) => <Tag key={i}>L{h.level} {h.trigger}</Tag>) : 'none'}
        </Descriptions.Item>
        {section.keyPoints && (section.keyPoints.covered.length > 0 || section.keyPoints.missed.length > 0) && (
          <Descriptions.Item label="Key points" span={3}>
            {section.keyPoints.covered.map((k) => (
              <Tag key={k} color="green">✓ {k}</Tag>
            ))}
            {section.keyPoints.missed.map((k) => (
              <Tag key={k}>✗ {k}</Tag>
            ))}
          </Descriptions.Item>
        )}
        <Descriptions.Item label="Time split" span={3}>
          {Object.entries(section.phaseTimes).map(([p, s]) => (
            <Tag key={p}>
              {p} {Math.round(s / 60)}m
            </Tag>
          ))}
        </Descriptions.Item>
      </Descriptions>
      <Table
        size="small"
        pagination={false}
        dataSource={rows}
        columns={[
          { title: 'Dimension', dataIndex: 'dimension', render: (d: string) => label(d), width: 140 },
          { title: 'Model', dataIndex: 'model', width: 70 },
          {
            title: 'Final',
            dataIndex: 'final',
            width: 70,
            render: (v: number) => <Text strong type={v < 3 ? 'danger' : undefined}>{v}</Text>,
          },
          {
            title: 'Rules applied',
            dataIndex: 'rules',
            width: 220,
            render: (rules: TechReviewSection['rules']) =>
              rules.length ? rules.map((r, i) => <Tag key={i} color="purple">{label(r.rule)} {r.from}→{r.to}</Tag>) : <Text type="secondary">—</Text>,
          },
          {
            title: 'Rationale and evidence',
            dataIndex: 'rationale',
            render: (_: string, row) => (
              <div>
                <div>{row.rationale}</div>
                {row.evidence.map((e, i) => (
                  <div key={i}>
                    <Tag>{e.ref}</Tag>
                    <Text type="secondary" italic>
                      “{e.quote}”
                    </Text>
                  </div>
                ))}
              </div>
            ),
          },
        ]}
      />
      {(section.strengths.length > 0 || section.concerns.length > 0) && (
        <Row gutter={16} style={{ marginTop: 12 }}>
          <Col xs={24} md={12}>
            <Text strong>Strengths</Text>
            <ul>{section.strengths.map((s) => <li key={s}>{s}</li>)}</ul>
          </Col>
          <Col xs={24} md={12}>
            <Text strong>Concerns</Text>
            <ul>{section.concerns.map((s) => <li key={s}>{s}</li>)}</ul>
          </Col>
        </Row>
      )}
    </Card>
  );
};

const CodeReplay: React.FC<{ data: TechReview }> = ({ data }) => {
  const sections = useMemo(() => [...new Set(data.snapshots.map((s) => s.sectionId))], [data.snapshots]);
  const [section, setSection] = useState(sections[0]);
  const snaps = data.snapshots.filter((s) => s.sectionId === section);
  const [idx, setIdx] = useState(snaps.length - 1);
  if (!sections.length) return <Empty description="No code was written" />;
  const cur = snaps[Math.min(Math.max(idx, 0), snaps.length - 1)];
  return (
    <Card size="small" title="Code replay">
      <Space wrap style={{ marginBottom: 8 }}>
        <Select
          size="small"
          value={section}
          onChange={(v) => {
            setSection(v);
            setIdx(data.snapshots.filter((s) => s.sectionId === v).length - 1);
          }}
          options={sections.map((s) => ({ value: s, label: s }))}
        />
        {cur && (
          <>
            <Tag>#{cur.seq}</Tag>
            <Tag>{cur.reason}</Tag>
            <Text type="secondary">{new Date(cur.at).toLocaleTimeString()}</Text>
            <Text type="secondary">{cur.charsChanged} chars changed</Text>
            {cur.pasteChars >= 80 && <Tag color="red">paste {cur.pasteChars} chars</Tag>}
          </>
        )}
      </Space>
      {snaps.length > 1 && (
        <Slider min={0} max={snaps.length - 1} value={Math.min(idx, snaps.length - 1)} onChange={setIdx} tooltip={{ formatter: (v) => `#${snaps[v ?? 0]?.seq}` }} />
      )}
      {cur?.observer && (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 8 }}
          message={`Observer: progress ${Math.round(Number(cur.observer.progress ?? 0) * 100)}%${cur.observer.approachDetected ? ` · ${cur.observer.approachDetected}` : ''}${cur.observer.stuck ? ' · stuck' : ''}`}
          description={String(cur.observer.notes ?? '')}
        />
      )}
      <pre className="buddy-tech-example" style={{ maxHeight: 420, overflow: 'auto' }}>
        {cur?.code}
      </pre>
    </Card>
  );
};

export const TechReviewTab: React.FC<{ data: TechReview }> = ({ data }) => {
  const d = data.decision;
  const sections = data.report?.sections ?? [];
  const grading = data.report?.gradingProvenance;
  return (
    <Space direction="vertical" style={{ width: '100%' }} size="middle">
      {data.report?.gradingStatus === 'ungraded' ? (
        <Alert
          type="warning"
          showIcon
          message="Manual review required. Buddy did not assign a score or hiring recommendation."
          description={
            <Space direction="vertical">
              {Boolean(grading?.runnerUnavailable?.length) && <Text>Hidden tests unavailable for {grading?.runnerUnavailable?.join(', ')}.</Text>}
              {Boolean(grading?.missingRatings?.length) && <Text>Evidence missing for {grading?.missingRatings?.join(', ')}.</Text>}
              {Boolean(grading?.incomplete?.length) && <Text>Unattempted sections include {grading?.incomplete?.join(', ')}.</Text>}
            </Space>
          }
        />
      ) : !d ? (
        <Alert type="info" showIcon message="Scoring has not finished yet." />
      ) : (
        <Card size="small">
          <Row gutter={16}>
            <Col xs={24} md={6}>
              <Statistic title={`Decision at ${d.targetLevel}`} value={d.hireLevelLabel} valueStyle={{ color: LEVEL_COLOR[d.hireLevel] === 'red' ? '#cf1322' : undefined }} />
              <Tag color={LEVEL_COLOR[d.hireLevel]}>{d.hireLevelLabel}</Tag>
            </Col>
            <Col xs={12} md={4}>
              <Statistic title="Weighted score" value={d.weightedScore} precision={2} suffix="/ 5" />
            </Col>
            <Col xs={24} md={14}>
              <Space wrap>
                {Object.entries(d.dimensionScores).map(([k, v]) => (
                  <Tag key={k} color={v >= 3.5 ? 'green' : v >= 3 ? 'blue' : 'orange'}>
                    {label(k)} {v}
                  </Tag>
                ))}
              </Space>
              <Paragraph style={{ marginTop: 8, marginBottom: 0 }}>{d.feedback?.reviewerSummary}</Paragraph>
            </Col>
          </Row>
          {Boolean(d.provenance?.incomplete?.length) && (
            <Alert
              style={{ marginTop: 12 }}
              type="warning"
              showIcon
              message="Interview incomplete: these sections were reached but not attempted, so they are not scored. Confirm this decision manually."
              description={(d.provenance?.incomplete ?? []).join(', ')}
            />
          )}
          {!d.provenance?.llm && (
            <Alert
              style={{ marginTop: 12 }}
              type="warning"
              showIcon
              message="Some dimensions were scored by rule because the model could not rate them. Confirm this decision manually."
              description={(d.provenance?.fallbacks ?? []).join(', ')}
            />
          )}
          <div style={{ marginTop: 12 }}>
            <Text strong>Rules applied: </Text>
            {d.rulesApplied.map((r, i) => (
              <Tag key={i} color="purple">
                {label(String(r.rule))}
              </Tag>
            ))}
          </div>
        </Card>
      )}

      {sections.map((s) => (
        <ScoreCard key={s.sectionId} section={s} />
      ))}

      {data.report?.integrityObservations?.length ? (
        <Card size="small" title="Integrity observations (reviewer only)">
          <List
            size="small"
            dataSource={data.report.integrityObservations}
            renderItem={(o) => (
              <List.Item>
                <Tag color="red">{label(o.type)}</Tag> {o.evidence}
              </List.Item>
            )}
          />
        </Card>
      ) : null}

      {d?.feedback?.candidateFeedback && (
        <Card size="small" title="Candidate feedback (shareable)">
          <Row gutter={16}>
            <Col xs={24} md={12}>
              <Text strong>Strengths</Text>
              <ul>{d.feedback.candidateFeedback.strengths.map((s) => <li key={s}>{s}</li>)}</ul>
            </Col>
            <Col xs={24} md={12}>
              <Text strong>Growth areas</Text>
              <ul>{d.feedback.candidateFeedback.growthAreas.map((s) => <li key={s}>{s}</li>)}</ul>
            </Col>
          </Row>
        </Card>
      )}

      <CodeReplay data={data} />

      <Card size="small" title="Test runs">
        <Table
          size="small"
          pagination={false}
          rowKey={(_, i) => String(i)}
          dataSource={data.runs}
          columns={[
            { title: 'Section', dataIndex: 'sectionId' },
            { title: 'Kind', dataIndex: 'kind', render: (k: string) => <Tag color={k === 'hidden' ? 'purple' : 'blue'}>{k}</Tag> },
            { title: 'Result', render: (_, r) => r.errorKind === 'sandbox_error' ? 'Unavailable' : `${r.passed}/${r.total}` },
            { title: 'Error', dataIndex: 'errorKind', render: (e: string | null, r) => (e ? <Text type="danger">{e}: {r.error}</Text> : '—') },
            { title: 'ms', dataIndex: 'runtimeMs' },
            { title: 'At', dataIndex: 'at', render: (t: string) => new Date(t).toLocaleTimeString() },
          ]}
        />
      </Card>

      <Card size="small" title="Hints">
        {data.hints.length === 0 ? (
          <Text type="secondary">No hints were given.</Text>
        ) : (
          <List
            size="small"
            dataSource={data.hints}
            renderItem={(h) => (
              <List.Item>
                <Space wrap>
                  <Tag color="gold">L{h.level}</Tag>
                  <Tag>{h.trigger}</Tag>
                  <Text>{h.utterance}</Text>
                  <Text type="secondary">penalty {h.penalty}</Text>
                  {!h.verbatim && <Tag>reworded</Tag>}
                </Space>
              </List.Item>
            )}
          />
        )}
      </Card>

      <Card size="small" title="Live decisions">
        <Title level={5} style={{ marginTop: 0 }}>
          How each turn was handled
        </Title>
        <Table
          size="small"
          pagination={{ pageSize: 15 }}
          rowKey={(_, i) => String(i)}
          dataSource={data.timeline}
          columns={[
            { title: 'At', dataIndex: 'at', width: 100, render: (t: string) => new Date(t).toLocaleTimeString() },
            { title: 'Event', dataIndex: 'event', width: 160 },
            { title: 'Section', render: (_, e) => String(e.payload?.sectionId ?? '') },
            { title: 'Phase', render: (_, e) => String(e.payload?.phase ?? '') },
            { title: 'Action', render: (_, e) => String(e.payload?.action ?? '') },
            {
              title: 'Via',
              render: (_, e) => {
                const via = String(e.payload?.via ?? '');
                return via ? <Tag color={via === 'llm' ? 'purple' : via === 'fast_path' ? 'green' : 'default'}>{via}</Tag> : null;
              },
            },
            { title: 'LLM ms', render: (_, e) => (e.payload?.llmMs ? String(e.payload.llmMs) : '') },
          ]}
        />
      </Card>
    </Space>
  );
};
