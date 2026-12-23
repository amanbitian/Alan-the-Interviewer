import React, { useEffect, useRef, useState } from 'react';
import {
  Alert, App, Button, Card, Checkbox, Col, Descriptions, Empty, Input, List, Popconfirm, Progress, Radio, Row, Select, Slider, Space,
  Tag, Tooltip,
  Typography, Upload,
} from 'antd';
import {
  AudioOutlined, CheckCircleOutlined, DeleteOutlined, PauseCircleOutlined, ReloadOutlined, SoundOutlined,
  StopOutlined, UploadOutlined,
} from '@ant-design/icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, api, errorMessage, getToken } from '@/api/client';
import type { VoicePageData, VoiceProfile, VoiceSaveReport, VoiceTone } from '@/api/types';
import { blobToDataUrl, pickAudioMimeType } from '@/lib/media';

const { Title, Text, Paragraph } = Typography;

const PREVIEW_TEXT = 'Thanks, that helps. Can you walk me through how you measured the impact of that change?';
const EXAMPLES = [
  'Today is Monday.',
  "Hi, welcome to your interview. Let's start with your most recent project.",
  PREVIEW_TEXT,
  'Interesting. What would you do differently if you built it again?',
  "Take your time; there's no rush.",
];

/** Fetch an audio response with the admin token and return a playable URL. */
async function fetchAudio(url: string, body: unknown): Promise<{ src: string; blob: Blob; synthMs: number; audioMs: number }> {
  const token = getToken('admin');
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try {
      message = (await res.json()).message || message;
    } catch {
      /* not JSON */
    }
    throw new Error(message);
  }
  const blob = await res.blob();
  return {
    src: URL.createObjectURL(blob),
    blob,
    synthMs: Number(res.headers.get('X-Synth-Ms') || 0),
    audioMs: Number(res.headers.get('X-Audio-Ms') || 0),
  };
}

const seconds = (ms: number) => `${(ms / 1000).toFixed(1)} s`;

const DEFAULT_TONE: VoiceTone = { exaggeration: 0.5, cfgWeight: 0.5 };
const sameTone = (a: VoiceTone, b: VoiceTone) =>
  Math.abs(a.exaggeration - b.exaggeration) < 0.001 && Math.abs(a.cfgWeight - b.cfgWeight) < 0.001;
const toneLabel = (t: VoiceTone) => `expressiveness ${t.exaggeration.toFixed(2)}, pace ${t.cfgWeight.toFixed(2)}`;

// ── recorder ─────────────────────────────────────────────────────────────────
interface Take {
  blob: Blob;
  url: string;
  mimeType: string;
  ms: number;
}

