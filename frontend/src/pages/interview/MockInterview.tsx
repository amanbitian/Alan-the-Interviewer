import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Card, Space, Spin, Tag, Typography } from 'antd';
import { AudioOutlined } from '@ant-design/icons';
import { Link, useParams } from 'react-router-dom';
import { api, ApiError, errorMessage } from '@/api/client';
import type { BuddyTurn, DesignPartScore, MockFeedbackPoint, MockInterviewStatus, MockTranscriptTurn } from '@/api/types';
import type { BlueprintReport, LearnReport as Lesson } from '@/api/blueprint';
import { setBrowserRecognitionAllowed } from '@/lib/answerCapture';
import { Lobby } from '@/pages/blueprint/Lobby';
import { LearnReport } from '@/pages/blueprint/LearnReport';
import { BlueprintReportView } from '@/pages/blueprint/Report';
import { InterviewRoom } from './Room';
import { SpeechCheck, type SpeechCheckStatus } from './Screens';

const { Title, Text, Paragraph } = Typography;

function FeedbackList({ title, points }: { title: string; points: MockFeedbackPoint[] }) {
  if (points.length === 0) return null;
  return (
    <Card size="small" title={title}>
      <Space direction="vertical" size="middle">
        {points.map((point, index) => (
          <div key={index}>
            <Text strong>{point.feedback}</Text>
            <Paragraph type="secondary" style={{ margin: '4px 0' }}>{point.question}</Paragraph>
            <blockquote style={{ margin: 0 }}>“{point.answer}”</blockquote>
          </div>
        ))}
      </Space>
    </Card>
  );
}

/** Design interviews: the score out of 100 and how each part did. */
function DesignScore({ feedback }: { feedback: NonNullable<MockInterviewStatus['feedback']> }) {
  if (feedback.score === undefined) return null;
  const help = (part: DesignPartScore) => [
    part.hints > 0 && `${part.hints} ${part.hints === 1 ? 'hint' : 'hints'}`,
    part.explanations > 0 && `${part.explanations} ${part.explanations === 1 ? 'explanation' : 'explanations'}`,
  ].filter(Boolean).join(', ');
  return (
    <Card size="small" title={`Your score: ${feedback.score} out of 100`}>
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        {feedback.parts?.map((part) => (
          <div key={part.label}>
            <Text strong>{part.label}: {part.answered ? `${part.score} out of ${part.maxScore}` : 'not answered'}</Text>
            {help(part) && <Text type="secondary"> (with {help(part)}, which lowers the score)</Text>}
            {part.reason && <Paragraph type="secondary" style={{ margin: '4px 0' }}>{part.reason}</Paragraph>}
            {part.missed.length > 0 && (
              <>
                <Text type="secondary">Not mentioned:</Text>
                <ul style={{ margin: '4px 0 0', paddingInlineStart: 20 }}>
                  {part.missed.map((point) => <li key={point}>{point}</li>)}
                </ul>
              </>
            )}
          </div>
        ))}
        {feedback.communication && (
          <div>
            <Text strong>How you explained it: {feedback.communication.score} out of {feedback.communication.maxScore}</Text>
            {feedback.communication.reason && (
              <Paragraph type="secondary" style={{ margin: '4px 0 0' }}>{feedback.communication.reason}</Paragraph>
            )}
          </div>
        )}
      </Space>
    </Card>
  );
}

export default function MockInterview() {
  const { sessionId = '' } = useParams();
  return <MockSession key={sessionId} sessionId={sessionId} />;
}

