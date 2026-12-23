import React, { useEffect, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Col,
  Input,
  Progress,
  Rate,
  Result,
  Row,
  Space,
  Tag,
  Typography,
} from 'antd';
import {
  AudioOutlined,
  CameraOutlined,
  CheckCircleFilled,
  CloseCircleFilled,
  DesktopOutlined,
  MessageOutlined,
  SoundOutlined,
  WifiOutlined,
} from '@ant-design/icons';
import type {
  BuddyInterviewTestStatusResponse,
  CheckBuddySpeechBody,
  CheckBuddySpeechResponse,
} from '@/api/types';
import { blobToDataUrl, detectBrowser, detectOs, formatDuration, networkInfo, pickAudioMimeType } from '@/lib/media';
import { currentVoice, speakWithBrowser } from '@/lib/tts';
import { AnswerCapture, DEFAULT_TURN_DETECTION, speechRecognitionSupported } from '@/lib/answerCapture';

const { Title, Text, Paragraph } = Typography;

export const BUDDY_INTERVIEWER_UNAVAILABLE_MESSAGE =
  "We're facing a technical issue on our side and are working on a fix. Please try again later.";

export const CONSENT_TEXT_VERSION = 'buddy-local-consent-v1';

export const Shell: React.FC<{ children: React.ReactNode; width?: number }> = ({ children, width = 760 }) => (
  <div style={{ maxWidth: width, margin: '0 auto', padding: '32px 16px' }}>{children}</div>
);

// ─── Meet Buddy ──────────────────────────────────────────────────────────────

export const IntroScreen: React.FC<{
  testStatus: BuddyInterviewTestStatusResponse | null;
  busy: boolean;
  warning?: string | null;
  onContinue: () => void;
  /** Practice interview: fullscreen not required; switching and copy/paste allowed but recorded. */
  mock?: boolean;
}> = ({ testStatus, busy, warning, onContinue, mock }) => {
  const [agreed, setAgreed] = useState(false);
  const total = testStatus?.currentState?.durationInSec?.total;
  return (
    <Shell>
      <Card>
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <div style={{ textAlign: 'center' }}>
            <div className="buddy-orb" />
            <Title level={3} style={{ marginTop: 16, marginBottom: 4 }}>
              Meet Buddy, your AI interviewer
            </Title>
            <Text type="secondary">{testStatus?.challenge?.name ?? 'Buddy interview'}</Text>
          </div>
          <Paragraph>
            Buddy will have a short spoken conversation with you about your background and experience.
            He asks a question out loud, you answer naturally — when you stop speaking Buddy moves on.
            {total ? ` Plan for about ${Math.round(total / 60)} minutes.` : ''}
          </Paragraph>
          <ul style={{ marginTop: 0 }}>
            <li>Use a quiet room, a working camera and microphone, and Chrome or Edge.</li>
            {mock ? (
              <li>
                This is a practice interview: you don&apos;t need fullscreen, and you may switch tabs or windows and
                copy and paste. Those actions are noted in your session so you can review them afterwards.
              </li>
            ) : (
              <li>Stay in this tab and in fullscreen — leaving it is recorded.</li>
            )}
            <li>Your camera, microphone and the conversation are recorded for review.</li>
          </ul>
          {warning && <Alert type="warning" showIcon message={warning} />}
          {!speechRecognitionSupported() && (
            <Alert
              type="info"
              showIcon
              message="This browser cannot transcribe speech itself"
              description="That is fine when this server transcribes your answers (the speech test in the device check confirms it). If that test fails, use Chrome or Edge."
            />
          )}
          <Checkbox checked={agreed} onChange={(e) => setAgreed(e.target.checked)}>
            I understand this interview is conducted by an AI and consent to take part.
          </Checkbox>
          <Button type="primary" size="large" block disabled={!agreed} loading={busy} onClick={onContinue}>
            Continue
          </Button>
        </Space>
      </Card>
    </Shell>
  );
};