const Recorder: React.FC<{ minSeconds: number; maxSeconds: number; onTake: (t: Take | null) => void; take: Take | null }> = ({
  minSeconds, maxSeconds, onTake, take,
}) => {
  const [recording, setRecording] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [level, setLevel] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const stopRef = useRef<() => void>(() => undefined);

  useEffect(() => () => stopRef.current(), []);

  const start = async () => {
    setError(null);
    onTake(null);
    let stream: MediaStream;
    try {
      // Raw audio: echo cancellation and noise suppression change the voice the clone learns.
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1 },
      });
    } catch (e) {
      setError(`Microphone not available: ${(e as Error).message}`);
      return;
    }
    const mimeType = pickAudioMimeType();
    const rec = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
    const chunks: Blob[] = [];
    const ctx = new AudioContext();
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 1024;
    ctx.createMediaStreamSource(stream).connect(analyser);
    const buf = new Float32Array(analyser.fftSize);
    const t0 = performance.now();
    let raf = 0;
    const tick = () => {
      analyser.getFloatTimeDomainData(buf);
      let sum = 0;
      for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
      setLevel(Math.min(1, Math.sqrt(sum / buf.length) * 6));
      const ms = performance.now() - t0;
      setElapsed(ms);
      if (ms >= maxSeconds * 1000) stopRef.current();
      else raf = requestAnimationFrame(tick);
    };
    rec.ondataavailable = (e) => e.data.size && chunks.push(e.data);
    rec.onstop = () => {
      cancelAnimationFrame(raf);
      stream.getTracks().forEach((t) => t.stop());
      ctx.close().catch(() => undefined);
      const blob = new Blob(chunks, { type: rec.mimeType || mimeType || 'audio/webm' });
      onTake({ blob, url: URL.createObjectURL(blob), mimeType: blob.type, ms: performance.now() - t0 });
      setRecording(false);
      setLevel(0);
    };
    stopRef.current = () => {
      if (rec.state !== 'inactive') rec.stop();
    };
    rec.start(1000);
    setRecording(true);
    raf = requestAnimationFrame(tick);
  };

  const enough = elapsed >= minSeconds * 1000;
  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Space wrap>
        {!recording ? (
          <Button type="primary" icon={take ? <ReloadOutlined /> : <AudioOutlined />} onClick={start}>
            {take ? 'Record again' : 'Start recording'}
          </Button>
        ) : (
          <Button danger icon={<StopOutlined />} onClick={() => stopRef.current()}>
            Stop
          </Button>
        )}
        {recording && (
          <Tag color={enough ? 'green' : 'blue'}>
            Recording {seconds(elapsed)} {enough ? '' : `· keep reading (at least ${minSeconds} s)`}
          </Tag>
        )}
        {!recording && take && <Text type="secondary">Take: {seconds(take.ms)}</Text>}
      </Space>
      {recording && <Progress percent={Math.round(level * 100)} showInfo={false} size="small"
        strokeColor={level > 0.9 ? '#ff4d4f' : level > 0.15 ? '#52c41a' : undefined} />}
      {recording && level > 0.9 && <Text type="danger">Too loud: move back from the microphone.</Text>}
      {!recording && take && <audio controls src={take.url} style={{ width: '100%' }} />}
      {error && <Alert type="error" showIcon message={error} />}
    </Space>
  );
};

