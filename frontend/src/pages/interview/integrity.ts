/**
 * Proctoring & integrity signals for an in-progress interview:
 *   - proctoring_event: tab_switch, fullscreen_exit, external_screen,
 *     connection_lost, camera_disabled, mic_disabled, screen_share_disabled,
 *     camera_device_changed, mic_device_changed
 *   - network_environment once, network_telemetry every minute
 *   - periodic_presence_check liveness + face_snapshot every minute; the
 *     liveness result summarises the MediaPipe face tracker's 60-second window
 *     (lib/faceTracker.ts, roadmap B1/B13). If MediaPipe cannot load, the
 *     check is sent as challengeType `tracker_unavailable` with an explicit
 *     not-detected result (never an empty one).
 *   - full-session webcam+mic recording, uploaded in chunks
 *     (POST /api/buddy/sessions/{id}/recording, `append=true` after the first)
 * All signals are best-effort and never interrupt the interview.
 */
import { useEffect, useRef } from 'react';
import { api } from '@/api/client';
import type { ProctoringEventType } from '@/api/types';
import type { SubmitBuddyLivenessBody } from '@/api/types';
import { captureFrame, deviceFingerprint, networkInfo, pickVideoMimeType } from '@/lib/media';
import type { LivenessClientResult } from '@/lib/media';
import {
  burstFaceCheck,
  faceTrackerUnavailable,
  startFaceTracker,
  stopFaceTracker,
  takeFaceWindow,
  TRACKER_UNAVAILABLE_RESULT,
  useFaceTrackerStatus,
} from '@/lib/faceTracker';
import type { FaceTrackerState } from '@/lib/faceTracker';

export { useFaceTrackerStatus, preloadFaceTracker } from '@/lib/faceTracker';
export type { FaceTrackerState } from '@/lib/faceTracker';

const MINUTE = 60_000;

export interface IntegrityCounters {
  tab_switch: number;
  fullscreen_exit: number;
  external_screen: number;
  [k: string]: number;
}

export type LivenessChallengeType = 'identity_check_face' | 'periodic_presence_check';

/**
 * Build the liveness payload for one check (B1/B13): the face tracker's
 * 60-second window when it has samples (periodic checks), otherwise a short
 * burst on the video / captured frame. When MediaPipe is unavailable the
 * challenge is reported as `tracker_unavailable` with the explicit result
 * `{detected:false, confidence:0.1, framing:'absent'}` — never an empty one.
 */
async function buildLivenessBody(
  challengeType: LivenessChallengeType,
  video: HTMLVideoElement | null,
  frame: HTMLCanvasElement
): Promise<SubmitBuddyLivenessBody> {
  let clientResult: LivenessClientResult | null = null;
  if (!faceTrackerUnavailable()) {
    if (challengeType === 'periodic_presence_check') clientResult = takeFaceWindow();
    if (!clientResult) clientResult = await burstFaceCheck(video, frame);
  }
  if (!clientResult) {
    return { challengeType: 'tracker_unavailable', clientResult: { ...TRACKER_UNAVAILABLE_RESULT } };
  }
  // multipleFaces / virtualBackground are B4 extensions the backend stores in
  // improved fidelity mode (production mode ignores them).
  return { challengeType, clientResult: clientResult as SubmitBuddyLivenessBody['clientResult'] };
}

export async function submitLivenessWithSnapshot(
  sessionId: string,
  video: HTMLVideoElement | null,
  challengeType: LivenessChallengeType
): Promise<void> {
  if (!video) return;
  // Grab the snapshot first: the video element may unmount while the model loads.
  const frame = captureFrame(video);
  if (!frame) return;
  const capturedAt = new Date().toISOString();
  let livenessResultId: string | undefined;
  try {
    const body = await buildLivenessBody(challengeType, video, frame.canvas);
    const res = await api.liveness(sessionId, body);
    livenessResultId = res?.livenessResultId;
  } catch {
    /* signals only */
  }
  try {
    await api.faceSnapshot(sessionId, {
      image: frame.dataUrl,
      mimeType: 'image/jpeg',
      capturedAt,
      ...(livenessResultId ? { livenessResultId } : {}),
    });
  } catch {
    /* signals only */
  }
}

/** Ping RTT + loss probe used for the per-minute telemetry reading. */
async function probeNetwork(): Promise<{ ping: number | null; packetLoss: number }> {
  const samples: number[] = [];
  let failed = 0;
  const N = 4;
  for (let i = 0; i < N; i++) {
    const t0 = performance.now();
    try {
      const r = await fetch(`/api/buddy/_ping?t=${Date.now()}`, { cache: 'no-store' });
      if (!r.ok && r.status >= 500) failed++;
      else samples.push(performance.now() - t0);
    } catch {
      failed++;
    }
  }
  const ping = samples.length ? Math.round(samples.reduce((a, b) => a + b, 0) / samples.length) : null;
  return { ping, packetLoss: Math.round((failed / N) * 100) };
}