// ─── Welcome back (returning after a disconnect) ────────────────────────────

export const WelcomeBackScreen: React.FC<{
  /** Time left to return; null when nothing is counting down. */
  secondsLeft: number | null;
  busy: boolean;
  onContinue: () => void;
  onExpired: () => void;
}> = ({ secondsLeft, busy, onContinue, onExpired }) => {
  const [left, setLeft] = useState(secondsLeft);
  const expired = useRef(onExpired);
  expired.current = onExpired;
  useEffect(() => {
    if (secondsLeft === null) return;
    const until = performance.now() + secondsLeft * 1000;
    const timer = window.setInterval(() => {
      const now = Math.max(0, Math.ceil((until - performance.now()) / 1000));
      setLeft(now);
      if (now > 0) return;
      window.clearInterval(timer);
      expired.current();
    }, 500);
    return () => window.clearInterval(timer);
  }, [secondsLeft]);
  return (
    <Shell>
      <Card>
        <Space direction="vertical" size="large" style={{ width: '100%', textAlign: 'center' }}>
          <div className="buddy-orb" />
          <Title level={3} style={{ margin: 0 }}>
            Welcome back
          </Title>
          <Paragraph style={{ margin: 0 }}>
            Your answers so far are saved. Check your camera, microphone and screen share again, and Buddy will repeat
            the question you were on.
          </Paragraph>
          {left !== null && <Text type="secondary">Your interview is paused. Continue within {formatDuration(left * 1000)}.</Text>}
          <Button type="primary" size="large" onClick={onContinue} loading={busy}>
            Continue interview
          </Button>
        </Space>
      </Card>
    </Shell>
  );
};

// ─── Consent ────────────────────────────────────────────────────────────────

export const ConsentScreen: React.FC<{
  biometricRequired: boolean;
  busy: boolean;
  error?: string | null;
  onSubmit: (v: { recordingConsent: boolean; biometricConsent: boolean }) => void;
}> = ({ biometricRequired, busy, error, onSubmit }) => {
  const [rec, setRec] = useState(false);
  const [bio, setBio] = useState(false);
  return (
    <Shell>
      <Card title="Recording & biometric consent">
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <Paragraph>
            To evaluate your interview fairly, we record your camera, microphone and the conversation
            transcript. Recordings are reviewed by our team and used only to assess this application.
          </Paragraph>
          <Paragraph>
            We also capture periodic still frames from your camera to confirm that the same person takes
            the whole interview. These are signals for a human reviewer — they never fail an interview
            automatically.
          </Paragraph>
          <Checkbox checked={rec} onChange={(e) => setRec(e.target.checked)}>
            I consent to audio and video recording of this interview. <Text type="danger">*</Text>
          </Checkbox>
          <Checkbox checked={bio} onChange={(e) => setBio(e.target.checked)}>
            I consent to face snapshots being used for identity verification
            {biometricRequired ? <Text type="danger"> *</Text> : ' (optional)'}.
          </Checkbox>
          {error && <Alert type="error" showIcon message={error} />}
          <Button
            type="primary"
            size="large"
            block
            disabled={!rec || (biometricRequired && !bio)}
            loading={busy}
            onClick={() => onSubmit({ recordingConsent: rec, biometricConsent: bio })}
          >
            Agree and continue
          </Button>
        </Space>
      </Card>
    </Shell>
  );
};

// ─── Device check ───────────────────────────────────────────────────────────

const Check: React.FC<{ ok: boolean | null; label: React.ReactNode; extra?: React.ReactNode }> = ({
  ok,
  label,
  extra,
}) => (
  <Space style={{ justifyContent: 'space-between', width: '100%' }}>
    <Space>
      {ok === true ? (
        <CheckCircleFilled style={{ color: '#52c41a' }} />
      ) : ok === false ? (
        <CloseCircleFilled style={{ color: '#ff4d4f' }} />
      ) : (
        <span style={{ display: 'inline-block', width: 14 }} />
      )}
      {label}
    </Space>
    {extra}
  </Space>
);

