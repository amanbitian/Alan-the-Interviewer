/**
 * Candidate-side face tracking for the liveness / presence checks
 * (docs/local-buddy-roadmap.md B1, B13, B4).
 *
 * - MediaPipe FaceLandmarker, loaded once per page (GPU delegate, CPU fallback),
 *   `numFaces: 3`, blendshapes + facial transformation matrix.
 * - Runs on the webcam <video> at ~3 frames per second and keeps per-frame
 *   samples; every liveness submission summarises the samples collected since
 *   the previous one (a 60-second window at the presence-check cadence) into the
 *   production `clientResult` shape.
 * - Works offline: the model and the WASM runtime are served from
 *   `/models/` (frontend/public/models, copied into dist by Vite).
 * - If MediaPipe cannot load, the tracker reports `unavailable`; callers send an
 *   explicit `{detected:false, confidence:0.1, framing:'absent'}` result with
 *   challengeType `tracker_unavailable` (never an empty result), and the
 *   candidate UI can show a banner via `useFaceTrackerStatus()` /
 *   `onFaceTrackerStatus()`.
 *
 * PROVISIONAL THRESHOLDS: production's exact values live in the hosted
 * candidate app (not available here). Every constant in `THRESHOLDS` below is
 * provisional and should be replaced once the supply-flow frontend is read.
 */
import { useEffect, useState } from 'react';
import type { FaceLandmarker, FaceLandmarkerResult } from '@mediapipe/tasks-vision';

// ── configuration ─────────────────────────────────────────────────────────────

const MODEL_URL = '/models/face_landmarker.task';
const WASM_BASE = '/models/wasm';

/** PROVISIONAL — see the header comment. */
export const THRESHOLDS = {
  /** Sampling rate of the tracker loop (roadmap: 2–4 fps). */
  fps: 3,
  /** Window summarised by one presence check (B13). */
  windowMs: 60_000,
  /** `detected` when a face is present in at least this share of frames. */
  detectedFrameShare: 0.5,
  /** Per-frame confidence with no face. */
  noFaceConfidence: 0.1,
  /** Per-frame confidence floor when a face is present. */
  faceConfidenceFloor: 0.5,
  /** Target rectangle for `centered`: face-box centre within ±20% wide, ±25% tall of the frame centre. */
  centerToleranceX: 0.2,
  centerToleranceY: 0.25,
  /** Minimum face-box area (share of the frame) for `framing: 'ok'`. */
  minFaceArea: 0.02,
  /** Share of face frames that must be ok / in frame / centred for the window flag. */
  framingOkShare: 0.5,
  /** Head turned more than this (degrees) counts as looking away. */
  maxYawDeg: 30,
  maxPitchDeg: 20,
  /** Any eyeLookOut* / eyeLookIn* blendshape above this counts as looking away. */
  eyeLookAway: 0.6,
  /** `lookingAway` when at least this share of face frames look away. */
  lookingAwayShare: 0.4,
  /** `multipleFaces` when 2+ faces appear in at least this many frames of the window. */
  multipleFacesMinFrames: 2,
  /** Virtual-background heuristic (B4) — see `backgroundLooksVirtual`. */
  vbSampleEveryMs: 2_000,
  vbMaxLumaStd: 5,
  vbMaxNeighbourDiff: 0.8,
  vbMinSamples: 5,
  vbShare: 0.6,
  /** Consecutive runtime errors before falling back GPU → CPU → unavailable. */
  maxConsecutiveErrors: 5,
  /** How long a one-off check waits for the model to load. */
  loadTimeoutMs: 20_000,
} as const;

/** Toggle for the provisional virtual-background heuristic (false positives cost a -0.20 penalty in improved mode). */
export const VIRTUAL_BACKGROUND_HEURISTIC_ENABLED = true;

// ── types ─────────────────────────────────────────────────────────────────────

/** Production `SubmitBuddyLivenessClientResult` shape, plus the B4 extension fields. */
export interface FaceWindowResult {
  detected: boolean;
  confidence: number;
  framing: 'ok' | 'partial' | 'absent';
  inFrame?: boolean;
  centered?: boolean;
  lookingAway?: boolean;
  /** B4: two or more faces in >= 2 frames of the window. */
  multipleFaces?: boolean;
  /** B4 (PROVISIONAL heuristic): background looks synthetic / blurred. */
  virtualBackground?: boolean;
}

export type FaceTrackerStatus = 'idle' | 'loading' | 'ready' | 'unavailable';

