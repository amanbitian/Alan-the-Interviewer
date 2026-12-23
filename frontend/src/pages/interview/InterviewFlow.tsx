/**
 * Candidate interview flow for `/interview/:trackChallengeId`.
 *
 *   buddy_interview test_status + load_problem (launcher gates)
 *   → Meet Buddy (AI-interview consent → `consentSigned`)
 *   → POST /api/buddy/sessions
 *   → consent and device-check while the local model prepares the plan
 *     (+ identity liveness snapshot; screen share
 *     starts the 12-frame / 2-minute screen snapshot capture)
 *   → prepare_recording → start → room (turn loop)
 *   → complete → feedback → thank-you            (leave → abandoned)
 *
 * Resume: closing or reloading the page pauses the interview for a few minutes
 * (test_status then carries `resumable`). "Welcome back" replaces the intro,
 * consent is not asked again, and after the device check the room recovers the
 * question from /current_turn.
 */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Button, Layout, Space, Tag, Typography } from 'antd';
import { BulbFilled, BulbOutlined } from '@ant-design/icons';
import { Link, useParams } from 'react-router-dom';
import { api, ApiError, errorMessage, getAuth } from '@/api/client';
import type {
  BuddyInterviewTestStatusResponse,
  BuddyTurn,
  GetBuddySessionStatusResponse,
  ProctoringEventType,
  SessionStatus,
} from '@/api/types';
import { TERMINAL_STATUSES } from '@/api/types';
import { browserMetadata, generateLoadProblemJwk } from '@/lib/media';
import { setBrowserRecognitionAllowed } from '@/lib/answerCapture';
import { useThemeMode } from '@/theme';
import {
  BUDDY_INTERVIEWER_UNAVAILABLE_MESSAGE,
  CONSENT_TEXT_VERSION,
  ConsentScreen,
  DeviceCheckScreen,
  type DeviceCheckResult,
  FeedbackScreen,
  IntroScreen,
  MessageScreen,
  ReadyScreen,
  WelcomeBackScreen,
} from './Screens';
import { InterviewRoom, isInterviewerUnavailable } from './Room';
import { submitLivenessWithSnapshot, useIntegrity } from './integrity';
import { startScreenSnapshotCapture } from './screenSnapshots';

type Step =
  | 'boot'
  | 'intro'
  | 'welcomeBack'
  | 'consent'
  | 'device'
  | 'ready'
  | 'room'
  | 'finishing'
  | 'feedback'
  | 'thanks'
  | 'ended'
  | 'unavailable'
  | 'planFailed'
  | 'error';

const POLL_MS = 2500;
const RETURN_EXPIRED =
  'The time to return to your earlier interview has passed. You can start a new one below.';

/** FastAPI's default 404 for a route that does not exist (vs a NotFoundError). */
const isMissingRoute = (e: unknown) =>
  e instanceof ApiError && e.status === 404 && (e.body as any)?.detail === 'Not Found';