export interface DeviceCheckResult {
  cameraStream: MediaStream;
  screenStream: MediaStream | null;
  body: {
    browser: string;
    os: string;
    cameraAvailable: boolean;
    cameraResolution?: string;
    microphoneAvailable: boolean;
    screenShareAvailable: boolean;
    networkQuality?: string;
  };
  videoEl: HTMLVideoElement | null;
}

/** The sentence the candidate reads in the device check's speech test. */
export const SPEECH_TEST_SENTENCE = 'I am ready to start my interview';

type SpeechTest =
  | { state: 'idle' }
  | { state: 'listening'; heard: string }
  | { state: 'checking' }
  | { state: 'done'; result: CheckBuddySpeechResponse; roundTripMs: number }
  | { state: 'error'; message: string };

const seconds = (ms: number): string => `${(ms / 1000).toFixed(1)} s`;

export interface SpeechCheckStatus {
  /** The sentence was understood. */
  ok: boolean;
  /** A test is recording or being checked. */
  busy: boolean;
  /** Two attempts failed: the candidate may go on, with a warning. */
  skippable: boolean;
}

/**
 * The spoken-sentence test: the candidate reads one sentence and it goes
 * through the recognition the interview will use. A working microphone level
 * alone does not prove Buddy can hear words. Shared by the assigned interview's
 * device check and the mock interview.
 */