export interface FaceTrackerState {
  status: FaceTrackerStatus;
  /** 'GPU' | 'CPU' once ready. */
  delegate?: 'GPU' | 'CPU';
  /** Why the tracker is unavailable (for logs / a debug tooltip). */
  reason?: string;
}

/** Explicit result sent when MediaPipe is unavailable (never an empty result). */
export const TRACKER_UNAVAILABLE_RESULT: FaceWindowResult = Object.freeze({
  detected: false,
  confidence: 0.1,
  framing: 'absent',
}) as FaceWindowResult;

export interface FrameSample {
  t: number;
  faces: number;
  confidence: number;
  framing: 'ok' | 'partial' | 'absent';
  inFrame: boolean;
  centered: boolean;
  lookingAway: boolean;
  /** null when the virtual-background check did not run on this frame. */
  virtualBackground: boolean | null;
}

type VideoSource = HTMLVideoElement | HTMLCanvasElement;

// ── status (observable) ───────────────────────────────────────────────────────

let state: FaceTrackerState = { status: 'idle' };
const listeners = new Set<(s: FaceTrackerState) => void>();

/** Name of the window event fired on every status change (detail: FaceTrackerState). */
export const FACE_TRACKER_STATUS_EVENT = 'buddy-face-tracker-status';

function setState(next: FaceTrackerState) {
  state = next;
  listeners.forEach((l) => {
    try {
      l(state);
    } catch {
      /* listener errors never break tracking */
    }
  });
  try {
    window.dispatchEvent(new CustomEvent(FACE_TRACKER_STATUS_EVENT, { detail: state }));
  } catch {
    /* non-browser */
  }
}

export function getFaceTrackerState(): FaceTrackerState {
  return state;
}

/** Subscribe to status changes; returns an unsubscribe function. */
export function onFaceTrackerStatus(listener: (s: FaceTrackerState) => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/**
 * React hook for the candidate UI. Show a banner when `status === 'unavailable'`
 * ("Face check unavailable — keep your face visible; this has been recorded").
 */
export function useFaceTrackerStatus(): FaceTrackerState {
  const [s, setS] = useState<FaceTrackerState>(state);
  useEffect(() => {
    setS(state);
    return onFaceTrackerStatus(setS);
  }, []);
  return s;
}

// ── model loading (once) ──────────────────────────────────────────────────────

let landmarker: FaceLandmarker | null = null;
let loadPromise: Promise<FaceLandmarker | null> | null = null;

async function createLandmarker(delegate: 'GPU' | 'CPU'): Promise<FaceLandmarker> {
  // Lazy import keeps MediaPipe out of the main bundle (admin pages never load it).
  const vision = await import('@mediapipe/tasks-vision');
  const fileset = await vision.FilesetResolver.forVisionTasks(WASM_BASE);
  return vision.FaceLandmarker.createFromOptions(fileset, {
    baseOptions: { modelAssetPath: MODEL_URL, delegate },
    runningMode: 'VIDEO',
    numFaces: 3,
    outputFaceBlendshapes: true,
    outputFacialTransformationMatrixes: true,
  });
}

/**
 * Load the FaceLandmarker once (GPU delegate, CPU fallback). Resolves to null
 * (and sets status `unavailable`) if neither works. Safe to call repeatedly;
 * call early (e.g. on the consent / device-check screen) to warm it up.
 */
export function preloadFaceTracker(): Promise<FaceLandmarker | null> {
  if (loadPromise) return loadPromise;
  setState({ status: 'loading' });
  loadPromise = (async () => {
    let lastErr: unknown = null;
    for (const delegate of ['GPU', 'CPU'] as const) {
      try {
        landmarker = await createLandmarker(delegate);
        setState({ status: 'ready', delegate });
        return landmarker;
      } catch (e) {
        lastErr = e;
      }
    }
    landmarker = null;
    setState({ status: 'unavailable', reason: describe(lastErr) });
    return null;
  })();
  return loadPromise;
}

function describe(e: unknown): string {
  if (e instanceof Error) return e.message;
  return String(e ?? 'unknown error');
}

/** Rebuild on CPU after repeated GPU runtime errors; otherwise give up. */
async function degrade(reason: string) {
  const wasGpu = state.status === 'ready' && state.delegate === 'GPU';
  try {
    landmarker?.close();
  } catch {
    /* ignore */
  }
  landmarker = null;
  if (wasGpu) {
    try {
      landmarker = await createLandmarker('CPU');
      setState({ status: 'ready', delegate: 'CPU' });
      return;
    } catch (e) {
      reason = describe(e);
    }
  }
  setState({ status: 'unavailable', reason });
}

// ── per-frame analysis ────────────────────────────────────────────────────────

let lastTs = 0;
let consecutiveErrors = 0;

function isUsable(src: VideoSource | null | undefined): src is VideoSource {
  if (!src) return false;
  if (src instanceof HTMLVideoElement) return src.readyState >= 2 && src.videoWidth > 0 && !src.ended;
  return src.width > 0 && src.height > 0;
}

function detect(src: VideoSource): FaceLandmarkerResult | null {
  if (!landmarker) return null;
  // detectForVideo needs strictly increasing timestamps.
  const ts = Math.max(performance.now(), lastTs + 1);
  lastTs = ts;
  try {
    const res = landmarker.detectForVideo(src, ts);
    consecutiveErrors = 0;
    return res;
  } catch (e) {
    consecutiveErrors += 1;
    if (consecutiveErrors >= THRESHOLDS.maxConsecutiveErrors) {
      consecutiveErrors = 0;
      void degrade(describe(e));
    }
    return null;
  }
}

/** Yaw / pitch (degrees, absolute) from the 4x4 facial transformation matrix. */
function headPose(result: FaceLandmarkerResult, i: number): { yaw: number; pitch: number } | null {
  const m = result.facialTransformationMatrixes?.[i]?.data;
  if (!m || m.length < 16) return null;
  // Column-major 4x4: the face's forward axis is the third column (m[8], m[9], m[10]).
  const fx = m[8];
  const fy = m[9];
  const fz = m[10];
  const n = Math.hypot(fx, fy, fz) || 1;
  const x = fx / n;
  const y = fy / n;
  const z = fz / n;
  const yaw = (Math.atan2(x, z) * 180) / Math.PI;
  const pitch = (Math.atan2(y, Math.hypot(x, z)) * 180) / Math.PI;
  return { yaw: Math.abs(yaw), pitch: Math.abs(pitch) };
}

function eyesAway(result: FaceLandmarkerResult, i: number): number {
  const cats = result.faceBlendshapes?.[i]?.categories ?? [];
  let max = 0;
  for (const c of cats) {
    if (/^eyeLook(Out|In)(Left|Right)$/.test(c.categoryName)) max = Math.max(max, c.score);
  }
  return max;
}

interface Box {
  minX: number;
  minY: number;
  maxX: number;
  maxY: number;
}

function faceBox(result: FaceLandmarkerResult, i: number): Box {
  const pts = result.faceLandmarks[i];
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const p of pts) {
    if (p.x < minX) minX = p.x;
    if (p.y < minY) minY = p.y;
    if (p.x > maxX) maxX = p.x;
    if (p.y > maxY) maxY = p.y;
  }
  return { minX, minY, maxX, maxY };
}

