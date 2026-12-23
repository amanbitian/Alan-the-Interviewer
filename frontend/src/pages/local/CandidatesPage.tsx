import React, { useState } from 'react';
import {
  Alert,
  App,
  Button,
  Card,
  Col,
  Form,
  Input,
  InputNumber,
  Modal,
  Row,
  Space,
  Table,
  Tabs,
  Tag,
  Typography,
  Upload,
} from 'antd';
import { PlusOutlined, UploadOutlined, EditOutlined, ReloadOutlined, DeleteOutlined } from '@ant-design/icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { api, errorMessage } from '@/api/client';
import type { LocalCandidate } from '@/api/types';

const { Title, Text, Paragraph } = Typography;

export const CandidatesPage: React.FC = () => {
  const { message } = App.useApp();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [editing, setEditing] = useState<LocalCandidate | 'new' | null>(null);
  const [search, setSearch] = useState('');
  const [deleting, setDeleting] = useState<LocalCandidate | null>(null);
  const [confirmText, setConfirmText] = useState('');
  const { data, isLoading, refetch, error } = useQuery(['local-candidates'], api.listCandidates);
  const privacy = useQuery(['local-privacy'], api.getPrivacy);
  const expectedName = deleting ? (deleting.fullName || '').trim() || `#${deleting.userId}` : '';
  const remove = useMutation(() => api.deleteCandidate(deleting!.userId, confirmText), {
    onSuccess: (r) => {
      message.success(`Deleted: ${r.interviews ?? 0} interview(s), ${r.files ?? 0} file(s).`);
      setDeleting(null);
      setConfirmText('');
      qc.invalidateQueries(['local-candidates']);
      qc.invalidateQueries(['local-assignments']);
      qc.invalidateQueries(['local-privacy']);
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  const ret = privacy.data?.retention;
  const days = (n?: number) => (n ? `${n} days` : 'kept until deleted');
  const rows = (data ?? []).filter((c) =>
    `${c.fullName} ${c.email} ${c.userId}`.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      <Space style={{ justifyContent: 'space-between', width: '100%' }} wrap>
        <Title level={4} style={{ margin: 0 }}>
          Candidates
        </Title>
        <Space>
          <Input.Search placeholder="Search" allowClear onChange={(e) => setSearch(e.target.value)} />
          <Button icon={<ReloadOutlined />} onClick={() => refetch()} />
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setEditing('new')}>
            New candidate
          </Button>
        </Space>
      </Space>
      {error && <Text type="danger">{errorMessage(error)}</Text>}
      {ret && (
        <Alert type={ret.mediaDays || ret.interviewDays ? 'info' : 'warning'} showIcon
          message={`Data retention — recordings and snapshots: ${days(ret.mediaDays)}; whole interviews: ${days(ret.interviewDays)}; model call logs: ${ret.llmLogDays} days; backups: ${ret.backupDays} days.`}
          description={ret.mediaDays || ret.interviewDays ? undefined
            : 'No retention period is set, so candidate data is kept until you delete it. Set BUDDY_RETENTION_MEDIA_DAYS and BUDDY_RETENTION_INTERVIEW_DAYS in the start script to delete it automatically.'} />
      )}
      <Table
        rowKey="userId"
        loading={isLoading}
        dataSource={rows}
        columns={[
          { title: 'User ID', dataIndex: 'userId', width: 90 },
          { title: 'Name', dataIndex: 'fullName', render: (v) => <Text strong>{v}</Text> },
          { title: 'Email', dataIndex: 'email', render: (v) => <Text copyable>{v}</Text> },
          { title: 'Country', dataIndex: 'country', render: (v) => v || '—', width: 110 },
          { title: 'YoE', dataIndex: 'yearsOfExperience', width: 70, render: (v) => v ?? '—' },
          {
            title: 'Profile',
            key: 'profile',
            render: (_, c) => (
              <Space size={4} wrap>
                {c.resumeText ? <Tag color="green">resume</Tag> : <Tag>no resume</Tag>}
                {c.linkedinUrl && <Tag color="blue">linkedin</Tag>}
                {c.githubUrl && <Tag>github</Tag>}
                {c.parsedResumeData && <Tag color="purple">parsed</Tag>}
                {c.avatarUrl ? <Tag color="cyan">photo</Tag> : null}
              </Space>
            ),
          },
          {
            title: '',
            key: 'actions',
            width: 230,
            render: (_, c) => (
              <Space>
                <Button size="small" icon={<EditOutlined />} onClick={() => setEditing(c)}>
                  Edit
                </Button>
                <Button size="small" onClick={() => navigate(`/admin/assignments?userId=${c.userId}`)}>
                  Assign
                </Button>
                <Button size="small" danger icon={<DeleteOutlined />} aria-label="Delete candidate"
                  onClick={() => { setDeleting(c); setConfirmText(''); }} />
              </Space>
            ),
          },
        ]}
      />
      <Modal
        open={deleting !== null}
        title={deleting ? `Delete ${expectedName} and all their data?` : ''}
        okText="Delete permanently"
        okButtonProps={{ danger: true, disabled: confirmText.trim().toLowerCase() !== expectedName.toLowerCase() }}
        confirmLoading={remove.isLoading}
        onOk={() => remove.mutate()}
        onCancel={() => setDeleting(null)}
      >
        <Space direction="vertical" style={{ width: '100%' }}>
          <Text>
            This deletes the candidate&apos;s profile, résumé, assignments, every interview (recordings, transcripts, code,
            scores, reports, expert ratings) and their invite links. It cannot be undone.
          </Text>
          {privacy.data?.backupNote && <Text type="secondary">{privacy.data.backupNote}</Text>}
          <Text>Type <Text strong>{expectedName}</Text> to confirm:</Text>
          <Input value={confirmText} onChange={(e) => setConfirmText(e.target.value)} autoFocus />
        </Space>
      </Modal>
      {editing && (
        <CandidateModal
          candidate={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            qc.invalidateQueries(['local-candidates']);
            message.success('Candidate saved');
          }}
        />
      )}
    </Space>
  );
};

const CandidateModal: React.FC<{
  candidate: LocalCandidate | null;
  onClose: () => void;
  onSaved: () => void;
}> = ({ candidate, onClose, onSaved }) => {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const [current, setCurrent] = useState<LocalCandidate | null>(candidate);
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const [pendingAvatar, setPendingAvatar] = useState<File | null>(null);

  const save = useMutation(async () => {
    await form.validateFields();
    // All store values, including fields on tabs that were never opened.
    const v = form.getFieldsValue(true);
    let parsed: Record<string, unknown> | null | undefined = undefined;
    if (v.parsedResumeData && String(v.parsedResumeData).trim()) {
      try {
        parsed = JSON.parse(v.parsedResumeData);
      } catch {
        throw new Error('Parsed resume data is not valid JSON');
      }
    } else if (current?.parsedResumeData) {
      parsed = null;
    }
    const body = {
      email: v.email,
      fullName: v.fullName,
      resumeText: v.resumeText ?? null,
      linkedinUrl: v.linkedinUrl || null,
      githubUrl: v.githubUrl || null,
      summary: v.summary ?? null,
      yearsOfExperience: v.yearsOfExperience ?? null,
      country: v.country || null,
      ...(parsed !== undefined ? { parsedResumeData: parsed } : {}),
    };
    let saved = current
      ? await api.updateCandidate(current.userId, body)
      : await api.createCandidate(body);
    if (pendingFile) {
      saved = await api.uploadCandidateResume(saved.userId, pendingFile);
    }
    if (pendingAvatar) {
      saved = await api.uploadCandidateAvatar(saved.userId, pendingAvatar);
    }
    return saved;
  });

  return (
    <Modal
      open
      width={820}
      title={current ? `Edit candidate #${current.userId}` : 'New candidate'}
      onCancel={onClose}
      okText="Save"
      confirmLoading={save.isLoading}
      onOk={() =>
        save.mutate(undefined, {
          onSuccess: (c) => {
            setCurrent(c);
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
          ...candidate,
          parsedResumeData: candidate?.parsedResumeData
            ? JSON.stringify(candidate.parsedResumeData, null, 2)
            : '',
        }}
      >
        <Row gutter={12}>
          <Col xs={24} md={12}>
            <Form.Item name="fullName" label="Full name" rules={[{ required: true }]}>
              <Input />
            </Form.Item>
          </Col>
          <Col xs={24} md={12}>
            <Form.Item name="email" label="Email" rules={[{ required: true, type: 'email' }]}>
              <Input />
            </Form.Item>
          </Col>
          <Col xs={24} md={8}>
            <Form.Item name="country" label="Country">
              <Input />
            </Form.Item>
          </Col>
          <Col xs={24} md={8}>
            <Form.Item name="yearsOfExperience" label="Years of experience">
              <InputNumber min={0} max={60} style={{ width: '100%' }} />
            </Form.Item>
          </Col>
          <Col xs={24} md={8}>
            <Form.Item name="linkedinUrl" label="LinkedIn URL" rules={[{ type: 'url' }]}>
              <Input />
            </Form.Item>
          </Col>
          <Col xs={24} md={12}>
            <Form.Item name="githubUrl" label="GitHub URL" rules={[{ type: 'url' }]}>
              <Input />
            </Form.Item>
          </Col>
          <Col xs={24} md={12}>
            <Form.Item name="summary" label="Summary">
              <Input />
            </Form.Item>
          </Col>
        </Row>
        <Tabs
          items={[
            {
              key: 'paste',
              label: 'Resume (paste text)',
              children: (
                <Form.Item name="resumeText" extra="The claim extractor (M0) reads this plain-text resume.">
                  <Input.TextArea rows={12} placeholder="Paste the resume here…" />
                </Form.Item>
              ),
            },
            {
              key: 'upload',
              label: 'Resume (upload file)',
              children: (
                <Card size="small">
                  <Paragraph type="secondary">
                    PDF, Word (.docx), TXT or Markdown, up to 10 MB. The backend extracts the text into the
                    resume fields (POST /api/local/candidates/&#123;userId&#125;/resume). The file is uploaded
                    after the candidate is saved. Old .doc files and scanned PDFs cannot be read: save a .doc
                    as .docx or PDF first.
                  </Paragraph>
                  <Upload
                    accept=".pdf,.docx,.txt,.md,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain,text/markdown"
                    maxCount={1}
                    beforeUpload={(f) => {
                      setPendingFile(f);
                      return false;
                    }}
                    onRemove={() => setPendingFile(null)}
                  >
                    <Button icon={<UploadOutlined />}>Choose file</Button>
                  </Upload>
                </Card>
              ),
            },
            {
              key: 'avatar',
              label: 'Profile picture',
              children: (
                <Card size="small">
                  <Paragraph type="secondary">
                    JPEG, PNG or WebP, up to 5 MB. This is the reference photo the face-verification check
                    compares with a webcam frame from the interview; without one the check reads “no
                    reference”. Uploaded after the candidate is saved.
                  </Paragraph>
                  {current?.avatarUrl ? (
                    <img
                      src={current.avatarUrl}
                      alt="Current profile"
                      style={{ width: 96, height: 96, objectFit: 'cover', borderRadius: 8, marginBottom: 12, display: 'block' }}
                    />
                  ) : null}
                  <Upload
                    accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp"
                    maxCount={1}
                    beforeUpload={(f) => {
                      setPendingAvatar(f);
                      return false;
                    }}
                    onRemove={() => setPendingAvatar(null)}
                  >
                    <Button icon={<UploadOutlined />}>Choose photo</Button>
                  </Upload>
                </Card>
              ),
            },
            {
              key: 'parsed',
              label: 'Parsed resume JSON (optional)',
              children: (
                <Form.Item
                  name="parsedResumeData"
                  extra="Optional structured profile (Turing parsed-resume shape) — leave empty to rely on the text."
                >
                  <Input.TextArea rows={12} style={{ fontFamily: 'monospace', fontSize: 12 }} />
                </Form.Item>
              ),
            },
          ]}
        />
      </Form>
    </Modal>
  );
};