export const SpeechCheck: React.FC<{
  stream: MediaStream | null;
  onSpeechCheck: (body: CheckBuddySpeechBody) => Promise<CheckBuddySpeechResponse>;
  onChange?: (status: SpeechCheckStatus) => void;
}> = ({ stream, onSpeechCheck, onChange }) => {
  const [speech, setSpeech] = useState<SpeechTest>({ state: 'idle' });
  const [speechFails, setSpeechFails] = useState(0);
  const speechCap = useRef<AnswerCapture | null>(null);
  const micOk = Boolean(stream?.getAudioTracks().some((t) => t.readyState === 'live'));
  const speechOk = speech.state === 'done' && speech.result.usable;
  const speechBusy = speech.state === 'listening' || speech.state === 'checking';
  // The test must not be a dead end: after two failed attempts the candidate may
  // go on, with a plain warning that Buddy may not understand them.
  const speechSkippable = !speechOk && speechFails >= 2;

  useEffect(
    () => () => {
      speechCap.current?.cancel();
      speechCap.current = null;
    },
    []
  );

  useEffect(() => {
    onChange?.({ ok: speechOk, busy: speechBusy, skippable: speechSkippable });
  }, [onChange, speechOk, speechBusy, speechSkippable]);

  const runSpeechTest = () => {
    if (!stream || speechCap.current) return;
    setSpeech({ state: 'listening', heard: '' });
    let finished = false;
    let hardStop = 0;
    const finishTest = async () => {
      if (finished) return;
      finished = true;
      window.clearTimeout(hardStop);
      const cap = speechCap.current;
      speechCap.current = null;
      if (!cap) return;
      const r = await cap.stop();
      setSpeech({ state: 'checking' });
      try {
        // "AA==" = one zero byte: the route needs a payload even when this
        // browser recorded nothing, and that is then reported as such.
        const audio = r.blob.size > 0 ? await blobToDataUrl(r.blob) : 'AA==';
        const t0 = performance.now();
        const result = await onSpeechCheck({
          audio,
          mimeType: r.mimeType,
          clientTranscript: r.transcript.slice(0, 1000),
          expectedText: SPEECH_TEST_SENTENCE,
        });
        setSpeech({ state: 'done', result, roundTripMs: Math.round(performance.now() - t0) });
        if (!result.usable) setSpeechFails((n) => n + 1);
      } catch (e) {
        setSpeech({ state: 'error', message: (e as Error).message || 'The speech test could not be completed.' });
        setSpeechFails((n) => n + 1);
      }
    };
    const cap = new AnswerCapture(
      new MediaStream(stream.getAudioTracks()),
      DEFAULT_TURN_DETECTION,
      {
        onTranscript: (f, i) =>
          setSpeech((s) => (s.state === 'listening' ? { state: 'listening', heard: `${f} ${i}`.trim() } : s)),
        onAutoEnd: () => void finishTest(),
        onNoSpeech: () => void finishTest(),
      },
      { mimeType: pickAudioMimeType(), noSpeechTimeoutMs: 8000 }
    );
    speechCap.current = cap;
    hardStop = window.setTimeout(() => void finishTest(), 15000);
    cap.start();
  };

  return (
    <div>
      <Check
        ok={speech.state === 'done' ? speech.result.usable : speech.state === 'error' ? false : null}
        label={
          <span>
            <MessageOutlined /> Speech test
          </span>
        }
        extra={
          <Button
            size="small"
            onClick={runSpeechTest}
            disabled={!micOk || speechBusy}
            loading={speech.state === 'checking'}
          >
            {speech.state === 'idle' ? 'Start' : speech.state === 'listening' ? 'Listening…' : 'Try again'}
          </Button>
        }
      />
      <Text type="secondary" style={{ fontSize: 12 }}>
        Press Start and say: “{SPEECH_TEST_SENTENCE}”.
      </Text>
      {speech.state === 'listening' && speech.heard && (
        <div>
          <Text type="secondary">{speech.heard}</Text>
        </div>
      )}
      {speech.state === 'error' && <Alert style={{ marginTop: 8 }} type="error" showIcon message={speech.message} />}
      {speech.state === 'done' && speech.result.usable && (
        <div style={{ marginTop: 4 }}>
          <Text>Heard: “{speech.result.heardText}”</Text>
          <br />
          <Text type="secondary" style={{ fontSize: 12 }}>
            {speech.result.heardBy === 'whisper'
              ? `Recognised on this server${
                  speech.result.sttLatencyMs != null ? ` in ${seconds(speech.result.sttLatencyMs)}` : ''
                }; answer back in ${seconds(speech.roundTripMs)}.`
              : "Recognised by your browser's online service — this needs internet for the whole interview."}
          </Text>
        </div>
      )}
      {speech.state === 'done' && !speech.result.usable && (
        <Alert
          style={{ marginTop: 8 }}
          type="error"
          showIcon
          message={
            speech.result.problem === 'not_understood'
              ? `Heard “${speech.result.heardText}”, which is not the sentence. Try again, a little slower.`
              : 'Buddy could not make out any words.'
          }
          description={
            speech.result.problem === 'not_understood'
              ? undefined
              : speech.result.provider !== 'whisper' && !speechRecognitionSupported()
                ? 'This browser cannot transcribe speech and this server is not set up to. Use Chrome or Edge, or install local speech recognition on the server.'
                : 'Check that the right microphone is selected, move closer to it and try again.'
          }
        />
      )}
    </div>
  );
};

