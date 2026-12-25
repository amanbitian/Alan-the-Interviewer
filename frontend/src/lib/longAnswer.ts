/** Long answers: a real interviewer cuts in after a while, politely and once. Pure, so it can be tested. */

export const CUT_IN_AFTER_MS = 150_000;
/** Buddy waits for a breath, so it does not talk over a word... */
export const BREATH_MS = 300;
/** ...but not forever. */
export const CUT_IN_AT_LATEST_MS = 170_000;
export const CUT_IN_LINE = 'Let me stop you there, one thing I want to understand.';

/** Sections of an interview that are a conversation. Long answers are normal in design and case questions. */
const TALK_SECTIONS = ['projects', 'skills', 'behaviour'];

export interface InterviewPart {
  /** The section of the open question; unknown on an older server. */
  section?: string | null;
  /** An editor is open. */
  coding: boolean;
}

export function isTalkSection(part: InterviewPart): boolean {
  return !part.coding && TALK_SECTIONS.includes(part.section ?? '');
}

export function shouldCutIn(a: { talk: boolean; alreadyDone: boolean; talkedMs: number; quietMs: number }): boolean {
  if (!a.talk || a.alreadyDone || a.talkedMs < CUT_IN_AFTER_MS) return false;
  return a.quietMs >= BREATH_MS || a.talkedMs >= CUT_IN_AT_LATEST_MS;
}
