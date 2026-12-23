import React, { useMemo, useState } from 'react';
import {
  Alert,
  App,
  Button,
  Col,
  Divider,
  Form,
  Input,
  InputNumber,
  Modal,
  Row,
  Space,
  Switch,
  Table,
  Tag,
  Typography,
  Select,
  Upload,
} from 'antd';
import { EditOutlined, PlusOutlined, ReloadOutlined, UploadOutlined } from '@ant-design/icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, errorMessage } from '@/api/client';
import type { LocalChallenge } from '@/api/types';
import {
  applyInterviewTuning,
  InterviewTuningFields,
  InterviewTuningTag,
  readInterviewTuning,
  type TuningDepth,
  type TuningDifficulty,
} from './InterviewTuningFields';
import { CodingTopicsSelect } from './CodingTopicsSelect';
import { cleanOwnQuestions, QuestionReview, readOwnQuestions } from './QuestionReview';

const { Title, Text } = Typography;

/**
 * Local challenge setup. The Buddy-specific part is a faithful port of the
 * ChallengeEditor "ALAN_INTERVIEW" section (ChallengeProperties.tsx + the
 * alanConfiguration assembly in ChallengeEditor/index.tsx):
 *   - embed_job_description switch
 *   - domain_interview {domain, application} written only when BOTH are filled
 * plus a raw JSON editor for keys the hosted UI never exposed (e.g.
 * domain_interview.hiring_policy, which was "set by hand in this JSON column").
 */
export const ChallengesPage: React.FC = () => {
  const { message } = App.useApp();
  const qc = useQueryClient();
  const [editing, setEditing] = useState<LocalChallenge | 'new' | null>(null);
  const { data, isLoading, refetch, error } = useQuery(['local-challenges'], api.listChallenges);

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      <Space style={{ justifyContent: 'space-between', width: '100%' }} wrap>
        <Title level={4} style={{ margin: 0 }}>
          Challenges
        </Title>
        <Space>
          <Button icon={<ReloadOutlined />} onClick={() => refetch()} />
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setEditing('new')}>
            New challenge
          </Button>
        </Space>
      </Space>
      {error && <Text type="danger">{errorMessage(error)}</Text>}
      <Table
        rowKey="challengeId"
        loading={isLoading}
        dataSource={data ?? []}
        columns={[
          { title: 'ID', dataIndex: 'challengeId', width: 80 },
          { title: 'Name', dataIndex: 'challengeName', render: (v) => <Text strong>{v}</Text> },
          {
            title: 'Duration',
            dataIndex: 'challengeDuration',
            width: 100,
            render: (v) => (v != null ? `${v} min` : '—'),
          },
          {
            title: 'Job',
            key: 'job',
            render: (_, c) =>
              c.jobTitle ? (
                <Space direction="vertical" size={0}>
                  <Text>{c.jobTitle}</Text>
                  {c.jobId != null && (
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      job #{c.jobId}
                    </Text>
                  )}
                </Space>
              ) : (
                <Text type="secondary">—</Text>
              ),
          },
          {
            title: 'Buddy configuration',
            key: 'buddy',
            render: (_, c) => {
              const cfg: any = c.alanConfiguration ?? {};
              const di = cfg.domain_interview;
              const ti = cfg.technical_interview;
              return (
                <Space size={4} wrap>
                  {cfg.embed_job_description ? <Tag color="blue">embed JD</Tag> : <Tag>no JD</Tag>}
                  {ti && ti.enabled !== false ? (
                    <Tag color="geekblue">
                      tech: {ti.target_level ?? 'L4'} {ti.format ?? 'coding'}
                    </Tag>
                  ) : di?.domain && di?.application ? (
                    <Tag color="purple">
                      domain: {di.domain} / {di.application}
                    </Tag>
                  ) : (
                    <Tag>general track</Tag>
                  )}
                  <InterviewTuningTag cfg={cfg} />
                </Space>
              );
            },
          },
          {
            title: '',
            key: 'a',
            width: 90,
            render: (_, c) => (
              <Button size="small" icon={<EditOutlined />} onClick={() => setEditing(c)}>
                Edit
              </Button>
            ),
          },
        ]}
      />
      {editing && (
        <ChallengeModal
          challenge={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            qc.invalidateQueries(['local-challenges']);
            message.success('Challenge saved');
          }}
        />
      )}
    </Space>
  );
};