export const DeviceCheckScreen: React.FC<{
  busy: boolean;
  error?: string | null;
  missing?: string[];
  onSubmit: (r: DeviceCheckResult) => void;
  /** Fired the moment an entire-screen share starts (screen snapshots begin here). */
  onScreenShare?: (stream: MediaStream) => void;
  /**
   * Sends one spoken sentence through the recognition the interview will use.
   * When given, the candidate cannot continue until the sentence was understood
   * — a working microphone level alone does not prove Buddy can hear words.
   */
  onSpeechCheck?: (body: CheckBuddySpeechBody) => Promise<CheckBuddySpeechResponse>;
  /** Practice interview: a window or tab share is accepted too. */
  anySurface?: boolean;
}> = ({ busy, error, missing, onSubmit, onScreenShare, onSpeechCheck, anySurface }) => {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [stream, setStream] = useState<MediaStream | null>(null);
  const [screen, setScreen] = useState<MediaStream | null>(null);
  const [screenNote, setScreenNote] = useState<string | null>(null);
  const [mediaError, setMediaError] = useState<string | null>(null);
  const [level, setLevel] = useState(0);
  const [peak, setPeak] = useState(0);
  const [speakerOk, setSpeakerOk] = useState<boolean | null>(null);
  const [resolution, setResolution] = useState<string | undefined>();
  const [speechStatus, setSpeechStatus] = useState<SpeechCheckStatus>({ ok: false, busy: false, skippable: false });
  const ni = networkInfo();

  const requestMedia = async () => {
    setMediaError(null);
    try {
      const s = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      setStream(s);
      const st = s.getVideoTracks()[0]?.getSettings();
      if (st?.width && st?.height) setResolution(`${st.width}x${st.height}`);
    } catch (e) {
      setMediaError((e as Error).message || 'Permission denied');
    }
  };

  useEffect(() => {
    void requestMedia();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (videoRef.current && stream) videoRef.current.srcObject = stream;
    if (!stream || !stream.getAudioTracks().length) return;
    const Ctx = window.AudioContext || (window as any).webkitAudioContext;
    const ctx = new Ctx();
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 1024;
    ctx.createMediaStreamSource(stream).connect(analyser);
    const buf = new Float32Array(analyser.fftSize);
    let raf = 0;
    const tick = () => {
      analyser.getFloatTimeDomainData(buf);
      let sum = 0;
      for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
      const l = Math.min(1, Math.sqrt(sum / buf.length) * 8);
      setLevel(l);
      setPeak((p) => Math.max(p, l));
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf);
      ctx.close().catch(() => undefined);
    };
  }, [stream]);

  const shareScreen = async () => {
    setScreenNote(null);
    try {
      const s = await navigator.mediaDevices.getDisplayMedia({
        video: { displaySurface: 'monitor' } as MediaTrackConstraints,
        audio: false,
      });
      const surface = (s.getVideoTracks()[0]?.getSettings() as any)?.displaySurface;
      if (surface && surface !== 'monitor' && !anySurface) {
        setScreenNote('Please share your entire screen (not a window or tab).');
        s.getTracks().forEach((t) => t.stop());
        return;
      }
      s.getVideoTracks()[0]?.addEventListener('ended', () => setScreen(null));
      setScreen(s);
      onScreenShare?.(s);
    } catch (e) {
      setScreenNote((e as Error).message || 'Screen share was not granted');
    }
  };

  const testSpeaker = () => {
    const h = speakWithBrowser('Hi, this is Buddy. If you can hear me clearly, your speakers are working.');
    h.done.then(() => setSpeakerOk((v) => (v === null ? null : v)));
    setSpeakerOk(null);
  };

  const cameraOk = Boolean(stream?.getVideoTracks().some((t) => t.readyState === 'live'));
  const micOk = Boolean(stream?.getAudioTracks().some((t) => t.readyState === 'live'));
  const screenOk = Boolean(screen?.getVideoTracks().some((t) => t.readyState === 'live'));
  const micHeard = peak > 0.08;
  const { ok: speechOk, busy: speechBusy, skippable: speechSkippable } = speechStatus;
  const voice = currentVoice();

  return (
    <Shell width={980}>
      <Card title="Check your camera, microphone, speakers and screen">
        <Row gutter={[24, 24]}>
          <Col xs={24} md={12}>
            <video ref={videoRef} autoPlay muted playsInline className="buddy-video" />
            {mediaError && (
              <Alert
                style={{ marginTop: 12 }}
                type="error"
                showIcon
                message="Camera / microphone unavailable"
                description={mediaError}
                action={<Button onClick={requestMedia}>Retry</Button>}
              />
            )}
          </Col>
          <Col xs={24} md={12}>
            <Space direction="vertical" size="middle" style={{ width: '100%' }}>
              <Check
                ok={stream ? cameraOk : null}
                label={
                  <span>
                    <CameraOutlined /> Camera
                  </span>
                }
                extra={resolution && <Tag>{resolution}</Tag>}
              />
              <div>
                <Check
                  ok={stream ? micOk && micHeard : null}
                  label={
                    <span>
                      <AudioOutlined /> Microphone {micOk && !micHeard && <Text type="secondary">— say something</Text>}
                    </span>
                  }
                />
                <Progress
                  percent={Math.round(level * 100)}
                  showInfo={false}
                  size="small"
                  strokeColor={level > 0.08 ? '#52c41a' : undefined}
                />
              </div>
              <Check
                ok={speakerOk}
                label={
                  <span>
                    <SoundOutlined /> Speakers
                  </span>
                }
                extra={
                  <Space>
                    <Button size="small" onClick={testSpeaker}>
                      Play test
                    </Button>
                    <Button size="small" type={speakerOk ? 'primary' : 'default'} onClick={() => setSpeakerOk(true)}>
                      I heard it
                    </Button>
                  </Space>
                }
              />
              {voice && (
                <Text type={voice.local ? 'secondary' : 'warning'} style={{ fontSize: 12 }}>
                  Buddy&apos;s voice: {voice.name}
                  {voice.local ? ' (on this device)' : ' — a network voice; it needs internet and can start late'}
                </Text>
              )}
              {onSpeechCheck && (
                <SpeechCheck stream={stream} onSpeechCheck={onSpeechCheck} onChange={setSpeechStatus} />
              )}
              <Check
                ok={screen ? screenOk : null}
                label={
                  <span>
                    <DesktopOutlined /> Screen share (entire screen)
                  </span>
                }
                extra={
                  <Button size="small" onClick={shareScreen} disabled={screenOk}>
                    {screenOk ? 'Sharing' : 'Share screen'}
                  </Button>
                }
              />
              {screenNote && <Text type="warning">{screenNote}</Text>}
              <Check
                ok={ni.effectiveType ? ['4g'].includes(ni.effectiveType) : null}
                label={
                  <span>
                    <WifiOutlined /> Network
                  </span>
                }
                extra={
                  <Text type="secondary">
                    {ni.effectiveType ?? 'unknown'}
                    {ni.downlink ? ` · ${ni.downlink} Mbps` : ''}
                  </Text>
                }
              />
              <Text type="secondary" style={{ fontSize: 12 }}>
                {detectBrowser()} on {detectOs()}
              </Text>
              {missing && missing.length > 0 && (
                <Alert type="error" showIcon message={`Still missing: ${missing.join(', ')}`} />
              )}
              {error && <Alert type="error" showIcon message={error} />}
              <Button
                type="primary"
                size="large"
                block
                loading={busy}
                disabled={!stream || speechBusy || (Boolean(onSpeechCheck) && !speechOk && !speechSkippable)}
                onClick={() =>
                  stream &&
                  onSubmit({
                    cameraStream: stream,
                    screenStream: screen,
                    videoEl: videoRef.current,
                    body: {
                      browser: detectBrowser(),
                      os: detectOs(),
                      cameraAvailable: cameraOk,
                      cameraResolution: resolution,
                      microphoneAvailable: micOk,
                      screenShareAvailable: screenOk,
                      networkQuality: ni.effectiveType,
                    },
                  })
                }
              >
                Continue
              </Button>
              {onSpeechCheck && !speechOk && stream && !speechSkippable && (
                <Text type="secondary" style={{ fontSize: 12 }}>
                  Pass the speech test to continue.
                </Text>
              )}
              {onSpeechCheck && speechSkippable && (
                <Alert
                  type="warning"
                  showIcon
                  message="The speech test has not passed"
                  description="You can continue, but Buddy may not understand your answers. Trying again with a different microphone or browser is safer."
                />
              )}
            </Space>
          </Col>
        </Row>
      </Card>
    </Shell>
  );
};

