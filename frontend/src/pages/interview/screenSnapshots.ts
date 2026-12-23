/**
 * Screen snapshots (M5 v4 Tier 4 screen-recording analysis).
 *
 * As soon as the candidate shares their screen on the device-check step, the
 * whole shared screen is captured every 10 s for two minutes — 12 frames at
 * t = 0 … 110 s — JPEG-encoded (quality 0.85, at most 1920 px wide) and
 * uploaded one by one to
 *   POST /api/buddy/sessions/{sessionId}/screen_snapshot
 * with `sequenceNum` 1..12 and the capture time as `capturedAt` (ISO).
 * The post-session analysis reads these frames instead of the full interview
 * recording.
 *
 * Signals only: nothing here may ever interrupt the interview. Every failure
 * is swallowed; a 400 "limit reached" (the server keeps at most 20 frames per
 * session — the 12 scheduled ones plus headroom for a screen-share restart)
 * ends the capture.
 */
import { api, ApiError } from '@/api/client';
import { captureFrame } from '@/lib/media';

/** Schedule step — what the server-side offsets are computed against. */
export const SCREEN_SNAPSHOT_INTERVAL_MS = 10_000;
/** 12 frames = the first two minutes (t = 0 … 110 s). */
export const SCREEN_SNAPSHOT_COUNT = 12;
export const SCREEN_SNAPSHOT_MAX_WIDTH = 1920;
export const SCREEN_SNAPSHOT_JPEG_QUALITY = 0.85;

/** How long to wait for the shared screen's first decoded frame before starting anyway. */
const FIRST_FRAME_WAIT_MS = 3_000;

function isLimitReached(e: unknown): boolean {
  return e instanceof ApiError && e.status === 400 && /limit reached/i.test(e.message);
}

/**
 * Starts the capture schedule for one screen share. Returns a `stop` function
 * (idempotent). The capture also stops by itself after the last frame, when
 * the share ends, or when the server reports the per-session limit.
 */
export function startScreenSnapshotCapture(sessionId: string, screenStream: MediaStream): () => void {
  const track = screenStream.getVideoTracks()[0];
  if (!track || typeof document === 'undefined') return () => undefined;

  let stopped = false;
  let started = false;
  let timer: number | null = null;
  let firstFrameTimer: number | null = null;
  let slot = 0;
  let t0 = 0;

  // The frames are read off a <video> playing the display track. It is kept
  // in the document (invisible, 1×1) so every browser keeps decoding it.
  const video = document.createElement('video');
  video.muted = true;
  video.playsInline = true;
  video.setAttribute('aria-hidden', 'true');
  video.style.cssText =
    'position:fixed;left:0;top:0;width:1px;height:1px;opacity:0;pointer-events:none;z-index:-1';
  video.srcObject = screenStream;

  const stop = () => {
    if (stopped) return;
    stopped = true;
    if (timer !== null) window.clearTimeout(timer);
    if (firstFrameTimer !== null) window.clearTimeout(firstFrameTimer);
    track.removeEventListener('ended', stop);
    video.removeEventListener('loadeddata', begin);
    try {
      video.pause();
      video.srcObject = null;
      video.remove();
    } catch {
      /* ignore */
    }
  };

  const tick = () => {
    timer = null;
    if (stopped) return;
    // `track.stop()` (leaving / finishing the interview) fires no 'ended' event.
    if (track.readyState !== 'live') {
      stop();
      return;
    }
    const sequenceNum = slot + 1;
    slot += 1;
    try {
      const frame = captureFrame(video, SCREEN_SNAPSHOT_MAX_WIDTH, SCREEN_SNAPSHOT_JPEG_QUALITY);
      if (frame) {
        api
          .screenSnapshot(sessionId, {
            image: frame.dataUrl,
            mimeType: 'image/jpeg',
            capturedAt: new Date().toISOString(),
            sequenceNum,
          })
          .catch((e) => {
            // Signals only — swallow. The per-session ceiling means "stop".
            if (isLimitReached(e)) stop();
          });
      }
    } catch {
      /* a frame that cannot be grabbed is skipped; the schedule goes on */
    }
    if (slot >= SCREEN_SNAPSHOT_COUNT) {
      stop();
      return;
    }
    // Slots are anchored to t0, so a slow encode / throttled timer never
    // stretches the two-minute window.
    const delay = Math.max(0, t0 + slot * SCREEN_SNAPSHOT_INTERVAL_MS - performance.now());
    timer = window.setTimeout(tick, delay);
  };

  function begin() {
    if (stopped || started) return;
    started = true;
    if (firstFrameTimer !== null) window.clearTimeout(firstFrameTimer);
    firstFrameTimer = null;
    t0 = performance.now();
    tick();
  }

  track.addEventListener('ended', stop);
  document.body.appendChild(video);
  video.addEventListener('loadeddata', begin, { once: true });
  video.play().catch(() => undefined);
  // HAVE_CURRENT_DATA or better: a frame is already there.
  if (video.readyState >= 2) begin();
  else firstFrameTimer = window.setTimeout(begin, FIRST_FRAME_WAIT_MS);

  return stop;
}
