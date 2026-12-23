/**
 * Tells the server about a microphone or voice failure during the interview, so
 * the reviewer can see why a session went wrong. Never shows or throws anything.
 *
 * Failures often come with a bad connection, so a report that cannot be sent is
 * kept, with the time it happened, and tried again. The same problem on the same
 * question is reported once.
 */
export type ProblemKind =
  | 'mic_silent'
  | 'mic_unreadable'
  | 'mic_lost'
  | 'recorder_failed'
  | 'no_speech'
  | 'recognition_failed'
  | 'speech_not_recognised'
  | 'voice_not_played'
  | 'voice_fallback';

export interface ProblemReport {
  kind: ProblemKind;
  detail?: string;
  at: string;
}

const MAX_DETAIL = 200;
const MAX_WAITING = 30;
const MAX_TRIES = 40;

export function createProblemReporter(
  send: (report: ProblemReport) => Promise<unknown>,
  opts: { retryMs?: number; worthRetrying?: (e: unknown) => boolean } = {}
) {
  const retryMs = opts.retryMs ?? 15_000;
  const seen = new Set<string>();
  const waiting: { report: ProblemReport; tries: number }[] = [];
  let sending = false;
  let timer: ReturnType<typeof setTimeout> | null = null;

  const flush = async () => {
    if (sending) return;
    sending = true;
    try {
      while (waiting.length) {
        const next = waiting[0];
        try {
          await send(next.report);
        } catch (e) {
          next.tries += 1;
          const again = next.tries < MAX_TRIES && (opts.worthRetrying?.(e) ?? true);
          if (again) {
            if (timer === null) {
              timer = setTimeout(() => {
                timer = null;
                void flush();
              }, retryMs);
            }
            return;
          }
        }
        waiting.shift();
      }
    } finally {
      sending = false;
    }
  };

  return (kind: ProblemKind, detail?: string, questionId?: string) => {
    const key = `${kind}:${questionId ?? ''}`;
    if (seen.has(key) || waiting.length >= MAX_WAITING) return;
    seen.add(key);
    waiting.push({
      report: { kind, at: new Date().toISOString(), ...(detail ? { detail: detail.slice(0, MAX_DETAIL) } : {}) },
      tries: 0,
    });
    void flush();
  };
}