// ─── Ready ──────────────────────────────────────────────────────────────────

export const ReadyScreen: React.FC<{
  recordingState: 'preparing' | 'ready' | 'failed';
  planReady: boolean;
  busy: boolean;
  error?: string | null;
  onStart: () => void;
}> = ({ recordingState, planReady, busy, error, onStart }) => (
  <Shell>
    <Card>
      <Space direction="vertical" size="large" style={{ width: '100%', textAlign: 'center' }}>
        <div className={planReady ? 'buddy-orb' : 'buddy-orb thinking'} />
        <Title level={3} style={{ margin: 0 }}>
          {planReady ? 'You’re all set' : 'Preparing your interview questions…'}
        </Title>
        <Paragraph type="secondary" style={{ margin: 0 }}>
          Buddy will speak first. Answer out loud; when you pause, Buddy takes his turn. You can also press
          “Done answering”. The interview opens in fullscreen.
        </Paragraph>
        {planReady && (
          <Tag color={recordingState === 'ready' ? 'green' : recordingState === 'failed' ? 'orange' : 'blue'}>
            recording {recordingState === 'preparing' ? 'warming up…' : recordingState}
          </Tag>
        )}
        {error && <Alert type="error" showIcon message={error} style={{ textAlign: 'left' }} />}
        <Button type="primary" size="large" onClick={onStart} loading={busy} disabled={!planReady}>
          Start interview
        </Button>
      </Space>
    </Card>
  </Shell>
);

