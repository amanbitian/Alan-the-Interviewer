/** Browser media / environment helpers for the candidate interview flow. */
import { burstFaceCheck, TRACKER_UNAVAILABLE_RESULT } from './faceTracker';

export function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = () => reject(r.error);
    r.readAsDataURL(blob);
  });
}

export function pickAudioMimeType(): string {
  const candidates = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'];
  for (const c of candidates) {
    if (typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported?.(c)) return c;
  }
  return '';
}

export function pickVideoMimeType(): string {
  const candidates = [
    'video/webm;codecs=vp9,opus',
    'video/webm;codecs=vp8,opus',
    'video/webm',
    'video/mp4',
  ];
  for (const c of candidates) {
    if (typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported?.(c)) return c;
  }
  return '';
}

export function detectBrowser(): string {
  const ua = navigator.userAgent;
  const m =
    ua.match(/(Edg|OPR|Firefox|Chrome|Safari)\/(\d+)/) ?? ua.match(/(Version)\/(\d+).*Safari/);
  if (!m) return 'unknown';
  const name = { Edg: 'Edge', OPR: 'Opera', Version: 'Safari' }[m[1]] ?? m[1];
  if (m[1] === 'Safari' && /Chrome/.test(ua)) return 'Chrome';
  return `${name} ${m[2]}`;
}

export function detectOs(): string {
  const ua = navigator.userAgent;
  if (/Windows NT/.test(ua)) return 'Windows';
  if (/Mac OS X/.test(ua)) return /iPhone|iPad/.test(ua) ? 'iOS' : 'macOS';
  if (/Android/.test(ua)) return 'Android';
  if (/Linux/.test(ua)) return 'Linux';
  return 'unknown';
}

export function networkInfo(): { effectiveType?: string; type?: string; downlink?: number; rtt?: number } {
  const c = (navigator as any).connection;
  if (!c) return {};
  return { effectiveType: c.effectiveType, type: c.type, downlink: c.downlink, rtt: c.rtt };
}

/**
 * Browsers cannot read a MAC address; the TS contract calls the field a
 * "device-fingerprint proxy for MAC". We hash stable device characteristics.
 */
export async function deviceFingerprint(): Promise<string> {
  const parts = [
    navigator.userAgent,
    navigator.language,
    String(navigator.hardwareConcurrency ?? ''),
    String((navigator as any).deviceMemory ?? ''),
    `${screen.width}x${screen.height}x${screen.colorDepth}`,
    Intl.DateTimeFormat().resolvedOptions().timeZone,
    navigator.platform,
  ].join('|');
  try {
    const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(parts));
    return Array.from(new Uint8Array(buf))
      .slice(0, 16)
      .map((b) => b.toString(16).padStart(2, '0'))
      .join('');
  } catch {
    let h = 0;
    for (let i = 0; i < parts.length; i++) h = (h * 31 + parts.charCodeAt(i)) | 0;
    return `fp-${(h >>> 0).toString(16)}`;
  }
}

export function browserMetadata() {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  return {
    browserTimezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    currentDate: `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`,
    currentTime: `${pad(now.getHours())}:${pad(now.getMinutes())}`,
  };
}

/** AES-CBC key material in the shape load_problem expects ({k: jwk.k, iv: "1,2,3,..."}). */
export async function generateLoadProblemJwk(): Promise<{ k: string; iv: string }> {
  const iv = crypto.getRandomValues(new Uint8Array(16));
  try {
    const key = await crypto.subtle.generateKey({ name: 'AES-CBC', length: 256 }, true, [
      'encrypt',
      'decrypt',
    ]);
    const jwk = await crypto.subtle.exportKey('jwk', key);
    return { k: jwk.k as string, iv: Array.from(iv).join(',') };
  } catch {
    const raw = crypto.getRandomValues(new Uint8Array(32));
    const k = btoa(String.fromCharCode(...raw))
      .replace(/\+/g, '-')
      .replace(/\//g, '_')
      .replace(/=+$/, '');
    return { k, iv: Array.from(iv).join(',') };
  }
}

/** Grab a JPEG frame from a <video>. Caps width at 1920px, q0.92 (same as the hosted client). */
export function captureFrame(
  video: HTMLVideoElement,
  maxWidth = 1920,
  quality = 0.92
): { dataUrl: string; canvas: HTMLCanvasElement } | null {
  const w = video.videoWidth;
  const h = video.videoHeight;
  if (!w || !h) return null;
  const scale = Math.min(1, maxWidth / w);
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(w * scale);
  canvas.height = Math.round(h * scale);
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;
  ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
  return { dataUrl: canvas.toDataURL('image/jpeg', quality), canvas };
}

/** Mean luminance (0-255) of a canvas, sampled. */
export function meanLuminance(canvas: HTMLCanvasElement): number {
  const ctx = canvas.getContext('2d');
  if (!ctx) return 0;
  const w = Math.min(160, canvas.width);
  const h = Math.max(1, Math.round((canvas.height * w) / canvas.width));
  const tmp = document.createElement('canvas');
  tmp.width = w;
  tmp.height = h;
  const tctx = tmp.getContext('2d');
  if (!tctx) return 0;
  tctx.drawImage(canvas, 0, 0, w, h);
  const d = tctx.getImageData(0, 0, w, h).data;
  let sum = 0;
  for (let i = 0; i < d.length; i += 4) sum += 0.2126 * d[i] + 0.7152 * d[i + 1] + 0.0722 * d[i + 2];
  return sum / (d.length / 4);
}

export interface LivenessClientResult {
  detected?: boolean;
  confidence?: number;
  framing?: 'ok' | 'partial' | 'absent';
  inFrame?: boolean;
  centered?: boolean;
  lookingAway?: boolean;
  /** B4: 2+ faces in >= 2 frames (stored by the backend in `improved` fidelity mode only). */
  multipleFaces?: boolean;
  /** B4: PROVISIONAL virtual-background heuristic (see lib/faceTracker.ts). */
  virtualBackground?: boolean;
}

/**
 * Client-side liveness for a single captured frame, via the MediaPipe
 * FaceLandmarker in `lib/faceTracker.ts` (B1). Never returns an empty result:
 * when MediaPipe is unavailable it returns the explicit
 * `{detected:false, confidence:0.1, framing:'absent'}`.
 *
 * Interview code should prefer `submitLivenessWithSnapshot` (integrity.ts),
 * which summarises the tracker's 60-second window instead of one frame (B13).
 */
export async function computeLiveness(canvas: HTMLCanvasElement): Promise<LivenessClientResult> {
  const res = await burstFaceCheck(null, canvas, 1);
  return res ?? { ...TRACKER_UNAVAILABLE_RESULT };
}

export function formatDuration(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  const m = Math.floor(s / 60);
  return `${m}:${String(s % 60).padStart(2, '0')}`;
}