class ChunkedRecordingUploader {
  private recorder: MediaRecorder | null = null;
  private chain: Promise<void> = Promise.resolve();
  private uploadedAny = false;
  /** One file per visit to the room: its chunks are appended, and a reconnect starts a new one. */
  private filename = '';
  lastUploadMbps: number | null = null;
  failed = false;

  constructor(private sessionId: string) {}

  start(stream: MediaStream) {
    const mimeType = pickVideoMimeType();
    try {
      this.recorder = mimeType
        ? new MediaRecorder(stream, { mimeType, videoBitsPerSecond: 600_000 })
        : new MediaRecorder(stream);
    } catch {
      this.recorder = null;
      return;
    }
    const type = this.recorder.mimeType || mimeType || '';
    this.filename = `${Date.now()}-room.${type.includes('mp4') ? 'mp4' : 'webm'}`;
    this.recorder.ondataavailable = (e) => {
      if (!e.data || e.data.size === 0) return;
      const blob = e.data;
      this.chain = this.chain.then(async () => {
        const append = this.uploadedAny;
        const t0 = performance.now();
        try {
          await api.uploadRecording(this.sessionId, blob, append, this.filename);
          this.uploadedAny = true;
          const secs = (performance.now() - t0) / 1000;
          if (secs > 0.05) this.lastUploadMbps = +((blob.size * 8) / secs / 1e6).toFixed(2);
        } catch {
          this.failed = true;
        }
      });
    };
    // 15s chunks: each lands on disk promptly, so an abandoned tab still
    // leaves most of the recording behind.
    this.recorder.start(15_000);
  }

  /** Stop recording and wait for the final chunk to upload. */
  async finish(): Promise<void> {
    const rec = this.recorder;
    if (rec && rec.state !== 'inactive') {
      await new Promise<void>((resolve) => {
        rec.addEventListener('stop', () => resolve(), { once: true });
        try {
          rec.stop();
        } catch {
          resolve();
        }
      });
    }
    this.recorder = null;
    // ondataavailable for the last chunk fires before 'stop'; wait for uploads.
    await this.chain;
  }
}