function MockSession({ sessionId }: { sessionId: string }) {
  const [view, setView] = useState<MockInterviewStatus>();
  const [room, setRoom] = useState<{
    stream: MediaStream; turn: BuddyTurn; earlierTurns: MockTranscriptTurn[]; endsAt: number;
  }>();
  const [busy, setBusy] = useState(false);
  const [finishing, setFinishing] = useState(false);
  const [error, setError] = useState<string>();
  const [pollError, setPollError] = useState<string>();
  const [refresh, setRefresh] = useState(0);
  // A first start reads one sentence aloud before Buddy begins: the microphone
  // being live does not prove Buddy can understand it.
  const [checking, setChecking] = useState<MediaStream>();
  const [speech, setSpeech] = useState<SpeechCheckStatus>({ ok: false, busy: false, skippable: false });
  const onSpeechChange = useCallback((status: SpeechCheckStatus) => setSpeech(status), []);
  const streamRef = useRef<MediaStream>();
  const resumeDeadline = useRef<number>();
  const videoRef = useRef<HTMLVideoElement>(null);
  const mounted = useRef(false);

  function stopMic() {
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = undefined;
    setChecking(undefined);
  }

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; stopMic(); };
  }, []);

  useEffect(() => {
    if (room) return;
    let cancelled = false;
    let timer: number | undefined;
    let wait = 1500;
    const poll = async () => {
      try {
        const current = await api.mockInterview(sessionId);
        if (cancelled) return;
        if (typeof current.browserRecognition === 'boolean') {
          setBrowserRecognitionAllowed(current.browserRecognition);
        }
        resumeDeadline.current = current.remainingMs === null ? undefined : performance.now() + current.remainingMs;
        setView(current);
        setPollError(undefined);
        const waitingForPlan = !current.planReady && !current.planFailed;
        if (!waitingForPlan && current.status !== 'processing' && !current.retryPending) return;
        // A scheduled interview may be prepared hours before it opens.
        wait = current.openAt && new Date(current.openAt).getTime() > Date.now() ? 15_000 : 1500;
      } catch (e) {
        if (cancelled) return;
        setPollError(errorMessage(e));
        if (e instanceof ApiError && [401, 403, 404, 422].includes(e.status)) return;
      }
      timer = window.setTimeout(poll, wait);
    };
    void poll();
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [refresh, room, sessionId]);

  useEffect(() => {
    if (!room) return;
    const track = room.stream.getAudioTracks()[0];
    const disconnected = () => {
      stopMic();
      setRoom(undefined);
      setError('Your microphone disconnected. Reconnect it, then resume the interview.');
    };
    track?.addEventListener('ended', disconnected);
    if (track?.readyState !== 'live') disconnected();
    return () => track?.removeEventListener('ended', disconnected);
  }, [room]);

  useEffect(() => {
    if (!checking) return;
    const track = checking.getAudioTracks()[0];
    const disconnected = () => {
      stopMic();
      setError('Your microphone disconnected. Reconnect it, then try again.');
    };
    track?.addEventListener('ended', disconnected);
    return () => track?.removeEventListener('ended', disconnected);
  }, [checking]);

  const complete = async () => {
    setFinishing(true);
    setError(undefined);
    stopMic();
    setRoom(undefined);
    try {
      await api.complete(sessionId);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setRefresh((value) => value + 1);
    }
  };

  const start = async () => {
    if (!view?.planReady) return;
    if (view.status === 'in_progress' && resumeDeadline.current !== undefined &&
        performance.now() >= resumeDeadline.current) {
      await complete();
      return;
    }
    setBusy(true);
    setError(undefined);
    try {
      if (!navigator.mediaDevices?.getUserMedia) {
        throw new Error('Microphone access needs a browser that supports recording on HTTPS or localhost.');
      }
      if (typeof MediaRecorder === 'undefined') {
        throw new Error('This browser can’t record microphone audio. Open the interview in a browser with audio recording support.');
      }
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        video: false,
      });
      if (!mounted.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      streamRef.current = stream;
      if (view.status === 'in_progress') {
        // Coming back to a running session: the timer is already counting, so
        // go straight back in rather than repeating the speech test.
        await begin(stream);
      } else {
        setChecking(stream);
      }
    } catch (e) {
      stopMic();
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const begin = async (stream: MediaStream) => {
    if (!view) return;
    setBusy(true);
    setError(undefined);
    try {
      if (view.status !== 'in_progress') {
        await api.consent(sessionId, { recordingConsent: true, biometricConsent: false, consentTextVersion: 'mock-1' });
        const check = await api.deviceCheck(sessionId, {
          cameraAvailable: false, microphoneAvailable: stream.getAudioTracks().some((track) => track.readyState === 'live'),
          screenShareAvailable: false,
        });
        if (!check.ready) throw new Error('Buddy could not access the microphone.');
      }
      const started = await api.start(sessionId);
      if (!mounted.current) return;
      const remainingMs = started.remainingMs;
      if (remainingMs === null || remainingMs === undefined) throw new Error('The interview timer could not be loaded.');
      setChecking(undefined);
      setRoom({ stream, turn: started.turn, earlierTurns: started.earlierTurns ?? [], endsAt: performance.now() + remainingMs });
    } catch (e) {
      stopMic();
      setError(errorMessage(e));
      if (e instanceof ApiError && e.status === 422) setRefresh((value) => value + 1);
    } finally {
      setBusy(false);
    }
  };

  const retryFeedback = async () => {
    setBusy(true);
    setError(undefined);
    try {
      await api.retryMockFeedback(sessionId);
      setRefresh((value) => value + 1);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const retryPlan = async () => {
    setBusy(true);
    setError(undefined);
    try {
      await api.retryMockPlan(sessionId);
      setRefresh((value) => value + 1);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const recover = (message: string) => {
    stopMic();
    setRoom(undefined);
    setError(message);
  };

  if (room && view) {
    return (
      <InterviewRoom sessionId={sessionId} cameraStream={room.stream} videoRef={videoRef}
        firstTurn={room.turn} earlierTurns={room.earlierTurns} practice={{ ...view.setup, endsAt: room.endsAt }}
        onComplete={complete} onLeave={complete}
        onUnavailable={() => recover('Buddy is temporarily unavailable. You can reconnect to this session.')}
        onEnded={recover}
      />
    );
  }

  const beforeEnd = ['created', 'consent_pending', 'device_check', 'ready', 'in_progress'].includes(view?.status);
  const canStart = view?.planReady && beforeEnd;
  const report = view?.feedback?.kind === 'blueprint' ? view.feedback as unknown as BlueprintReport : undefined;
  const feedback = report ? undefined : view?.feedback;
  // Full interviews: what to know, the scheduled time and Buddy's own checks come before the start button.
  const inLobby = view?.setup.kind === 'blueprint' && view.status !== 'in_progress' && (beforeEnd || view.status === 'preparing');
  // `design-social-1` is question 1 of the topic `design-social`.
  const designId = view?.setup.designQuestionId;
  const designPath = designId && `/design-practice/${designId.replace(/-\d+$/, '')}/${designId}`;
  const startCard = canStart && !finishing && !checking && (
    <Card>
      <Paragraph type="secondary">Use your microphone to speak with Buddy. Headphones help keep his voice out of your recording.</Paragraph>
      <Button type="primary" icon={<AudioOutlined />} loading={busy} onClick={start}>
        {view.status === 'in_progress' ? 'Resume interview' : 'Enable microphone and start'}
      </Button>
    </Card>
  );
  return (
    <main style={{ maxWidth: 720, margin: '0 auto', padding: '32px 16px' }}>
      <Space direction="vertical" size="large" style={{ width: '100%' }}>
        {designPath ? <Link to={designPath}>← Back to the question</Link> : <Link to="/mock-interview">← Mock Interview</Link>}
        <div>
          <Title level={3} style={{ margin: '0 0 8px' }}>
            {feedback || report ? 'Practice feedback' : 'Mock Interview with Buddy'}
          </Title>
          {view && <Space wrap><Text strong>{view.setup.topic}</Text><Tag>{view.setup.difficulty}</Tag>
            <Tag>{view.setup.durationMinutes} min</Tag></Space>}
        </div>
        {(error || pollError) && <Alert type="error" showIcon message={error ?? pollError} />}
        {report && (
          <>
            <Text type="secondary">{report.answerCount} spoken {report.answerCount === 1 ? 'response' : 'responses'}</Text>
            {(report as unknown as Lesson).mode === 'learn' ? <LearnReport report={report as unknown as Lesson} />
              : <BlueprintReportView sessionId={sessionId} report={report} />}
          </>
        )}
        {feedback && (
          <>
            <Text type="secondary">{feedback.answerCount} spoken {feedback.answerCount === 1 ? 'response' : 'responses'}</Text>
            <DesignScore feedback={feedback} />
            <FeedbackList title="What went well" points={feedback.strengths} />
            <FeedbackList title="What to improve" points={feedback.improvements} />
            {feedback.score === undefined && feedback.notAssessed.length > 0 && (
              <Card size="small" title="Not assessed"><Text>{feedback.notAssessed.join(', ')}</Text></Card>
            )}
            <Card size="small" title="Next practice step"><Text>{feedback.nextStep}</Text></Card>
            {designPath ? <Link to={designPath}>Practice again</Link>
              : <Link to="/mock-interview" state={{ setup: view?.setup }}>Practice again</Link>}
          </>
        )}
        {!view && !pollError && <Spin />}
        {view?.planFailed && <Alert type="warning" showIcon message={view.retryPending
          ? 'Buddy is retrying question preparation…'
          : 'Buddy couldn’t prepare the questions.'}
          action={!view.retryPending && <Button loading={busy} onClick={retryPlan}>Try again</Button>} />}
        {view && !view.planReady && !view.planFailed && (
          <Space><Spin size="small" /><Text>Buddy is preparing your questions…</Text></Space>
        )}
        {view?.status === 'abandoned' && <Text>This practice session has ended.</Text>}
        {view?.status === 'failed' && <Alert type="warning" showIcon message={view.retryPending
          ? 'Buddy is retrying the feedback…'
          : 'Buddy couldn’t prepare feedback for this session.'}
          action={!view.retryPending && <Button loading={busy} onClick={retryFeedback}>Retry feedback</Button>} />}
        {(view?.status === 'processing' || (finishing && !error && view?.status === 'in_progress')) && (
          <Space><Spin size="small" /><Text>Buddy is preparing your feedback…</Text></Space>
        )}
        {checking && !finishing && (
          <Card title="Check that Buddy can hear you">
            <Space direction="vertical" style={{ width: '100%' }}>
              <SpeechCheck stream={checking} onSpeechCheck={(body) => api.speechCheck(sessionId, body)}
                onChange={onSpeechChange} />
              {speech.skippable && (
                <Alert type="warning" showIcon message="The speech test has not passed"
                  description="You can continue, but Buddy may not understand your answers. Trying again with a different microphone or browser is safer." />
              )}
              <Space>
                <Button type="primary" loading={busy} disabled={speech.busy || (!speech.ok && !speech.skippable)}
                  onClick={() => void begin(checking)}>
                  Start interview
                </Button>
                <Button disabled={busy} onClick={stopMic}>Cancel</Button>
              </Space>
              {!speech.ok && !speech.skippable && (
                <Text type="secondary" style={{ fontSize: 12 }}>Pass the speech test to start.</Text>
              )}
            </Space>
          </Card>
        )}
        {inLobby && !finishing && !checking
          ? <Lobby view={view} onChanged={() => setRefresh((value) => value + 1)}>{startCard}</Lobby> : startCard}
        {finishing && error && view?.status === 'in_progress' && (
          <Button type="primary" onClick={complete}>Retry finishing</Button>
        )}
      </Space>
    </main>
  );
}