function analyse(src: VideoSource, result: FaceLandmarkerResult, checkBackground: boolean): FrameSample {
  const t = Date.now();
  const faces = result.faceLandmarks?.length ?? 0;
  if (faces === 0) {
    return {
      t,
      faces: 0,
      confidence: THRESHOLDS.noFaceConfidence,
      framing: 'absent',
      inFrame: false,
      centered: false,
      lookingAway: false,
      virtualBackground: null,
    };
  }
  // Primary face = largest box.
  let best = 0;
  let bestArea = -1;
  const boxes: Box[] = [];
  for (let i = 0; i < faces; i++) {
    const b = faceBox(result, i);
    boxes.push(b);
    const a = (b.maxX - b.minX) * (b.maxY - b.minY);
    if (a > bestArea) {
      bestArea = a;
      best = i;
    }
  }
  const box = boxes[best];
  const inFrame = box.minX >= 0 && box.minY >= 0 && box.maxX <= 1 && box.maxY <= 1;
  const cx = (box.minX + box.maxX) / 2;
  const cy = (box.minY + box.maxY) / 2;
  const centered =
    Math.abs(cx - 0.5) <= THRESHOLDS.centerToleranceX && Math.abs(cy - 0.5) <= THRESHOLDS.centerToleranceY;
  const framing: FrameSample['framing'] =
    inFrame && centered && bestArea >= THRESHOLDS.minFaceArea ? 'ok' : 'partial';

  const pose = headPose(result, best);
  const eyes = eyesAway(result, best);
  const lookingAway =
    (pose != null && (pose.yaw > THRESHOLDS.maxYawDeg || pose.pitch > THRESHOLDS.maxPitchDeg)) ||
    eyes > THRESHOLDS.eyeLookAway;
  // 0.5 floor with a face; raised towards 1.0 by how directly it faces the screen.
  const away = Math.max(
    pose ? pose.yaw / THRESHOLDS.maxYawDeg : 0,
    pose ? pose.pitch / THRESHOLDS.maxPitchDeg : 0,
    eyes / THRESHOLDS.eyeLookAway
  );
  const directness = 1 - Math.min(1, away);
  const confidence = THRESHOLDS.faceConfidenceFloor + (1 - THRESHOLDS.faceConfidenceFloor) * directness;

  return {
    t,
    faces,
    confidence,
    framing,
    inFrame,
    centered,
    lookingAway,
    virtualBackground:
      VIRTUAL_BACKGROUND_HEURISTIC_ENABLED && checkBackground ? backgroundLooksVirtual(src, box) : null,
  };
}

