import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Card, Space, Spin, Tag, Typography } from 'antd';
import { AudioOutlined } from '@ant-design/icons';
import { Link, useParams } from 'react-router-dom';
import { api, ApiError, errorMessage } from '@/api/client';
import type { AlanTurn, MockFeedbackPoint, MockInterviewStatus } from '@/api/types';
import { setBrowserRecognitionAllowed } from '@/lib/answerCapture';
import { InterviewRoom } from './Room';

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

export default function MockInterview() {
  const { sessionId = '' } = useParams();
  return <MockSession key={sessionId} sessionId={sessionId} />;
}

function MockSession({ sessionId }: { sessionId: string }) {
  const [view, setView] = useState<MockInterviewStatus>();
  const [room, setRoom] = useState<{ stream: MediaStream; turn: AlanTurn; endsAt: number }>();
  const [busy, setBusy] = useState(false);
  const [finishing, setFinishing] = useState(false);
  const [error, setError] = useState<string>();
  const [pollError, setPollError] = useState<string>();
  const [refresh, setRefresh] = useState(0);
  const streamRef = useRef<MediaStream>();
  const resumeDeadline = useRef<number>();
  const videoRef = useRef<HTMLVideoElement>(null);
  const mounted = useRef(false);

  function stopMic() {
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = undefined;
  }

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; stopMic(); };
  }, []);

  useEffect(() => {
    if (room) return;
    let cancelled = false;
    let timer: number | undefined;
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
      } catch (e) {
        if (cancelled) return;
        setPollError(errorMessage(e));
        if (e instanceof ApiError && [401, 403, 404, 422].includes(e.status)) return;
      }
      timer = window.setTimeout(poll, 1500);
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
      if (view.status !== 'in_progress') {
        await api.consent(sessionId, { recordingConsent: true, biometricConsent: false, consentTextVersion: 'mock-1' });
        const check = await api.deviceCheck(sessionId, {
          cameraAvailable: false, microphoneAvailable: stream.getAudioTracks().some((track) => track.readyState === 'live'),
          screenShareAvailable: false,
        });
        if (!check.ready) throw new Error('Alan could not access the microphone.');
      }
      const started = await api.start(sessionId);
      if (!mounted.current) return;
      const remainingMs = started.remainingMs;
      if (remainingMs === null || remainingMs === undefined) throw new Error('The interview timer could not be loaded.');
      setRoom({ stream, turn: started.turn, endsAt: performance.now() + remainingMs });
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

  const recover = (message: string) => {
    stopMic();
    setRoom(undefined);
    setError(message);
  };

  if (room && view) {
    return (
      <InterviewRoom sessionId={sessionId} cameraStream={room.stream} videoRef={videoRef}
        firstTurn={room.turn} practice={{ ...view.setup, endsAt: room.endsAt }}
        onComplete={complete} onLeave={complete}
        onUnavailable={() => recover('Alan is temporarily unavailable. You can reconnect to this session.')}
        onEnded={recover}
      />
    );
  }

  const canStart = view?.planReady && ['created', 'consent_pending', 'device_check', 'ready', 'in_progress'].includes(view.status);
  const feedback = view?.feedback;
  return (
    <main style={{ maxWidth: 720, margin: '0 auto', padding: '32px 16px' }}>
      <Space direction="vertical" size="large" style={{ width: '100%' }}>
        <Link to="/mock-interview">← Mock Interview</Link>
        <div>
          <Title level={3} style={{ margin: '0 0 8px' }}>
            {feedback ? 'Practice feedback' : 'Mock Interview with Alan'}
          </Title>
          {view && <Space wrap><Text strong>{view.setup.topic}</Text><Tag>{view.setup.difficulty}</Tag>
            <Tag>{view.setup.durationMinutes} min</Tag></Space>}
        </div>
        {(error || pollError) && <Alert type="error" showIcon message={error ?? pollError} />}
        {feedback && (
          <>
            <Text type="secondary">{feedback.answerCount} spoken {feedback.answerCount === 1 ? 'response' : 'responses'}</Text>
            <FeedbackList title="What went well" points={feedback.strengths} />
            <FeedbackList title="What to improve" points={feedback.improvements} />
            {feedback.notAssessed.length > 0 && (
              <Card size="small" title="Not assessed"><Text>{feedback.notAssessed.join(', ')}</Text></Card>
            )}
            <Card size="small" title="Next practice step"><Text>{feedback.nextStep}</Text></Card>
            <Link to="/mock-interview" state={{ setup: view?.setup }}>Practice again</Link>
          </>
        )}
        {!view && !pollError && <Spin />}
        {view?.planFailed && <Alert type="warning" showIcon message={view.retryPending
          ? 'Alan is retrying question preparation…'
          : 'Alan couldn’t prepare the questions. Start a new session from Mock Interview.'} />}
        {view && !view.planReady && !view.planFailed && (
          <Space><Spin size="small" /><Text>Alan is preparing your questions…</Text></Space>
        )}
        {view?.status === 'abandoned' && <Text>This practice session has ended.</Text>}
        {view?.status === 'failed' && <Alert type="warning" showIcon message={view.retryPending
          ? 'Alan is retrying the feedback…'
          : 'Alan couldn’t prepare feedback for this session.'}
          action={!view.retryPending && <Button loading={busy} onClick={retryFeedback}>Retry feedback</Button>} />}
        {(view?.status === 'processing' || (finishing && !error && view?.status === 'in_progress')) && (
          <Space><Spin size="small" /><Text>Alan is preparing your feedback…</Text></Space>
        )}
        {canStart && !finishing && (
          <Card>
            <Paragraph type="secondary">Use your microphone to speak with Alan. Headphones help keep his voice out of your recording.</Paragraph>
            <Button type="primary" icon={<AudioOutlined />} loading={busy} onClick={start}>
              {view.status === 'in_progress' ? 'Resume interview' : 'Enable microphone and start'}
            </Button>
          </Card>
        )}
        {finishing && error && view?.status === 'in_progress' && (
          <Button type="primary" onClick={complete}>Retry finishing</Button>
        )}
      </Space>
    </main>
  );
}