// ─── Feedback / Thanks / messages ───────────────────────────────────────────

const FEEDBACK_TAGS = [
  'Felt natural',
  'Questions were relevant',
  'Easy to follow',
  'Too fast',
  'Interrupted me',
  'Hard to understand',
  'Felt robotic',
  'Technical issues',
];

export const FeedbackScreen: React.FC<{
  busy: boolean;
  error?: string | null;
  onSubmit: (v: { rating?: number; tags?: string[]; comment?: string }) => void;
  onSkip: () => void;
}> = ({ busy, error, onSubmit, onSkip }) => {
  const [rating, setRating] = useState(0);
  const [tags, setTags] = useState<string[]>([]);
  const [comment, setComment] = useState('');
  return (
    <Shell>
      <Card>
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <Result
            status="success"
            title="Interview complete"
            subTitle="Thanks! Your answers are being processed."
            style={{ padding: 8 }}
          />
          <Title level={5} style={{ margin: 0 }}>
            How did the AI interviewer feel?
          </Title>
          <Rate value={rating} onChange={setRating} />
          <Space size={[6, 6]} wrap>
            {FEEDBACK_TAGS.map((t) => (
              <Tag.CheckableTag
                key={t}
                checked={tags.includes(t)}
                onChange={(c) => setTags((prev) => (c ? [...prev, t] : prev.filter((x) => x !== t)))}
              >
                {t}
              </Tag.CheckableTag>
            ))}
          </Space>
          <Input.TextArea
            rows={4}
            maxLength={2000}
            showCount
            placeholder="Anything else you'd like to tell us? (optional)"
            value={comment}
            onChange={(e) => setComment(e.target.value)}
          />
          {error && <Alert type="error" showIcon message={error} />}
          <Space style={{ justifyContent: 'flex-end', width: '100%' }}>
            <Button onClick={onSkip}>Skip</Button>
            <Button
              type="primary"
              loading={busy}
              disabled={!rating && !tags.length && !comment.trim()}
              onClick={() =>
                onSubmit({
                  ...(rating ? { rating } : {}),
                  ...(tags.length ? { tags } : {}),
                  ...(comment.trim() ? { comment: comment.trim() } : {}),
                })
              }
            >
              Send feedback
            </Button>
          </Space>
        </Space>
      </Card>
    </Shell>
  );
};

export const MessageScreen: React.FC<{
  status: 'success' | 'info' | 'warning' | 'error';
  title: string;
  subTitle?: React.ReactNode;
  extra?: React.ReactNode;
}> = ({ status, title, subTitle, extra }) => (
  <Shell>
    <Card>
      <Result status={status} title={title} subTitle={subTitle} extra={extra} />
    </Card>
  </Shell>
);