export interface TechConfigForm {
  enabled: boolean;
  format: string;
  level: string;
  languages: string[];
  candidateFeedback: boolean;
  /** Coding topics (none = standard questions). */
  topics: string[];
}

/** Optional short coding round on a spoken-only role (backend coding_round.py). */
export interface CodingRoundForm {
  enabled: boolean;
  minutes: number;
  topics: string[];
}

const TECH_FORMATS = ['coding', 'coding_with_warmup', 'tech_screen', 'system_design', 'behavioral', 'full_loop'];
const TECH_LEVELS = ['L3', 'L4', 'L5', 'L6'];

function buildBuddyConfiguration(
  raw: Record<string, any>,
  embedJobDescription: boolean,
  buddyDomain: string,
  buddyApplication: string,
  tech?: TechConfigForm,
  codingRound?: CodingRoundForm,
  jobQuestions?: boolean
): Record<string, any> {
  const next: Record<string, any> = { ...raw, embed_job_description: Boolean(embedJobDescription) };
  // Buddy Tech: the form owns these four keys; anything else under
  // technical_interview (sections, tech_policy, company_faq) is kept.
  if (tech?.enabled) {
    next.technical_interview = {
      ...(raw.technical_interview ?? {}),
      format: tech.format,
      target_level: tech.level,
      languages: tech.languages,
      candidate_feedback: tech.candidateFeedback,
    };
    delete next.technical_interview.enabled;
    if (tech.topics.length) next.technical_interview.coding_topics = tech.topics;
    else delete next.technical_interview.coding_topics;
  } else if (tech) {
    delete next.technical_interview;
  }
  // A short coding round only applies to a challenge without its own coding interview.
  if (codingRound?.enabled && !tech?.enabled) {
    next.coding_round = { enabled: true, minutes: codingRound.minutes, ...(codingRound.topics.length ? { topics: codingRound.topics } : {}) };
  } else if (codingRound) {
    delete next.coding_round;
  }
  // Questions written from the job description. A list typed into the JSON is the
  // recruiter's own and is never replaced here.
  if (jobQuestions !== undefined && !Array.isArray(raw.question_bank)) {
    if (jobQuestions && !tech?.enabled) next.question_bank = 'auto';
    else delete next.question_bank;
  }
  // Written only when BOTH are filled: a half-filled pair would leave a domain
  // plan that never names the tool it is meant to probe, and the resolver
  // rejects it anyway. Omitting the key entirely is how a challenge goes back
  // to the general track. (Local deviation: other domain_interview keys such as
  // hiring_policy are preserved instead of being dropped on save.)
  if (String(buddyDomain ?? '').trim() && String(buddyApplication ?? '').trim()) {
    next.domain_interview = {
      ...(raw.domain_interview ?? {}),
      domain: String(buddyDomain).trim(),
      application: String(buddyApplication).trim(),
    };
  } else {
    delete next.domain_interview;
  }
  return next;
}

