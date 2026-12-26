import { useCallback, useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { App, Alert, Button, Card, Checkbox, Col, Empty, Form, Input, List, Modal, Popconfirm, Row, Select, Skeleton, Space, Tabs, Tag, Typography, Upload } from 'antd';
import { ArrowLeftOutlined, CloudUploadOutlined, FileTextOutlined, PlusOutlined } from '@ant-design/icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import ResumeEditor, { levelOptions, ResumeBuilder } from './ResumeEditor';
import ResumeReport, { AtsPanel, ScoreCard } from './ResumeReport';
import { downloadResume, resumeApi } from './resumeApi';
import type { AnalysisOptions, Job, Report, Resume, Suggestion } from './resumeApi';
import './resume.css';

const { Title, Text, Paragraph } = Typography;
const defaultOptions = { role: '', level: '', locale: '', jd: '', semantic: true };
const active = (job?: Job | null) => !!job && (job.status === 'waiting' || job.status === 'active');
const messageFor = (error: unknown) => error instanceof Error ? error.message : 'The request could not be completed.';

function MarketImport({ open, onClose, onImported }: { open: boolean; onClose: () => void; onImported: (id: string) => void }) {
  const [form] = Form.useForm<{ name: string; asOf: string; location?: string; level?: string; postings: string }>();
  const [saving, setSaving] = useState(false);
  const { message } = App.useApp();
  return <Modal title="Import job postings" open={open} onCancel={onClose} footer={null} destroyOnClose>
    <Form layout="vertical" form={form} preserve={false} initialValues={{ asOf: new Date().toLocaleDateString('en-CA'), level: '' }} onFinish={async (values) => {
      setSaving(true);
      try {
        let postings: unknown;
        try { postings = JSON.parse(values.postings); } catch { throw new Error('Paste a valid JSON array of job postings.'); }
        if (!Array.isArray(postings) || !postings.length) throw new Error('Add at least one posting.');
        const result = await resumeApi.importSnapshot({ ...values, postings, location: values.location || '' });
        onImported(result.id);
      } catch (error) { message.error(messageFor(error)); } finally { setSaving(false); }
    }}>
      <Form.Item name="name" label="Snapshot name" rules={[{ required: true }]}><Input maxLength={100} placeholder="Backend jobs in Bengaluru" /></Form.Item>
      <div className="resume-fields">
        <Form.Item name="asOf" label="Collection date" rules={[{ required: true }]}><Input type="date" /></Form.Item>
        <Form.Item name="location" label="Location"><Input maxLength={100} /></Form.Item>
        <Form.Item name="level" label="Seniority"><Select options={levelOptions} /></Form.Item>
      </div>
      <Form.Item name="postings" label="Postings as JSON" rules={[{ required: true }]} extra="Include title and description for each posting. Employer is optional. Up to 250 postings per snapshot.">
        <Input.TextArea rows={5} placeholder={'[{"title":"Backend engineer","employer":"Example","description":"Experience developing Python and PostgreSQL services."}]'} />
      </Form.Item>
      <Button htmlType="submit" type="primary" loading={saving}>Save local snapshot</Button>
    </Form>
  </Modal>;
}

function ResumeHome() {
  const navigate = useNavigate();
  const cache = useQueryClient();
  const { message } = App.useApp();
  const [uploading, setUploading] = useState(false);
  const [building, setBuilding] = useState(false);
  const [creating, setCreating] = useState(false);
  const resumes = useQuery(['resumes'], resumeApi.list);
  const open = (resume: Resume) => {
    cache.setQueryData(['resume', resume.id], resume);
    void cache.invalidateQueries(['resumes']);
    navigate(`/admin/resumes/${resume.id}`);
  };
  const create = async (text: string) => {
    setCreating(true);
    try { open(await resumeApi.create({ name: text.split('\n')[0]?.trim().slice(0, 180) || 'Untitled resume', text, confirmed: !!text.trim() })); }
    catch (error) { message.error(messageFor(error)); } finally { setCreating(false); }
  };
  return <>
    <div className="resume-hero"><div><Title level={4}>Resume scorer</Title><Paragraph>Review a resume, check what document parsers can read, and tailor it to a job.</Paragraph></div>
      <Tag className="resume-local-tag">Local workspace</Tag></div>
    {resumes.isError && <Alert type="error" showIcon message={messageFor(resumes.error)} />}
    {!resumes.isError && <Row gutter={[16, 16]}>
      <Col xs={24} lg={15}><Card size="small" className="resume-upload-card">
        <Upload.Dragger accept=".pdf,.docx,.txt,.md" disabled={uploading} showUploadList={false} multiple={false}
          beforeUpload={(file) => {
            if (file.size > 8 * 1024 * 1024) { message.error('Choose a file of up to 8 MB.'); return Upload.LIST_IGNORE; }
            setUploading(true);
            resumeApi.upload(file).then(open).catch((error) => message.error(messageFor(error))).finally(() => setUploading(false));
            return Upload.LIST_IGNORE;
          }}><CloudUploadOutlined className="resume-upload-icon" /><Title level={4}>{uploading ? 'Reading document…' : 'Upload a resume'}</Title>
          <Text type="secondary">Drop a PDF, DOCX, TXT, or Markdown file here or click to browse. Up to 8 MB.</Text></Upload.Dragger>
      </Card></Col>
      <Col xs={24} lg={9}><Card className="resume-create-card" size="small"><FileTextOutlined className="resume-upload-icon" />
        <Title level={4}>Start a resume</Title><Paragraph type="secondary">Build from details you supply, or open a blank editor.</Paragraph>
        <Space wrap><Button type="primary" icon={<PlusOutlined />} onClick={() => setBuilding(true)}>Build resume</Button>
          <Button loading={creating} onClick={() => create('')}>Blank draft</Button></Space>
      </Card></Col>
      <Col span={24}><Card title="Saved resumes" size="small">
        <List loading={resumes.isLoading} dataSource={resumes.data || []} locale={{ emptyText: 'Your uploaded and created resumes will appear here.' }} renderItem={(resume) =>
          <List.Item actions={[<Button key="open" onClick={() => navigate(`/admin/resumes/${resume.id}`)}>Open</Button>]}>
            <List.Item.Meta avatar={<FileTextOutlined />} title={<Button type="link" className="resume-list-name" onClick={() => navigate(`/admin/resumes/${resume.id}`)}>{resume.name}</Button>}
              description={`Version ${resume.revision} · ${new Date(resume.updatedAt).toLocaleDateString()}`} />
          </List.Item>} />
      </Card></Col>
    </Row>}
    <Modal title="Build a resume" open={building} onCancel={() => setBuilding(false)} footer={null} destroyOnClose>
      {creating ? <Skeleton active /> : <ResumeBuilder creation onInsert={create} />}
    </Modal>
  </>;
}

function ResumeWorkspace({ id }: { id: string }) {
  const { message } = App.useApp();
  const cache = useQueryClient();
  const navigate = useNavigate();
  const [options, setOptions] = useState<Omit<AnalysisOptions, 'revision'>>(defaultOptions);
  const [target, setTarget] = useState('general');
  const [marketImport, setMarketImport] = useState(false);
  const [startedAnalysis, setStartedAnalysis] = useState<Job | null>(null);
  const [startedRewrite, setStartedRewrite] = useState<Job | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [rewriting, setRewriting] = useState(false);
  const [tab, setTab] = useState('assessment');
  const [jump, setJump] = useState<{ line: number } | null>(null);
  const [dirty, setDirty] = useState(false);
  const [setupLoaded, setSetupLoaded] = useState(false);
  const resume = useQuery(['resume', id], () => resumeApi.get(id));
  const revision = resume.data?.revision;
  const latestReport = useQuery(['resume-report', id, revision], () => resumeApi.report(id, revision!), { enabled: !!revision });
  const initialAts = useQuery(['resume-ats', id], () => resumeApi.ats(id), { enabled: !!resume.data?.originalAvailable && !latestReport.data, staleTime: 120000 });
  const challenges = useQuery(['resume-challenges'], api.listChallenges, { enabled: target === 'challenge', staleTime: 120000 });
  const snapshots = useQuery(['resume-market'], resumeApi.snapshots, { staleTime: 60000 });
  const analysisJob = startedAnalysis?.revision === revision ? startedAnalysis : resume.data?.jobs?.find((job) => job.kind === 'analysis' && active(job));
  const rewriteJob = startedRewrite?.revision === revision ? startedRewrite : resume.data?.jobs?.find((job) => job.kind === 'rewrite' && (active(job) || job.status === 'completed'));
  const analysis = useQuery(['resume-job', analysisJob?.id], () => resumeApi.job(analysisJob!.id), {
    enabled: !!analysisJob, refetchInterval: (job) => active(job) || !job ? 1000 : false, retry: 1,
  });
  const rewrite = useQuery(['resume-job', rewriteJob?.id], () => resumeApi.job(rewriteJob!.id), {
    enabled: !!rewriteJob, refetchInterval: (job) => active(job) || !job ? 1000 : false, retry: 1,
  });
  const currentAnalysis = analysis.data || analysisJob;
  const currentRewrite = rewrite.data || rewriteJob;
  const loadedReport = currentAnalysis?.result && 'quality' in currentAnalysis.result ? currentAnalysis.result : latestReport.data;
  const report: Report | null = loadedReport?.revision === revision ? loadedReport ?? null : null;
  const suggestions: Suggestion[] = currentRewrite?.result && 'suggestions' in currentRewrite.result ? currentRewrite.result.suggestions : [];
  const handleError = useCallback((error: unknown) => { message.error(messageFor(error)); }, [message]);

  useEffect(() => {
    if (setupLoaded || !latestReport.isSuccess) return;
    setSetupLoaded(true);
    const selected = latestReport.data?.options;
    if (selected) {
      setOptions({ ...selected, challengeId: selected.challengeId ?? undefined, snapshotId: selected.snapshotId ?? undefined });
      setTarget(selected.challengeId ? 'challenge' : selected.jd ? 'paste' : 'general');
    }
  }, [latestReport.data, latestReport.isSuccess, setupLoaded]);

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  const run = async (force: boolean) => {
    if (!revision) return;
    setSubmitting(true);
    try {
      const job = await resumeApi.analyze(id, { ...options, revision, force, jd: target === 'paste' ? options.jd.trim() : '',
        challengeId: target === 'challenge' ? options.challengeId : undefined });
      setStartedAnalysis(job);
      cache.setQueryData(['resume-job', job.id], job);
    } catch (error) { handleError(error); } finally { setSubmitting(false); }
  };
  const onRewrite = async (lineIds: string[]) => {
    if (!revision) return;
    setRewriting(true);
    try {
      const retryDismissed = suggestions.some((item) => item.dismissed && lineIds.includes(item.lineId));
      const job = await resumeApi.rewrite(id, { revision, lineIds, semantic: options.semantic, force: retryDismissed });
      setStartedRewrite(job);
      cache.setQueryData(['resume-job', job.id], job);
    } catch (error) { handleError(error); } finally { setRewriting(false); }
  };
  const cancel = async (job: Job) => {
    try { cache.setQueryData(['resume-job', job.id], await resumeApi.cancel(job.id)); } catch (error) { handleError(error); }
  };
  const dismiss = async (suggestion: Suggestion) => {
    const [runId] = suggestion.id.split(':');
    try { cache.setQueryData(['resume-job', runId], await resumeApi.dismiss(id, runId, suggestion.lineId)); } catch (error) { handleError(error); }
  };
  const saved = (value: Resume) => {
    cache.setQueryData(['resume', id], value);
    void cache.invalidateQueries(['resumes']);
    setJump(null);
    message.success(`Version ${value.revision} saved.`);
  };
  const back = () => { if (!dirty || window.confirm('Leave this resume and discard unsaved changes?')) navigate('/admin/resumes'); };
  const pending = active(currentAnalysis);
  const patch = <K extends keyof typeof options>(key: K, value: (typeof options)[K]) => setOptions((current) => ({ ...current, [key]: value }));

  if (resume.isLoading) return <Skeleton active />;
  if (!resume.data) return <><Button icon={<ArrowLeftOutlined />} onClick={back}>All resumes</Button><Alert type="error" showIcon message={messageFor(resume.error)} /></>;
  const data = resume.data;
  return <>
    <Button className="resume-back" type="text" icon={<ArrowLeftOutlined />} onClick={back}>All resumes</Button>
    <div className="resume-hero"><div><Title level={4}>{data.name}</Title><Text type="secondary">Version {data.revision}{data.format ? ` · ${data.format.toUpperCase()} upload` : ' · Buddy draft'}</Text></div>
      <Popconfirm title="Delete this resume and its saved versions?" okText="Delete" okButtonProps={{ danger: true }} onConfirm={async () => {
        try { await resumeApi.remove(id); void cache.invalidateQueries(['resumes']); navigate('/admin/resumes'); } catch (error) { handleError(error); }
      }}><Button danger type="text">Delete</Button></Popconfirm></div>
    <Tabs activeKey={tab} onChange={setTab} items={[
      { key: 'assessment', label: 'Assessment', children: <>
        <Card title="Analysis setup" size="small" className="resume-setup">
          <div className="resume-fields">
            <label>Target role<Input value={options.role} maxLength={120} onChange={(e) => patch('role', e.target.value)} placeholder="Backend engineer" /></label>
            <label>Career level<Select value={options.level} options={levelOptions} onChange={(value) => patch('level', value)} /></label>
            <label>Locale<Input value={options.locale} maxLength={80} onChange={(e) => patch('locale', e.target.value)} placeholder="English (India)" /></label>
          </div>
          <div className="resume-fields">
            <label>Job target<Select value={target} onChange={setTarget} options={[{ value: 'general', label: 'General review' }, { value: 'paste', label: 'Paste a job description' }, { value: 'challenge', label: 'Use a Buddy challenge' }]} /></label>
            {target === 'challenge' && <label>Buddy challenge<Select showSearch optionFilterProp="label" aria-label="Buddy challenge" value={options.challengeId} loading={challenges.isLoading}
              placeholder="Select a challenge" onChange={(value) => patch('challengeId', value)} options={(challenges.data || [])
                .filter((item) => !!(item.jobDescription || item.challengeDescription)).map((item) => ({ value: item.challengeId, label: item.jobTitle || item.challengeName || `Challenge ${item.challengeId}` }))} /></label>}
            <label>Market snapshot<Select allowClear value={options.snapshotId} onChange={(value) => patch('snapshotId', value)} placeholder="Optional"
              options={(snapshots.data || []).map((item) => ({ value: item.id, label: `${item.name} · ${item.data.jobCount} postings` }))} /></label>
          </div>
          {target === 'paste' && <label>Job description<Input.TextArea value={options.jd} maxLength={16000} onChange={(e) => patch('jd', e.target.value)} rows={5} /></label>}
          <div className="resume-toolbar resume-analysis-actions">
            <Space wrap><Checkbox checked={options.semantic} onChange={(e) => patch('semantic', e.target.checked)}>Use the local model</Checkbox><Button type="link" onClick={() => setMarketImport(true)}>Import job postings</Button></Space>
            <Space wrap>{report && !pending && <Button disabled={dirty} onClick={() => run(true)}>Refresh score</Button>}
              <Button type="primary" disabled={dirty || (!data.version.text.trim() && !data.originalAvailable) || target === 'challenge' && !options.challengeId || target === 'paste' && !options.jd.trim()}
                loading={submitting || pending} onClick={() => run(false)}>Run assessment</Button></Space>
          </div>
          {dirty && <Text type="secondary">Save the draft before scoring a new version.</Text>}
          {pending && currentAnalysis && <Alert type="info" showIcon message={currentAnalysis.status === 'waiting' ? 'Assessment queued' : 'Reviewing this version'} action={<Button size="small" onClick={() => cancel(currentAnalysis)}>Cancel</Button>} />}
          {currentAnalysis?.status === 'failed' && <Alert type="error" showIcon message={currentAnalysis.error || 'Assessment failed.'} />}
          {currentAnalysis?.status === 'completed' && (currentAnalysis.result as { partial?: boolean } | null)?.partial && (
            <Alert type="warning" showIcon message="Some model checks did not run (the local model was unavailable). Run the assessment again to complete them; finished checks are reused." />
          )}
          {currentAnalysis?.status === 'cancelled' && <Alert type="info" message="Assessment cancelled." />}
          {analysis.isError && <Alert type="warning" showIcon message="The job status could not be refreshed. Reload to reconnect." />}
        </Card>
        {report ? <ResumeReport report={report} onEvidence={(line) => { setJump({ line }); setTab('editor'); }}
          onDownload={data.originalAvailable ? () => downloadResume(data, 'original', 'classic').catch(handleError) : undefined} /> :
          latestReport.isLoading && !pending ? <Skeleton active /> : initialAts.data && <Row gutter={[16, 16]}>
            <Col xs={24} md={7}><ScoreCard label="ATS readiness" value={initialAts.data} /></Col>
            <Col xs={24} md={17}><AtsPanel ats={initialAts.data} onDownload={() => downloadResume(data, 'original', 'classic').catch(handleError)} /></Col>
          </Row>}
      </> },
      { key: 'editor', label: 'Editor', children: <>
        {active(currentRewrite) && currentRewrite && <Alert className="resume-editor-alert" showIcon type="info" message="Preparing suggestions" action={<Button size="small" onClick={() => cancel(currentRewrite)}>Cancel</Button>} />}
        {currentRewrite?.status === 'failed' && <Alert type="error" showIcon message={currentRewrite.error || 'Suggestions failed.'} />}
        <ResumeEditor key={data.revision} resume={data} report={report} jump={jump} suggestions={suggestions} rewritePending={rewriting || active(currentRewrite)}
          onRewrite={onRewrite} onDismiss={dismiss} onSaved={saved} onError={handleError} onDirty={setDirty} />
      </> },
    ]} />
    <MarketImport open={marketImport} onClose={() => setMarketImport(false)} onImported={(snapshotId) => {
      patch('snapshotId', snapshotId); void cache.invalidateQueries(['resume-market']); setMarketImport(false);
    }} />
  </>;
}

export default function ResumeScorerPage() {
  const { resumeId } = useParams();
  return <main className="resume-workspace">{resumeId ? <ResumeWorkspace key={resumeId} id={resumeId} /> : <ResumeHome />}</main>;
}