// ── B4 virtual-background heuristic (PROVISIONAL) ─────────────────────────────

let vbCanvas: HTMLCanvasElement | null = null;

/**
 * PROVISIONAL, deliberately conservative. Background replacement / blur
 * produces a background with almost no texture and no sensor noise. We look at
 * the pixels outside a generously padded face box (head + shoulders excluded)
 * on a 160-px-wide copy of the frame and flag the frame when BOTH the luminance
 * spread is very low and neighbouring pixels are nearly identical. A plain,
 * evenly lit wall can still trip it; the window flag needs most sampled frames
 * to agree. Replace with a proper segmentation-based check before relying on it.
 */
function backgroundLooksVirtual(src: VideoSource, box: Box): boolean | null {
  const sw = src instanceof HTMLVideoElement ? src.videoWidth : src.width;
  const sh = src instanceof HTMLVideoElement ? src.videoHeight : src.height;
  if (!sw || !sh) return null;
  const w = 160;
  const h = Math.max(1, Math.round((sh * w) / sw));
  vbCanvas = vbCanvas ?? document.createElement('canvas');
  vbCanvas.width = w;
  vbCanvas.height = h;
  const ctx = vbCanvas.getContext('2d', { willReadFrequently: true });
  if (!ctx) return null;
  try {
    ctx.drawImage(src, 0, 0, w, h);
  } catch {
    return null;
  }
  const data = ctx.getImageData(0, 0, w, h).data;
  // Exclude the face box padded 60% sideways and everything below the chin (body).
  const bw = box.maxX - box.minX;
  const bh = box.maxY - box.minY;
  const x0 = (box.minX - 0.6 * bw) * w;
  const x1 = (box.maxX + 0.6 * bw) * w;
  const y0 = (box.minY - 0.5 * bh) * h;
  const excluded = (x: number, y: number) => (x >= x0 && x <= x1 && y >= y0) || y >= box.maxY * h;
  const luma = (i: number) => 0.2126 * data[i] + 0.7152 * data[i + 1] + 0.0722 * data[i + 2];
  let n = 0;
  let sum = 0;
  let sumSq = 0;
  let diffSum = 0;
  let diffN = 0;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      if (excluded(x, y)) continue;
      const i = (y * w + x) * 4;
      const l = luma(i);
      n++;
      sum += l;
      sumSq += l * l;
      if (x + 1 < w && !excluded(x + 1, y)) {
        diffSum += Math.abs(l - luma(i + 4));
        diffN++;
      }
    }
  }
  // Too little background visible to judge.
  if (n < w * h * 0.15 || diffN === 0) return null;
  const mean = sum / n;
  const std = Math.sqrt(Math.max(0, sumSq / n - mean * mean));
  const neighbourDiff = diffSum / diffN;
  return std < THRESHOLDS.vbMaxLumaStd && neighbourDiff < THRESHOLDS.vbMaxNeighbourDiff;
}

// ── window summary ────────────────────────────────────────────────────────────

const round3 = (x: number) => Math.round(x * 1000) / 1000;