// ── page ─────────────────────────────────────────────────────────────────────
export const VoicePage: React.FC = () => {
  const { message } = App.useApp();
  const qc = useQueryClient();
  const page = useQuery<VoicePageData>(['voice-page'], api.getVoicePage, { refetchInterval: (d) => (d?.engine?.ready ? false : 5000) });
  const [name, setName] = useState('My voice');
  const [consent, setConsent] = useState(false);
  const [method, setMethod] = useState<'chatterbox' | 'voicestudio'>('chatterbox');
  const [take, setTake] = useState<Take | null>(null);
  const [upload, setUpload] = useState<{ dataUrl: string; mimeType: string; name: string } | null>(null);
  const [saveError, setSaveError] = useState<{ problems: string[]; report?: VoiceSaveReport } | null>(null);
  const [lastReport, setLastReport] = useState<VoiceSaveReport | null>(null);
  const [previewText, setPreviewText] = useState(PREVIEW_TEXT);
  const [previewing, setPreviewing] = useState<string | null>(null);
  const [previewInfo, setPreviewInfo] = useState<Record<string, string>>({});
  const [tryVoiceId, setTryVoiceId] = useState<string | undefined>();
  const [clips, setClips] = useState<{ id: string; voice: string; profileId: string; text: string; src: string; info: string;
    blob: Blob; tone: VoiceTone; audioMs: number; kept?: boolean }[]>([]);
  // Unsaved slider positions per voice (absent: the voice's saved tone).
  const [toneDraft, setToneDraft] = useState<Record<string, VoiceTone>>({});

  const refresh = () => qc.invalidateQueries(['voice-page']);

  const save = useMutation(
    async () => {
      const audio = upload ? upload.dataUrl : await blobToDataUrl(take!.blob);
      return api.createVoiceProfile({ name, audio, mimeType: upload ? upload.mimeType : take!.mimeType, consent, engine: method });
    },
    {
      onSuccess: (r) => {
        const engineError = (r as { engineError?: string }).engineError;
        if (engineError) message.warning(engineError);
        else message.success('Voice saved. Preview it, then choose “Use for Buddy”.');
        setSaveError(null);
        setLastReport(r.report);
        setTake(null);
        setUpload(null);
        refresh();
      },
      onError: (e) => {
        const data = e instanceof ApiError ? (e.body as { data?: { problems?: string[]; report?: VoiceSaveReport } })?.data : undefined;
        setSaveError({ problems: data?.problems ?? [errorMessage(e)], report: data?.report });
      },
    }
  );
  const activate = useMutation((id: string | null) => api.setActiveVoice(id), {
    onSuccess: (_r, id) => {
      message.success(id ? 'Buddy now speaks with this voice.' : 'Buddy is back to the browser voice.');
      refresh();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  const remove = useMutation((id: string) => api.deleteVoiceProfile(id), {
    onSuccess: () => {
      message.success('Voice deleted. You can restore it from Deleted voices.');
      refresh();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  const restore = useMutation((id: string) => api.restoreVoiceProfile(id), {
    onSuccess: () => {
      message.success('Voice restored.');
      refresh();
    },
    onError: (e) => message.error(errorMessage(e)),
  });

  const saveTone = useMutation((v: { id: string; tone: VoiceTone }) => api.setVoiceTone(v.id, v.tone), {
    onSuccess: (_r, v) => {
      message.success('Saved. Buddy speaks this voice with this tone from the next question.');
      setToneDraft((m) => {
        const { [v.id]: _done, ...rest } = m;
        return rest;
      });
      refresh();
    },
    onError: (e) => message.error(errorMessage(e)),
  });

  const switchEngine = useMutation((v: { id: string; engine: 'chatterbox' | 'voicestudio' }) => api.setVoiceEngine(v.id, v.engine), {
    onSuccess: (_r, v) => {
      message.success(v.engine === 'voicestudio' ? 'This voice now speaks through VoiceStudio (cloned from the same recording).'
        : "This voice now speaks through Buddy's voice server.");
      refresh();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  const engineReady = (p: VoiceProfile) => (p.engine === 'voicestudio' ? !!d?.voicestudio?.ready : !!engine?.ready);

  const speak = async (p: VoiceProfile, text: string, tone?: VoiceTone) => {
    setPreviewing(p.id);
    try {
      const r = await fetchAudio(`/api/local/voice/profiles/${p.id}/preview`, tone ? { text, tone } : { text });
      const used = tone ?? p.tone;
      setPreviewInfo((m) => ({ ...m, [p.id]: `${seconds(r.audioMs)} of speech made in ${seconds(r.synthMs)}` }));
      setClips((list) => [{ id: `${Date.now()}`, voice: p.name, profileId: p.id, text, src: r.src, blob: r.blob, tone: used,
        audioMs: r.audioMs, info: `${toneLabel(used)} · ${seconds(r.audioMs)} of speech · made in ${seconds(r.synthMs)}` },
        ...list].slice(0, 5));
    } catch (e) {
      message.error((e as Error).message);
    } finally {
      setPreviewing(null);
    }
  };
  const preview = (p: VoiceProfile) => speak(p, previewText);

  const keepClip = useMutation(async (c: (typeof clips)[number]) => {
    const audio = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.onerror = () => reject(reader.error);
      reader.readAsDataURL(c.blob);
    });
    return api.keepVoiceClip(c.profileId, { text: c.text, audio, tone: c.tone, audioMs: c.audioMs });
  }, {
    onSuccess: (_r, c) => {
      setClips((list) => list.map((x) => (x.id === c.id ? { ...x, kept: true } : x)));
      message.success(`Kept with ${c.voice}, in the voice store.`);
      refresh();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  const hideClip = useMutation((id: string) => api.deleteVoiceClip(id), {
    onSuccess: () => {
      message.success('Clip removed from the list (its file stays in the voice store).');
      refresh();
    },
    onError: (e) => message.error(errorMessage(e)),
  });

  const d = page.data;
  const engine = d?.engine;
  const canSave = consent && (take !== null || upload !== null) && !save.isLoading;

  return (
    <Space direction="vertical" size="large" style={{ width: '100%', maxWidth: 900 }}>
      <div>
        <Title level={4} style={{ marginBottom: 4 }}>Buddy&apos;s voice</Title>
        <Paragraph type="secondary" style={{ margin: 0 }}>
          Record yourself reading the guide and Buddy can speak interview questions in your voice. The voice is made on
          this computer (Chatterbox, open source) and every clip it makes carries an inaudible watermark.
        </Paragraph>
      </div>

      {page.error && <Alert type="error" showIcon message={errorMessage(page.error)} />}
      {engine && (
        engine.ready ? (
          <Alert type="success" showIcon message={`Voice engine ready · ${engine.engine ?? 'chatterbox'} on ${engine.device ?? 'cpu'}`} />
        ) : engine.reachable && engine.loading ? (
          <Alert type="info" showIcon message="The voice engine is loading its model (about a minute)…" />
        ) : (
          <Alert
            type="warning"
            showIcon
            message="The voice engine is not running"
            description={
              <>
                {engine.error && <div style={{ marginBottom: 6 }}>{engine.error}</div>}
                Start it with <Text code>voice\start_voice.ps1</Text>. You can still record and save a voice now; until the
                engine runs, Buddy uses the browser voice.
              </>
            }
          />
        )
      )}

      {d?.voicestudio && (
        <Alert type={d.voicestudio.ready ? 'success' : 'info'} showIcon
          message={d.voicestudio.ready
            ? <>Second engine ready: VoiceStudio ({d.voicestudio.model}) · <a href="http://127.0.0.1:3900" target="_blank" rel="noreferrer">open VoiceStudio</a></>
            : 'Second engine: VoiceStudio is not running (optional)'}
          description={d.voicestudio.ready
            ? 'Pick "Engine: VoiceStudio" on a voice to have it cloned there from the same recording. VoxCPM2 is Apache-2.0 (commercial use allowed); label AI voice in published videos.'
            : d.voicestudio.error} />
      )}
      <Card title="Record a new voice" size="small">
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <Text type="secondary">
            Use a quiet room, sit about an arm&apos;s length from the microphone, and read the text below at the pace you
            would use in an interview. It takes about 30 seconds.
          </Text>
          <Input addonBefore="Name" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} style={{ maxWidth: 420 }} />
          <Card size="small" style={{ background: 'var(--ant-color-fill-quaternary, rgba(0,0,0,0.02))' }}>
            <Text type="secondary" style={{ fontSize: 12 }}>READ THIS ALOUD</Text>
            <Paragraph style={{ fontSize: 18, lineHeight: 1.7, margin: '6px 0 0' }}>{d?.guideText ?? '…'}</Paragraph>
          </Card>
          <Recorder minSeconds={d?.minSeconds ?? 10} maxSeconds={d?.maxSeconds ?? 120} take={take}
            onTake={(t) => { setTake(t); if (t) setUpload(null); setSaveError(null); }} />
          <Space wrap>
            <Upload
              accept="audio/*"
              showUploadList={false}
              beforeUpload={(file) => {
                void blobToDataUrl(file).then((dataUrl) => {
                  setUpload({ dataUrl, mimeType: file.type || 'audio/wav', name: file.name });
                  setTake(null);
                  setSaveError(null);
                });
                return false;
              }}
            >
              <Button icon={<UploadOutlined />} size="small">Or upload a recording of the guide</Button>
            </Upload>
            {upload && <Tag closable onClose={() => setUpload(null)}>{upload.name}</Tag>}
          </Space>
          <div>
            <Text strong>Cloning method </Text>
            <Radio.Group value={method} onChange={(e) => setMethod(e.target.value)} optionType="button" buttonStyle="solid"
              options={[
                { value: 'chatterbox', label: 'Buddy voice server (Chatterbox, GPU)' },
                { value: 'voicestudio', label: 'VoiceStudio (VoxCPM2)', disabled: !d?.voicestudio?.ready },
              ]} />
            <div>
              <Text type="secondary" style={{ fontSize: 12 }}>
                {method === 'voicestudio'
                  ? 'VoxCPM2: Apache-2.0 (commercial use allowed), 48 kHz, runs on the CPU — about 3 s per second of speech. Best for previews and voiceovers.'
                  : 'Chatterbox: MIT, runs on the R9700 — first sound in about 2 s. Best for live interviews.'}
                {' '}You can switch a saved voice to the other method later.
              </Text>
            </div>
          </div>
          <Checkbox checked={consent} onChange={(e) => setConsent(e.target.checked)}>
            {d?.consentText ?? 'This is my own voice.'}
          </Checkbox>
          {saveError && (
            <Alert type="error" showIcon message="This recording can't be used yet"
              description={<ul style={{ margin: 0, paddingLeft: 18 }}>{saveError.problems.map((p) => <li key={p}>{p}</li>)}</ul>} />
          )}
          <Button type="primary" icon={<CheckCircleOutlined />} disabled={!canSave} loading={save.isLoading} onClick={() => save.mutate()}>
            Check and save voice
          </Button>
          {lastReport && (
            <Descriptions size="small" column={3} bordered>
              <Descriptions.Item label="Length">{lastReport.seconds} s</Descriptions.Item>
              <Descriptions.Item label="Loudness">{lastReport.rmsDb} dB</Descriptions.Item>
              <Descriptions.Item label="Guide read">
                {lastReport.guideMatch == null ? 'not checked' : `${Math.round(lastReport.guideMatch * 100)}%`}
              </Descriptions.Item>
            </Descriptions>
          )}
        </Space>
      </Card>

      {!!d?.profiles?.length && (() => {
        const chosen = d.profiles.find((p) => p.id === tryVoiceId) ?? d.profiles.find((p) => p.active) ?? d.profiles[0];
        const saved = chosen.tone ?? DEFAULT_TONE;
        const tone = toneDraft[chosen.id] ?? saved;
        const setTone = (patch: Partial<VoiceTone>) => setToneDraft((m) => ({ ...m, [chosen.id]: { ...tone, ...patch } }));
        const unsaved = !sameTone(tone, saved);
        return (
          <Card title="Try your voice" size="small"
            extra={<Text type="secondary" style={{ fontSize: 12 }}>Type anything; Buddy says it in the chosen voice</Text>}>
            <Space direction="vertical" size="middle" style={{ width: '100%' }}>
              <Space wrap>
                <Text>Voice</Text>
                <Select style={{ minWidth: 220 }} value={chosen.id} onChange={setTryVoiceId}
                  options={d.profiles.map((p) => ({ value: p.id, label: `${p.name}${p.active ? " (Buddy's voice)" : ''}` }))} />
              </Space>
              <Input.TextArea rows={3} maxLength={600} showCount value={previewText} onChange={(e) => setPreviewText(e.target.value)}
                placeholder="e.g. Today is Monday. Let's start with your most recent project." />
              <Space wrap size={[6, 6]}>
                <Text type="secondary" style={{ fontSize: 12 }}>Examples:</Text>
                {EXAMPLES.map((example) => (
                  <Tag key={example} style={{ cursor: 'pointer' }} onClick={() => setPreviewText(example)}>
                    {example.length > 48 ? `${example.slice(0, 46)}…` : example}
                  </Tag>
                ))}
              </Space>
              <Row gutter={[48, 8]}>
                <Col xs={24} md={12}>
                  <Text strong>Expressiveness</Text>{' '}
                  <Text type="secondary" style={{ fontSize: 12 }}>{tone.exaggeration.toFixed(2)}</Text>
                  <Slider style={{ margin: '8px 18px 24px' }} min={0.25} max={1} step={0.05} value={tone.exaggeration}
                    onChange={(v: number) => setTone({ exaggeration: v })}
                    marks={{ 0.25: 'Flat', 0.5: 'Neutral', 1: 'Lively' }} tooltip={{ formatter: (v) => v?.toFixed(2) }} />
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    Higher sounds more animated and a little faster; too high can sound theatrical.
                  </Text>
                </Col>
                <Col xs={24} md={12}>
                  <Text strong>Pace</Text>{' '}
                  <Text type="secondary" style={{ fontSize: 12 }}>{tone.cfgWeight.toFixed(2)}</Text>
                  <Slider style={{ margin: '8px 22px 24px' }} min={0.2} max={0.8} step={0.05} value={tone.cfgWeight}
                    onChange={(v: number) => setTone({ cfgWeight: v })}
                    marks={{ 0.2: 'Slower', 0.5: 'Default', 0.8: 'Brisker' }} tooltip={{ formatter: (v) => v?.toFixed(2) }} />
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    Lower is slower and more deliberate. With high expressiveness, lower pace keeps it calm.
                  </Text>
                </Col>
              </Row>
              <Space wrap>
                <Button size="small" type={unsaved ? 'primary' : 'default'} ghost={unsaved} disabled={!unsaved}
                  loading={saveTone.isLoading} onClick={() => saveTone.mutate({ id: chosen.id, tone })}>
                  Save tone for {chosen.name}
                </Button>
                <Button size="small" disabled={!unsaved} onClick={() => setToneDraft((m) => ({ ...m, [chosen.id]: saved }))}>
                  Back to saved
                </Button>
                <Button size="small" disabled={sameTone(tone, DEFAULT_TONE)} onClick={() => setTone(DEFAULT_TONE)}>
                  Defaults
                </Button>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  {unsaved ? 'Not saved: Speak uses these settings, interviews still use the saved ones.'
                    : `Saved: interviews${chosen.active ? '' : ' (once this is Buddy’s voice)'} use ${toneLabel(saved)}.`}
                </Text>
              </Space>
              <Space>
                <Button type="primary" icon={<SoundOutlined />} loading={previewing === chosen.id}
                  disabled={!engineReady(chosen) || !previewText.trim()} onClick={() => speak(chosen, previewText.trim(), tone)}>
                  Speak
                </Button>
                {!engine?.ready && <Text type="warning">The voice engine is not running.</Text>}
                <Text type="secondary" style={{ fontSize: 12 }}>Longer text takes longer: roughly 0.6 s per second of speech on the GPU.</Text>
              </Space>
              {clips.map((c) => (
                <Card key={c.id} size="small" style={{ background: 'var(--ant-color-fill-quaternary, rgba(0,0,0,0.02))' }}>
                  <Space direction="vertical" size={4} style={{ width: '100%' }}>
                    <Text>“{c.text.length > 160 ? `${c.text.slice(0, 158)}…` : c.text}”</Text>
                    <Space wrap>
                      <audio controls autoPlay={c.id === clips[0]?.id} src={c.src} style={{ height: 32 }} />
                      <Text type="secondary" style={{ fontSize: 12 }}>{c.voice} · {c.info}</Text>
                      <a href={c.src} download={`buddy-voice-${c.id}.wav`}>Download</a>
                      <Button size="small" type={c.kept ? 'default' : 'primary'} ghost={!c.kept} disabled={c.kept}
                        loading={keepClip.isLoading && keepClip.variables?.id === c.id} onClick={() => keepClip.mutate(c)}>
                        {c.kept ? 'Kept' : 'Keep this clip'}
                      </Button>
                    </Space>
                  </Space>
                </Card>
              ))}
            </Space>
          </Card>
        );
      })()}

      <Card title="Voices" size="small">
        {!d?.profiles?.length ? (
          <Empty description="No voice recorded yet" />
        ) : (
          <List
            dataSource={d.profiles}
            renderItem={(p) => (
              <List.Item
                actions={[
                  <Select key="engine" size="small" style={{ width: 230 }} value={p.engine ?? 'chatterbox'}
                    loading={switchEngine.isLoading && switchEngine.variables?.id === p.id}
                    onChange={(v) => switchEngine.mutate({ id: p.id, engine: v })}
                    options={[
                      { value: 'chatterbox', label: 'Engine: Buddy voice server (GPU)' },
                      { value: 'voicestudio', label: `Engine: VoiceStudio (${d?.voicestudio?.model ?? 'voxcpm2'})`, disabled: !d?.voicestudio?.ready },
                    ]} />,
                  <Tooltip key="pv" title={engineReady(p) ? 'Hear Buddy say the preview text in this voice' : "This voice's engine is not running"}>
                    <Button size="small" icon={<SoundOutlined />} loading={previewing === p.id} disabled={!engineReady(p)}
                      onClick={() => preview(p)}>Preview</Button>
                  </Tooltip>,
                  p.active ? (
                    <Button key="use" size="small" icon={<PauseCircleOutlined />} onClick={() => activate.mutate(null)}>Stop using</Button>
                  ) : (
                    <Button key="use" size="small" type="primary" onClick={() => activate.mutate(p.id)}>Use for Buddy</Button>
                  ),
                  <Popconfirm key="del" title="Delete this voice?" description="It moves to Deleted voices; you can restore it."
                    okText="Delete" okButtonProps={{ danger: true }} onConfirm={() => remove.mutate(p.id)}>
                    <Button size="small" danger icon={<DeleteOutlined />} />
                  </Popconfirm>,
                ]}
              >
                <List.Item.Meta
                  title={<Space>{p.name}{p.active && <Tag color="green">Buddy&apos;s voice</Tag>}
                    {p.engine === 'voicestudio' && <Tag color="purple">VoiceStudio</Tag>}</Space>}
                  description={
                    <Space direction="vertical" size={2} style={{ width: '100%' }}>
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        {p.durationS} s recorded
                        {p.guideMatch != null && ` · guide read ${Math.round(p.guideMatch * 100)}%`}
                        {p.createdAt && ` · ${new Date(p.createdAt).toLocaleString()}`}
                        {previewInfo[p.id] && ` · ${previewInfo[p.id]}`}
                      </Text>
                      {p.qualityNotes.map((n) => <Text key={n} type="warning" style={{ fontSize: 12 }}>{n}</Text>)}
                      {p.recordingUrl && <audio controls src={p.recordingUrl} style={{ height: 32, maxWidth: 360 }} />}
                      {p.originalUrl && (
                        <Text type="secondary" style={{ fontSize: 12 }}>
                          <a href={p.originalUrl} download>Original recording</a> (exactly as recorded, before trimming)
                        </Text>
                      )}
                      {!!p.clips?.length && (
                        <Space direction="vertical" size={2} style={{ width: '100%', marginTop: 4 }}>
                          <Text strong style={{ fontSize: 12 }}>Kept clips ({p.clips.length})</Text>
                          {p.clips.map((c) => (
                            <Space key={c.id} wrap size={6}>
                              {c.url && <audio controls src={c.url} style={{ height: 28, maxWidth: 300 }} />}
                              <Text style={{ fontSize: 12 }}>“{c.text.length > 70 ? `${c.text.slice(0, 68)}…` : c.text}”</Text>
                              <Text type="secondary" style={{ fontSize: 12 }}>{toneLabel(c.tone)}</Text>
                              <Popconfirm title="Remove this clip from the list?" description="Its file stays in the voice store."
                                okText="Remove" onConfirm={() => hideClip.mutate(c.id)}>
                                <Button size="small" type="text" danger icon={<DeleteOutlined />} />
                              </Popconfirm>
                            </Space>
                          ))}
                        </Space>
                      )}
                    </Space>
                  }
                />
              </List.Item>
            )}
          />
        )}
        <Paragraph type="secondary" style={{ fontSize: 12, marginTop: 12, marginBottom: 0 }}>
          While a voice is in use, Buddy speaks each question and the short “Mm-hm” in it. If the voice engine stops,
          Buddy falls back to the browser voice for that turn.
        </Paragraph>
        {d?.store && (
          <Paragraph type="secondary" style={{ fontSize: 12, marginTop: 8, marginBottom: 0 }}>
            Every voice is kept in one place for all launches of Buddy: <Text code>{d.store.database}</Text>, recordings
            in <Text code>{d.store.recordings}</Text>. A copy of the database is saved in{' '}
            <Text code>{d.store.backups}</Text> each time Buddy starts.
          </Paragraph>
        )}
      </Card>

      {!!d?.deletedProfiles?.length && (
        <Card title={`Deleted voices (${d.deletedProfiles.length})`} size="small">
          <List
            dataSource={d.deletedProfiles}
            renderItem={(p) => (
              <List.Item
                actions={[
                  <Button key="restore" size="small" loading={restore.isLoading && restore.variables === p.id}
                    onClick={() => restore.mutate(p.id)}>Restore</Button>,
                ]}
              >
                <List.Item.Meta
                  title={p.name}
                  description={
                    <Space direction="vertical" size={2} style={{ width: '100%' }}>
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        {p.durationS} s recorded
                        {p.createdAt && ` · recorded ${new Date(p.createdAt).toLocaleString()}`}
                        {p.deletedAt && ` · deleted ${new Date(p.deletedAt).toLocaleString()}`}
                      </Text>
                      {p.recordingUrl && <audio controls src={p.recordingUrl} style={{ height: 32, maxWidth: 360 }} />}
                    </Space>
                  }
                />
              </List.Item>
            )}
          />
        </Card>
      )}
    </Space>
  );
};