export function useIntegrity(opts: {
  sessionId: string | null;
  active: boolean;
  cameraStream: MediaStream | null;
  screenStream: MediaStream | null;
  videoEl: () => HTMLVideoElement | null;
  onEvent?: (type: ProctoringEventType, detail?: string) => void;
}) {
  const { sessionId, active, cameraStream, screenStream } = opts;
  const uploaderRef = useRef<ChunkedRecordingUploader | null>(null);
  const onEventRef = useRef(opts.onEvent);
  onEventRef.current = opts.onEvent;
  const videoElRef = useRef(opts.videoEl);
  videoElRef.current = opts.videoEl;

  useEffect(() => {
    if (!sessionId || !active) return;
    const report = (eventType: ProctoringEventType, detail?: string) => {
      onEventRef.current?.(eventType, detail);
      api.proctoringEvent(sessionId, { eventType, detail }).catch(() => undefined);
    };
    const cleanups: (() => void)[] = [];

    // Tab switches
    const onVis = () => {
      if (document.visibilityState === 'hidden') report('tab_switch', 'document hidden');
    };
    document.addEventListener('visibilitychange', onVis);
    cleanups.push(() => document.removeEventListener('visibilitychange', onVis));

    // Another window or app took focus while this tab stayed visible (a tab
    // switch is reported above as tab_switch, so it is not counted twice).
    const onBlur = () => {
      window.setTimeout(() => {
        if (document.visibilityState === 'visible' && !document.hasFocus()) report('window_blur', 'window lost focus');
      }, 200);
    };
    window.addEventListener('blur', onBlur);
    cleanups.push(() => window.removeEventListener('blur', onBlur));

    // Copy / cut / paste: only the size is recorded, never the text.
    const onClip = (kind: 'copy' | 'cut' | 'paste') => (e: ClipboardEvent) => {
      const n = kind === 'paste'
        ? e.clipboardData?.getData('text')?.length ?? 0
        : window.getSelection()?.toString().length ?? 0;
      report(kind, `${n} characters`);
    };
    const clipHandlers = (['copy', 'cut', 'paste'] as const).map((k) => [k, onClip(k)] as const);
    clipHandlers.forEach(([k, h]) => document.addEventListener(k, h, true));
    cleanups.push(() => clipHandlers.forEach(([k, h]) => document.removeEventListener(k, h, true)));

    // Fullscreen exits
    const onFs = () => {
      if (!document.fullscreenElement) report('fullscreen_exit');
    };
    document.addEventListener('fullscreenchange', onFs);
    cleanups.push(() => document.removeEventListener('fullscreenchange', onFs));

    // External / multiple screens (Window Management API: screen.isExtended)
    const scr: any = window.screen;
    if (scr && typeof scr.isExtended === 'boolean') {
      if (scr.isExtended) report('external_screen', 'screen.isExtended=true at interview start');
      const onScreenChange = () => {
        if (scr.isExtended) report('external_screen', 'screen.isExtended became true');
      };
      scr.addEventListener?.('change', onScreenChange);
      cleanups.push(() => scr.removeEventListener?.('change', onScreenChange));
    }

    // Connectivity
    const onOffline = () => report('connection_lost', 'navigator offline');
    window.addEventListener('offline', onOffline);
    cleanups.push(() => window.removeEventListener('offline', onOffline));

    // Camera / mic / screen-share tracks ending or muting
    const watchTrack = (t: MediaStreamTrack, ev: ProctoringEventType) => {
      const onEnded = () => report(ev, `${t.kind} track ended`);
      const onMute = () => report(ev, `${t.kind} track muted`);
      t.addEventListener('ended', onEnded);
      t.addEventListener('mute', onMute);
      cleanups.push(() => {
        t.removeEventListener('ended', onEnded);
        t.removeEventListener('mute', onMute);
      });
    };
    cameraStream?.getVideoTracks().forEach((t) => watchTrack(t, 'camera_disabled'));
    cameraStream?.getAudioTracks().forEach((t) => watchTrack(t, 'mic_disabled'));
    screenStream?.getVideoTracks().forEach((t) => {
      const onEnded = () => report('screen_share_disabled', 'screen share stopped');
      t.addEventListener('ended', onEnded);
      cleanups.push(() => t.removeEventListener('ended', onEnded));
    });

    // Device changes
    let known: { videoinput: string; audioinput: string } | null = null;
    const snapshotDevices = async () => {
      const devs = await navigator.mediaDevices.enumerateDevices();
      const ids = (k: string) =>
        devs
          .filter((d) => d.kind === k)
          .map((d) => d.deviceId)
          .sort()
          .join(',');
      return { videoinput: ids('videoinput'), audioinput: ids('audioinput') };
    };
    snapshotDevices()
      .then((s) => (known = s))
      .catch(() => undefined);
    const onDeviceChange = async () => {
      try {
        const now = await snapshotDevices();
        if (known && now.videoinput !== known.videoinput) report('camera_device_changed');
        if (known && now.audioinput !== known.audioinput) report('mic_device_changed');
        known = now;
      } catch {
        /* ignore */
      }
    };
    navigator.mediaDevices?.addEventListener?.('devicechange', onDeviceChange);
    cleanups.push(() => navigator.mediaDevices?.removeEventListener?.('devicechange', onDeviceChange));

    // Network environment (once) + telemetry (per minute)
    (async () => {
      const ni = networkInfo();
      api
        .networkEnvironment(sessionId, {
          macAddress: await deviceFingerprint(),
          networkType: ni.type ?? ni.effectiveType ?? null,
        })
        .catch(() => undefined);
    })();
    const sendTelemetry = async () => {
      const { ping, packetLoss } = await probeNetwork();
      const ni = networkInfo();
      api
        .networkTelemetry(sessionId, {
          timestamp: new Date().toISOString(),
          downloadSpeed: ni.downlink ?? null,
          uploadSpeed: uploaderRef.current?.lastUploadMbps ?? null,
          ping,
          packetLoss,
        })
        .catch(() => undefined);
    };
    void sendTelemetry();
    const telemetryTimer = window.setInterval(sendTelemetry, MINUTE);
    cleanups.push(() => window.clearInterval(telemetryTimer));

    // Face tracker (~3 fps on the room video) feeding the per-minute window.
    startFaceTracker(() => videoElRef.current());
    cleanups.push(stopFaceTracker);

    // Presence check + face snapshot every minute
    const presenceTimer = window.setInterval(() => {
      void submitLivenessWithSnapshot(sessionId, videoElRef.current(), 'periodic_presence_check');
    }, MINUTE);
    cleanups.push(() => window.clearInterval(presenceTimer));

    // Full-session recording (webcam + mic)
    if (cameraStream && !uploaderRef.current) {
      const up = new ChunkedRecordingUploader(sessionId);
      up.start(cameraStream);
      uploaderRef.current = up;
    }

    return () => cleanups.forEach((c) => c());
  }, [sessionId, active, cameraStream, screenStream]);

  const faceTracker: FaceTrackerState = useFaceTrackerStatus();

  return {
    /**
     * Face-tracker status. Show a banner to the candidate when
     * `faceTracker.status === 'unavailable'` (presence checks are then sent as
     * `tracker_unavailable`).
     */
    faceTracker,
    /** Flush and stop the session recording (call before `complete`). */
    finishRecording: async () => {
      const up = uploaderRef.current;
      uploaderRef.current = null;
      if (up) await up.finish();
      return up ? !up.failed : true;
    },
  };
}