/** Summarise per-frame samples into the production `clientResult` shape (+ B4 fields). */
export function summariseFrames(samples: FrameSample[]): FaceWindowResult | null {
  const total = samples.length;
  if (!total) return null;
  const faceFrames = samples.filter((s) => s.faces > 0);
  const nFace = faceFrames.length;
  const detected = nFace / total >= THRESHOLDS.detectedFrameShare;
  const confidence = round3(samples.reduce((a, s) => a + s.confidence, 0) / total);
  const multipleFaces =
    samples.filter((s) => s.faces >= 2).length >= THRESHOLDS.multipleFacesMinFrames;
  const vbChecks = samples.filter((s) => s.virtualBackground !== null);
  const virtualBackground =
    VIRTUAL_BACKGROUND_HEURISTIC_ENABLED && vbChecks.length >= THRESHOLDS.vbMinSamples
      ? vbChecks.filter((s) => s.virtualBackground).length / vbChecks.length >= THRESHOLDS.vbShare
      : undefined;

  if (!nFace) {
    return {
      detected: false,
      confidence,
      framing: 'absent',
      inFrame: false,
      centered: false,
      multipleFaces: false,
      ...(virtualBackground !== undefined ? { virtualBackground } : {}),
    };
  }
  const share = (pred: (s: FrameSample) => boolean) => faceFrames.filter(pred).length / nFace;
  const okShare = share((s) => s.framing === 'ok');
  return {
    detected,
    confidence,
    framing: !detected ? 'absent' : okShare >= THRESHOLDS.framingOkShare ? 'ok' : 'partial',
    inFrame: share((s) => s.inFrame) >= THRESHOLDS.framingOkShare,
    centered: share((s) => s.centered) >= THRESHOLDS.framingOkShare,
    lookingAway: share((s) => s.lookingAway) >= THRESHOLDS.lookingAwayShare,
    multipleFaces,
    ...(virtualBackground !== undefined ? { virtualBackground } : {}),
  };
}

// ── continuous tracker ────────────────────────────────────────────────────────

let samples: FrameSample[] = [];
let timer: number | null = null;
let getVideo: (() => VideoSource | null) | null = null;
let lastVbCheck = 0;

function tick() {
  if (!landmarker || !getVideo) return;
  const src = getVideo();
  if (!isUsable(src)) return;
  const res = detect(src);
  if (!res) return;
  const now = Date.now();
  const checkBg = now - lastVbCheck >= THRESHOLDS.vbSampleEveryMs;
  const sample = analyse(src, res, checkBg);
  if (sample.virtualBackground !== null) lastVbCheck = now;
  samples.push(sample);
  // Keep at most one window (plus slack) in memory.
  const cutoff = now - THRESHOLDS.windowMs * 1.5;
  if (samples.length && samples[0].t < cutoff) samples = samples.filter((s) => s.t >= cutoff);
}

/**
 * Start sampling the webcam at ~3 fps. `video` is a getter so the tracker follows
 * whichever <video> element currently shows the camera. Loads the model if needed.
 */
export function startFaceTracker(video: () => VideoSource | null): void {
  getVideo = video;
  void preloadFaceTracker();
  if (timer != null) return;
  timer = window.setInterval(tick, Math.round(1000 / THRESHOLDS.fps));
}

/** Stop sampling (the loaded model is kept for reuse). */
export function stopFaceTracker(): void {
  if (timer != null) window.clearInterval(timer);
  timer = null;
  getVideo = null;
  samples = [];
}

/**
 * Summarise and clear the samples collected since the last call (the 60-s
 * window, B13). Returns null when nothing was sampled.
 */
export function takeFaceWindow(): FaceWindowResult | null {
  const now = Date.now();
  const win = samples.filter((s) => s.t >= now - THRESHOLDS.windowMs);
  samples = [];
  return summariseFrames(win);
}

function sleep(ms: number) {
  return new Promise((r) => setTimeout(r, ms));
}

function withTimeout<T>(p: Promise<T>, ms: number, fallback: T): Promise<T> {
  return Promise.race([p, sleep(ms).then(() => fallback)]);
}

/**
 * One-off check (identity check on entry, or a window with no samples): waits
 * for the model, then samples a short burst from `video` (falling back to the
 * already-captured `frame` if the video is gone). Null when MediaPipe is
 * unavailable.
 */
export async function burstFaceCheck(
  video: HTMLVideoElement | null,
  frame: HTMLCanvasElement | null,
  frames = 6,
  spacingMs = 300
): Promise<FaceWindowResult | null> {
  const lm = await withTimeout(preloadFaceTracker(), THRESHOLDS.loadTimeoutMs, null);
  if (!lm) return null;
  const out: FrameSample[] = [];
  for (let i = 0; i < frames; i++) {
    const src: VideoSource | null = isUsable(video) ? video : isUsable(frame) ? frame : null;
    if (!src) break;
    const res = detect(src);
    if (res) out.push(analyse(src, res, i === 0));
    if (src === frame) break; // a still frame gives the same answer every time
    if (i < frames - 1) await sleep(spacingMs);
  }
  return summariseFrames(out);
}

/** True when MediaPipe failed (or is known to have failed) to load. */
export function faceTrackerUnavailable(): boolean {
  return state.status === 'unavailable';
}