const ChallengeModal: React.FC<{
  challenge: LocalChallenge | null;
  onClose: () => void;
  onSaved: () => void;
}> = ({ challenge, onClose, onSaved }) => {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const [jdFileBusy, setJdFileBusy] = useState(false);
  /** Read a PDF / .docx / .txt / .md job description into the text box; it is saved with the form. */
  const loadJobDescriptionFile = async (file: File) => {
    setJdFileBusy(true);
    try {
      const res = await api.extractDocumentText(file);
      form.setFieldsValue({ jobDescription: res.text });
      message.success(`Loaded ${res.chars.toLocaleString()} characters from ${res.filename}. Check the text, then save.`);
    } catch (e) {
      message.error(errorMessage(e));
    } finally {
      setJdFileBusy(false);
    }
  };
  const cfg: any = challenge?.alanConfiguration ?? {};
  const [rawJson, setRawJson] = useState<string>(JSON.stringify(cfg, null, 2));
  const [embed, setEmbed] = useState<boolean>(Boolean(cfg.embed_job_description));
  const [domain, setDomain] = useState<string>(cfg.domain_interview?.domain ?? '');
  const [application, setApplication] = useState<string>(cfg.domain_interview?.application ?? '');
  const [difficulty, setDifficulty] = useState<TuningDifficulty>(readInterviewTuning(cfg).difficulty);
  const [depth, setDepth] = useState<TuningDepth>(readInterviewTuning(cfg).depth);
  const ti = cfg.technical_interview ?? null;
  const [tech, setTech] = useState<TechConfigForm>({
    enabled: Boolean(ti) && ti.enabled !== false,
    format: ti?.format ?? 'coding_with_warmup',
    level: ti?.target_level ?? 'L4',
    languages: ti?.languages ?? ['python', 'javascript'],
    candidateFeedback: Boolean(ti?.candidate_feedback),
    topics: Array.isArray(ti?.coding_topics) ? ti.coding_topics : [],
  });
  const cr = cfg.coding_round;
  const [codingRound, setCodingRound] = useState<CodingRoundForm>({
    enabled: Boolean(cr) && cr !== 'off' && cr?.enabled !== false,
    minutes: Number(cr?.minutes) || 15,
    topics: Array.isArray(cr?.topics) ? cr.topics : [],
  });

  // On for a new role; an existing role keeps what it has (it also changes how answers are scored).
  const [jobQuestions, setJobQuestions] = useState(challenge ? cfg.question_bank === 'auto' : true);

  const { parsedRaw, jsonError } = useMemo(() => {
    try {
      const v = rawJson.trim() ? JSON.parse(rawJson) : {};
      if (typeof v !== 'object' || Array.isArray(v) || v === null) throw new Error('must be a JSON object');
      return { parsedRaw: v as Record<string, any>, jsonError: null as string | null };
    } catch (e) {
      return { parsedRaw: null, jsonError: (e as Error).message };
    }
  }, [rawJson]);

  const preview = parsedRaw
    ? applyInterviewTuning(buildBuddyConfiguration(parsedRaw, embed, domain, application, tech, codingRound, jobQuestions), difficulty, depth)
    : null;
  const jobDescription: string = Form.useWatch('jobDescription', form) ?? challenge?.jobDescription ?? '';
  const ownQuestions = readOwnQuestions(parsedRaw?.question_bank);
  /** The review panel edits the raw JSON, so the list is saved like any other key there. */
  const setOwnQuestions = (list: ReturnType<typeof readOwnQuestions>) => {
    const { question_bank: _old, ...rest } = parsedRaw ?? {};
    setRawJson(JSON.stringify(list ? { ...rest, question_bank: list } : rest, null, 2));
    if (!list) setJobQuestions(true);
  };
  const halfFilled = Boolean(domain.trim()) !== Boolean(application.trim());

  const save = useMutation(async () => {
    const v = await form.validateFields();
    if (!preview) throw new Error(`alan_configuration JSON is invalid: ${jsonError}`);
    const questions = ownQuestions && cleanOwnQuestions(ownQuestions);
    if (questions && ownQuestions.length && !questions.length) throw new Error('The question list is empty. Add a question, or use questions written by Buddy.');
    const body = {
      challengeName: v.challengeName,
      challengeDuration: v.challengeDuration ?? null,
      jobTitle: v.jobTitle || null,
      jobDescription: v.jobDescription || null,
      alanConfiguration: questions ? { ...preview, question_bank: questions } : preview,
    };
    return challenge ? api.updateChallenge(challenge.challengeId, body) : api.createChallenge(body);
  });

  return (
    <Modal
      open
      width={900}
      title={challenge ? `Edit challenge #${challenge.challengeId}` : 'New Buddy interview challenge'}
      onCancel={onClose}
      okText="Save"
      confirmLoading={save.isLoading}
      onOk={() =>
        save.mutate(undefined, {
          onSuccess: () => {
            onSaved();
            onClose();
          },
          onError: (e) => message.error(errorMessage(e)),
        })
      }
      destroyOnClose
    >
      <Form
        form={form}
        layout="vertical"
        initialValues={{
          challengeName: challenge?.challengeName ?? '',
          challengeDuration: challenge?.challengeDuration ?? 30,
          jobTitle: challenge?.jobTitle ?? '',
          jobDescription: challenge?.jobDescription ?? '',
        }}
      >
        <Row gutter={12}>
          <Col xs={24} md={16}>
            <Form.Item name="challengeName" label="Challenge name" rules={[{ required: true }]}>
              <Input />
            </Form.Item>
          </Col>
          <Col xs={24} md={8}>
            <Form.Item name="challengeDuration" label="Duration (minutes)">
              <InputNumber min={1} max={240} style={{ width: '100%' }} />
            </Form.Item>
          </Col>
          <Col span={24}>
            <Form.Item name="jobTitle" label="Job title" extra="Stored on the Ms2Job row linked to the challenge.">
              <Input placeholder="e.g. Senior Backend Engineer" />
            </Form.Item>
          </Col>
          <Col span={24}>
            <Form.Item
              name="jobDescription"
              label="Job description"
              extra="Paste it here, or load it from a file below. Loading a file replaces the text in this box."
            >
              <Input.TextArea rows={6} placeholder="Paste the job description here…" />
            </Form.Item>
            <Upload
              accept=".pdf,.docx,.txt,.md,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain,text/markdown"
              maxCount={1}
              showUploadList={false}
              beforeUpload={(file) => {
                void loadJobDescriptionFile(file);
                return false;
              }}
            >
              <Button icon={<UploadOutlined />} loading={jdFileBusy}>
                Load from file (PDF, Word .docx, TXT, MD)
              </Button>
            </Upload>
          </Col>
        </Row>
      </Form>

      <Divider orientation="left">Buddy configuration</Divider>
      <Row align="middle" style={{ marginBottom: 12 }}>
        <Col span={10}>
          <Text>Embed Job Description for Buddy</Text>
        </Col>
        <Col>
          <Switch checked={embed} onChange={setEmbed} />
        </Col>
      </Row>
      <Text strong>Technical interview — Buddy Tech (optional)</Text>
      <br />
      <Text type="secondary">
        Runs a live coding / design / behavioral interview with a shared editor, hints and a hire-level
        decision. Takes precedence over the domain track. Needs the <Text code>m1_tech</Text>,{' '}
        <Text code>m4_tech</Text> and <Text code>m5_tech</Text> prompts active (seeded globally by default).
      </Text>
      <Row gutter={12} align="middle" style={{ marginTop: 8, marginBottom: 16 }}>
        <Col>
          <Switch checked={tech.enabled} onChange={(v) => setTech({ ...tech, enabled: v })} />
        </Col>
        <Col>
          <Select
            disabled={!tech.enabled}
            value={tech.format}
            style={{ width: 190 }}
            onChange={(v) => setTech({ ...tech, format: v })}
            options={TECH_FORMATS.map((f) => ({ value: f, label: f.replace(/_/g, ' ') }))}
            aria-label="Format"
          />
        </Col>
        <Col>
          <Select
            disabled={!tech.enabled}
            value={tech.level}
            style={{ width: 90 }}
            onChange={(v) => setTech({ ...tech, level: v })}
            options={TECH_LEVELS.map((l) => ({ value: l, label: l }))}
            aria-label="Target level"
          />
        </Col>
        <Col>
          <Select
            mode="multiple"
            disabled={!tech.enabled}
            value={tech.languages}
            style={{ minWidth: 200 }}
            onChange={(v) => setTech({ ...tech, languages: v.length ? v : ['python'] })}
            options={[
              { value: 'python', label: 'Python' },
              { value: 'javascript', label: 'JavaScript' },
            ]}
            aria-label="Languages"
          />
        </Col>
        <Col>
          <Space>
            <Switch
              size="small"
              disabled={!tech.enabled}
              checked={tech.candidateFeedback}
              onChange={(v) => setTech({ ...tech, candidateFeedback: v })}
            />
            <Text>Candidate feedback</Text>
          </Space>
        </Col>
        <Col span={24} style={{ marginTop: 8 }}>
          <Space style={{ width: '100%' }} direction="vertical" size={2}>
            <Text>Coding topics</Text>
            <CodingTopicsSelect disabled={!tech.enabled} value={tech.topics} onChange={(v) => setTech({ ...tech, topics: v })} />
          </Space>
        </Col>
      </Row>
      <Text strong>Questions written for this job</Text>
      <br />
      <Text type="secondary">
        Buddy asks practical questions written from the job description instead of the standard script, which asks mostly
        about the tool. Answers are then scored question by question. Needs the domain and application below and a job
        description.
      </Text>
      <div style={{ marginTop: 8, marginBottom: 16 }}>
        <Switch
          aria-label="Questions written for this job"
          disabled={tech.enabled || Array.isArray(parsedRaw?.question_bank)}
          checked={Array.isArray(parsedRaw?.question_bank) || (jobQuestions && !tech.enabled)}
          onChange={setJobQuestions}
        />
        {Array.isArray(parsedRaw?.question_bank) && (
          <Text type="secondary" style={{ marginLeft: 8 }}>This role has its own question list.</Text>
        )}
        {jobQuestions && !tech.enabled && !(domain.trim() && application.trim()) && (
          <Text type="warning" style={{ marginLeft: 8 }}>Fill in the domain and application, or this has no effect.</Text>
        )}
      </div>
      {preview && !tech.enabled && domain.trim() && application.trim() && (ownQuestions || jobQuestions) && (
        <QuestionReview config={preview} jobDescription={jobDescription} own={ownQuestions} onOwn={setOwnQuestions} />
      )}
      <Text strong>Short coding round for a spoken interview (optional)</Text>
      <br />
      <Text type="secondary">
        For roles without a technical interview (e.g. data science, quant research): Buddy asks the role&apos;s own question
        bank as a spoken technical screen, then one coding problem fitted to the role and level. Adds the minutes below to
        the interview. Off by default.
      </Text>
      <Row gutter={12} align="middle" style={{ marginTop: 8, marginBottom: 16 }}>
        <Col>
          <Switch disabled={tech.enabled} checked={codingRound.enabled && !tech.enabled}
            onChange={(v) => setCodingRound({ ...codingRound, enabled: v })} />
        </Col>
        <Col>
          <InputNumber addonAfter="min" min={10} max={30} disabled={!codingRound.enabled || tech.enabled}
            value={codingRound.minutes} onChange={(v) => setCodingRound({ ...codingRound, minutes: Number(v) || 15 })} />
        </Col>
        <Col flex="auto">
          <CodingTopicsSelect disabled={!codingRound.enabled || tech.enabled} value={codingRound.topics}
            onChange={(v) => setCodingRound({ ...codingRound, topics: v })} />
        </Col>
        {tech.enabled && (
          <Col span={24}>
            <Text type="secondary" style={{ fontSize: 12 }}>This challenge already has a technical interview with coding.</Text>
          </Col>
        )}
      </Row>
      <InterviewTuningFields
        difficulty={difficulty}
        depth={depth}
        onDifficulty={setDifficulty}
        onDepth={setDepth}
      />
      <Text strong>Domain-expertise interview (optional)</Text>
      <br />
      <Text type="secondary">
        Fill BOTH fields to run this challenge as a domain-expertise interview instead of the standard
        background screen. The switch also requires the <Text code>m1_domain</Text>,{' '}
        <Text code>m4_domain</Text> and <Text code>m5_scorer_domain</Text> prompts to be active for this
        challenge in the Buddy AI Prompts admin — until they are, sessions keep running the standard
        interview. Leave both blank for the standard interview.
        <br />
        For a job that spans several tools, list them in Application separated by commas. Buddy scores
        each one against the job description and the candidate&apos;s resume, then anchors the hands-on
        questions on the best few (up to 4).
      </Text>
      <Row gutter={12} style={{ marginTop: 8 }}>
        <Col xs={24} md={12}>
          <Input
            addonBefore="Domain"
            placeholder="e.g. Business Intelligence engineering"
            value={domain}
            onChange={(e) => setDomain(e.target.value)}
          />
        </Col>
        <Col xs={24} md={12}>
          <Input
            addonBefore="Application(s)"
            placeholder="e.g. Apache Superset, dbt, Airflow"
            value={application}
            onChange={(e) => setApplication(e.target.value)}
          />
        </Col>
      </Row>
      {halfFilled && (
        <Alert
          style={{ marginTop: 8 }}
          type="warning"
          showIcon
          message="Only one of Domain / Application is filled — domain_interview will not be written (general track)."
        />
      )}
      <Divider orientation="left" plain>
        Raw alan_configuration JSON (advanced)
      </Divider>
      <Input.TextArea
        rows={8}
        value={rawJson}
        onChange={(e) => setRawJson(e.target.value)}
        status={jsonError ? 'error' : undefined}
        style={{ fontFamily: 'monospace', fontSize: 12 }}
      />
      {jsonError && <Text type="danger">{jsonError}</Text>}
      <Text type="secondary" style={{ display: 'block', marginTop: 8 }}>
        Saved value (form fields applied over the raw JSON):
      </Text>
      <pre
        style={{
          background: 'var(--buddy-subtle)',
          padding: 8,
          borderRadius: 6,
          fontSize: 12,
          maxHeight: 200,
          overflow: 'auto',
        }}
      >
        {preview ? JSON.stringify(preview, null, 2) : '—'}
      </pre>
    </Modal>
  );
};