export const InterviewFlow: React.FC = () => {
  const { trackChallengeId: tcParam } = useParams();
  const trackChallengeId = Number(tcParam);
  const { mode, toggle } = useThemeMode();

  const [step, setStep] = useState<Step>('boot');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const [testStatus, setTestStatus] = useState<BuddyInterviewTestStatusResponse | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [status, setStatus] = useState<GetBuddySessionStatusResponse | null>(null);
  const [biometricRequired, setBiometricRequired] = useState(false);
  const [pollError, setPollError] = useState<string | null>(null);
  const [missing, setMissing] = useState<string[]>([]);
  const [cameraStream, setCameraStream] = useState<MediaStream | null>(null);
  const [screenStream, setScreenStream] = useState<MediaStream | null>(null);
  const [recordingState, setRecordingState] = useState<'preparing' | 'ready' | 'failed'>('preparing');
  const [firstTurn, setFirstTurn] = useState<BuddyTurn | null>(null);
  const [endedTitle, setEndedTitle] = useState<string>('This interview has ended');
  const [proctorNote, setProctorNote] = useState<string | null>(null);
  const resuming = useRef(false);
  const roomVideoRef = useRef<HTMLVideoElement>(null);
  /** Stops the running screen-snapshot capture (one per screen share). */
  const stopScreenSnapshots = useRef<(() => void) | null>(null);
  const auth = getAuth('candidate');
  const planReady = Boolean(status?.planReady && !status.planFailed);

  // Practice mode (alan_configuration.mock_interview): no fullscreen, and
  // switching away or copy / paste is allowed — still recorded.
  const [mock, setMock] = useState(false);
  const mockRef = useRef(false);
  mockRef.current = mock;
  const enterFullscreen = useCallback(() => {
    if (!mockRef.current) document.documentElement.requestFullscreen?.().catch(() => undefined);
  }, []);

  const onProctorEvent = useCallback((t: ProctoringEventType) => {
    if (mockRef.current) {
      const practice: Partial<Record<ProctoringEventType, string>> = {
        tab_switch: 'Practice mode: switching tabs is allowed and noted in your session.',
        window_blur: 'Practice mode: switching windows is allowed and noted in your session.',
        paste: 'Practice mode: pasting is allowed and noted in your session.',
      };
      if (practice[t]) setProctorNote(practice[t] as string);
      return;
    }
    const labels: Partial<Record<ProctoringEventType, string>> = {
      tab_switch: 'Leaving the interview tab was recorded.',
      fullscreen_exit: 'Exiting fullscreen was recorded.',
      external_screen: 'An additional screen was detected and recorded.',
      screen_share_disabled: 'Screen sharing stopped — this was recorded.',
      camera_disabled: 'Your camera stopped — this was recorded.',
      mic_disabled: 'Your microphone stopped — this was recorded.',
    };
    if (labels[t]) setProctorNote(labels[t] as string);
  }, []);

  const integrity = useIntegrity({
    sessionId,
    active: step === 'room',
    cameraStream,
    screenStream,
    videoEl: () => roomVideoRef.current,
    onEvent: onProctorEvent,
  });

  const stopStreams = useCallback(() => {
    stopScreenSnapshots.current?.();
    stopScreenSnapshots.current = null;
    cameraStream?.getTracks().forEach((t) => t.stop());
    screenStream?.getTracks().forEach((t) => t.stop());
  }, [cameraStream, screenStream]);

  useEffect(() => {
    if (step === 'unavailable' || step === 'ended') stopStreams();
  }, [step, stopStreams]);

  // ── screen snapshots: start the moment the screen share starts ──────────
  // Every 10 s for two minutes (12 frames), continuing across the ready
  // screen and into the room. A re-share restarts the schedule; the server
  // caps a session at 20 frames.
  const onScreenShare = useCallback(
    (stream: MediaStream) => {
      stopScreenSnapshots.current?.();
      stopScreenSnapshots.current = sessionId ? startScreenSnapshotCapture(sessionId, stream) : null;
    },
    [sessionId]
  );
  useEffect(
    () => () => {
      stopScreenSnapshots.current?.();
      stopScreenSnapshots.current = null;
    },
    []
  );

  // ── boot: launcher status ───────────────────────────────────────────────
  useEffect(() => {
    if (!Number.isInteger(trackChallengeId) || trackChallengeId <= 0) {
      setError('Invalid interview link.');
      setStep('error');
      return;
    }
    (async () => {
      api.buddyInterviewMode(trackChallengeId).then((m) => setMock(Boolean(m?.mockInterview))).catch(() => undefined);
      try {
        const current = await api.buddyInterviewTestStatus(trackChallengeId);
        setTestStatus(current);
        if (current.resumable) {
          setStep('welcomeBack');
          return;
        }
      } catch (e) {
        if (e instanceof ApiError && (e.status === 403 || e.status === 401)) {
          setError(errorMessage(e));
          setStep('error');
          return;
        }
        if (!isMissingRoute(e)) setWarning(`Could not load interview details: ${errorMessage(e)}`);
      }
      setStep('intro');
    })();
  }, [trackChallengeId]);

  // ── page closed, reloaded or navigated away while in the room ───────────
  const inRoom = useRef<string | null>(null);
  inRoom.current = step === 'room' ? sessionId : null;
  useEffect(
    () => () => {
      // Back button inside the app: no pagehide fires, but the room is gone.
      if (inRoom.current) api.disconnected(inRoom.current).catch(() => undefined);
    },
    []
  );
  useEffect(() => {
    if (step !== 'room' || !sessionId) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    const onPageHide = () => {
      api.disconnected(sessionId).catch(() => undefined);
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    window.addEventListener('pagehide', onPageHide);
    return () => {
      window.removeEventListener('beforeunload', onBeforeUnload);
      window.removeEventListener('pagehide', onPageHide);
    };
  }, [step, sessionId]);

  // offline_plan 1.11: a failed plan offers "Try again" instead of a dead end.
  const planFailedFrom = useRef<Step>('consent');
  const [retryingPlan, setRetryingPlan] = useState(false);
  const retryPlan = useCallback(async () => {
    if (!sessionId) return;
    setRetryingPlan(true);
    setError(null);
    try {
      const s = await api.retryPlan(sessionId);
      setStatus(s);
      if (s.planFailed) setError('Preparing the interview failed again. Please try once more in a minute.');
      else setStep(planFailedFrom.current);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setRetryingPlan(false);
    }
  }, [sessionId]);

  const routeByStatus = useCallback((s: SessionStatus) => {
    if (TERMINAL_STATUSES.includes(s)) {
      setEndedTitle(
        s === 'completed' || s === 'processing'
          ? 'You have already completed this interview'
          : `This interview has ended (${s})`
      );
      setStep('ended');
      return true;
    }
    return false;
  }, []);

  // ── Meet Buddy → create session ──────────────────────────────────────────
  const createSession = async () => {
    setBusy(true);
    setWarning(null);
    try {
      try {
        const jwk = await generateLoadProblemJwk();
        await api.buddyInterviewLoadProblem(trackChallengeId, jwk);
      } catch (e) {
        if (e instanceof ApiError && e.status === 422) throw e; // "Test has already been submitted"
        if (!isMissingRoute(e)) console.warn('[buddy] load_problem failed', e);
      }
      const res = await api.createSession({
        trackChallengeId,
        roleApplied: testStatus?.challenge?.name || undefined,
        browserMetadata: browserMetadata(),
        consentSigned: true,
      });
      setSessionId(res.sessionId);
      setBiometricRequired(Boolean(res.consentRequirements?.biometricConsentRequired));
      if (routeByStatus(res.status)) return;
      resuming.current = res.status === 'in_progress';
      setStatus(null);
      // Consent was recorded before the interview started.
      setStep(resuming.current ? 'device' : 'consent');
    } catch (e) {
      if (isInterviewerUnavailable(e)) setStep('unavailable');
      else {
        setError(errorMessage(e));
        setStep('error');
      }
    } finally {
      setBusy(false);
    }
  };

  const returnToInterview = async () => {
    setBusy(true);
    try {
      // Too late means a new interview, and that needs its own consent first.
      const current = await api.buddyInterviewTestStatus(trackChallengeId);
      setTestStatus(current);
      if (!current.resumable) {
        setWarning(RETURN_EXPIRED);
        setStep('intro');
        return;
      }
    } catch (e) {
      setError(errorMessage(e));
      setStep('error');
      return;
    } finally {
      setBusy(false);
    }
    await createSession();
  };

  // ── poll while the candidate gets set up ─────────────────────────────────
  useEffect(() => {
    if (!sessionId || !['consent', 'device', 'ready'].includes(step)) return;
    let cancelled = false;
    let timer: number | undefined;
    const poll = async () => {
      try {
        const s = await api.sessionStatus(sessionId);
        if (cancelled) return;
        if (typeof s.browserRecognition === 'boolean') setBrowserRecognitionAllowed(s.browserRecognition);
        setStatus(s);
        setPollError(null);
        if (s.planFailed) {
          planFailedFrom.current = step as Step;
          setStep('planFailed');
          return;
        }
        if (routeByStatus(s.status)) return;
      } catch (e) {
        if (!cancelled) setPollError(errorMessage(e));
      }
      if (!cancelled) timer = window.setTimeout(poll, step === 'ready' ? 1000 : POLL_MS);
    };
    void poll();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [sessionId, step, routeByStatus]);

  // ── consent ─────────────────────────────────────────────────────────────
  const submitConsent = async (v: { recordingConsent: boolean; biometricConsent: boolean }) => {
    if (!sessionId) return;
    setBusy(true);
    setError(null);
    try {
      await api.consent(sessionId, { ...v, consentTextVersion: CONSENT_TEXT_VERSION });
      setStep((current) => current === 'consent' ? 'device' : current);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  // ── device check ────────────────────────────────────────────────────────
  const submitDeviceCheck = async (r: DeviceCheckResult) => {
    if (!sessionId) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.deviceCheck(sessionId, r.body);
      setMissing(res.missing ?? []);
      if (!res.ready) return;
      setCameraStream(r.cameraStream);
      setScreenStream(r.screenStream);
      // Identity check on entry: one liveness result + face snapshot.
      void submitLivenessWithSnapshot(sessionId, r.videoEl, 'identity_check_face');
      if (resuming.current) {
        setFirstTurn(null);
        enterFullscreen();
        setStep((current) => current === 'device' ? 'room' : current);
      } else {
        setStep((current) => current === 'device' ? 'ready' : current);
      }
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  // ── ready: warm the recorder ────────────────────────────────────────────
  useEffect(() => {
    if (step !== 'ready' || !sessionId || !planReady) return;
    setRecordingState('preparing');
    api
      .prepareRecording(sessionId)
      .then((r) => setRecordingState(r?.recordingReady ? 'ready' : 'failed'))
      .catch(() => setRecordingState('failed'));
  }, [step, sessionId, planReady]);

  const start = async () => {
    if (!sessionId || !planReady) return;
    setBusy(true);
    setError(null);
    enterFullscreen();
    try {
      const res = await api.start(sessionId);
      setFirstTurn(res.turn);
      setStep('room');
    } catch (e) {
      if (isInterviewerUnavailable(e)) setStep('unavailable');
      else setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  // ── room exits ──────────────────────────────────────────────────────────
  const complete = useCallback(async () => {
    if (!sessionId) return;
    setStep('finishing');
    setError(null);
    try {
      await integrity.finishRecording();
    } catch {
      /* recording is best-effort */
    }
    try {
      await api.complete(sessionId);
      setStep('feedback');
    } catch (e) {
      if (e instanceof ApiError && e.status === 422) {
        // Already completed/processing (e.g. auto-completed) — still collect feedback.
        setStep('feedback');
      } else {
        setError(errorMessage(e));
      }
    } finally {
      stopStreams();
      if (document.fullscreenElement) document.exitFullscreen().catch(() => undefined);
    }
  }, [integrity, sessionId, stopStreams]);

  const leave = useCallback(async () => {
    if (!sessionId) return;
    setStep('finishing');
    try {
      await integrity.finishRecording();
    } catch {
      /* ignore */
    }
    try {
      await api.leave(sessionId);
    } catch {
      /* ignore */
    }
    stopStreams();
    if (document.fullscreenElement) document.exitFullscreen().catch(() => undefined);
    setEndedTitle('You left the interview');
    setStep('ended');
  }, [integrity, sessionId, stopStreams]);

  const submitFeedback = async (v: { rating?: number; tags?: string[]; comment?: string }) => {
    if (!sessionId) return;
    setBusy(true);
    setError(null);
    try {
      await api.feedback(sessionId, v);
      setStep('thanks');
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  // ── render ──────────────────────────────────────────────────────────────
  const header = (
    <Layout.Header
      style={{
        background: 'var(--buddy-surface)',
        borderBottom: '1px solid var(--buddy-border)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        padding: '0 16px',
        height: 52,
        lineHeight: '52px',
      }}
    >
      <Space>
        <div className="buddy-brand-mark">B</div>
        <Typography.Text strong>Buddy interview</Typography.Text>
        {testStatus?.challenge?.name && <Tag>{testStatus.challenge.name}</Tag>}
      </Space>
      <Space>
        {auth ? (
          <Tag color="green">{auth.name ?? auth.email ?? `candidate #${auth.userId}`}</Tag>
        ) : (
          <Tag color="orange">not logged in as a candidate</Tag>
        )}
        <Button
          type="text"
          aria-label="Toggle theme"
          icon={mode === 'dark' ? <BulbFilled /> : <BulbOutlined />}
          onClick={toggle}
        />
      </Space>
    </Layout.Header>
  );

  let body: React.ReactNode = null;
  switch (step) {
    case 'boot':
      body = <MessageScreen status="info" title="Loading your interview…" />;
      break;
    case 'intro':
      body = (
        <>
          {!auth && (
            <MessageScreen
              status="warning"
              title="You are not logged in as a candidate"
              subTitle={
                <>
                  Pick a candidate on the <Link to="/start">Start interview</Link> page (or use “Start
                  interview as candidate” on Assignments). You can continue anyway if the backend has auth
                  disabled.
                </>
              }
            />
          )}
          <IntroScreen testStatus={testStatus} busy={busy} warning={warning} onContinue={createSession} mock={mock} />
        </>
      );
      break;
    case 'welcomeBack':
      body = (
        <WelcomeBackScreen
          secondsLeft={testStatus?.resumable?.secondsLeft ?? null}
          busy={busy}
          onContinue={returnToInterview}
          onExpired={() => {
            setWarning(RETURN_EXPIRED);
            setStep((current) => (current === 'welcomeBack' ? 'intro' : current));
          }}
        />
      );
      break;
    case 'consent':
      body = (
        <ConsentScreen biometricRequired={biometricRequired} busy={busy} error={error} onSubmit={submitConsent} />
      );
      break;
    case 'device':
      body = (
        <DeviceCheckScreen
          busy={busy}
          error={error}
          missing={missing}
          onSubmit={submitDeviceCheck}
          onScreenShare={onScreenShare}
          anySurface={mock}
          onSpeechCheck={sessionId ? (b) => api.speechCheck(sessionId, b) : undefined}
        />
      );
      break;
    case 'ready':
      body = (
        <ReadyScreen
          recordingState={recordingState}
          planReady={planReady}
          busy={busy}
          error={error ?? pollError}
          onStart={start}
        />
      );
      break;
    case 'room':
      body =
        sessionId && cameraStream ? (
          <InterviewRoom
            sessionId={sessionId}
            firstTurn={firstTurn}
            cameraStream={cameraStream}
            videoRef={roomVideoRef}
            durationSec={testStatus?.currentState?.durationInSec?.total || undefined}
            elapsedSec={resuming.current ? status?.elapsedSeconds : undefined}
            proctorNote={proctorNote}
            onComplete={complete}
            onLeave={leave}
            onUnavailable={() => {
              stopStreams();
              setStep('unavailable');
            }}
            onEnded={(reason) => {
              stopStreams();
              setEndedTitle('This interview is no longer in progress');
              setError(reason);
              setStep('ended');
            }}
          />
        ) : null;
      break;
    case 'finishing':
      body = error ? (
        <MessageScreen
          status="error"
          title="Could not finish the interview"
          subTitle={error}
          extra={
            <Button type="primary" onClick={complete}>
              Retry
            </Button>
          }
        />
      ) : (
        <MessageScreen status="info" title="Wrapping up…" subTitle="Uploading your recording and closing the session." />
      );
      break;
    case 'feedback':
      body = (
        <FeedbackScreen busy={busy} error={error} onSubmit={submitFeedback} onSkip={() => setStep('thanks')} />
      );
      break;
    case 'thanks':
      body = (
        <MessageScreen
          status="success"
          title="Thank you!"
          subTitle="Your interview has been submitted. You can close this window."
        />
      );
      break;
    case 'ended':
      body = <MessageScreen status="info" title={endedTitle} subTitle={error ?? undefined} />;
      break;
    case 'planFailed':
      body = (
        <MessageScreen
          status="warning"
          title="Your interview could not be prepared"
          subTitle={error ?? 'Something went wrong while Buddy was preparing your questions. This is not caused by anything you did.'}
          extra={<Button type="primary" loading={retryingPlan} onClick={retryPlan}>Try again</Button>}
        />
      );
      break;
    case 'unavailable':
      body = <MessageScreen status="warning" title="Interviewer unavailable" subTitle={BUDDY_INTERVIEWER_UNAVAILABLE_MESSAGE} />;
      break;
    case 'error':
      body = (
        <MessageScreen
          status="error"
          title="Something went wrong"
          subTitle={error}
          extra={<Link to="/start">Back to start</Link>}
        />
      );
      break;
  }

  return (
    <Layout style={{ minHeight: '100vh', background: 'var(--buddy-bg)' }}>
      {step !== 'room' && header}
      <Layout.Content>{body}</Layout.Content>
    </Layout>
  );
};
