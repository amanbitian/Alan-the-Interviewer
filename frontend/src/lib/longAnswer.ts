/** Long answers: a real interviewer cuts in after a while, politely and once. Pure, so it can be tested. */

export const CUT_IN_AFTER_MS = 150_000;
/** Buddy waits for a breath, so it does not talk over a word... */
export const BREATH_MS = 300;
/** ...but not forever. */
export const CUT_IN_AT_LATEST_MS = 170_000;
export const CUT_IN_LINE = 'Let me stop you there, one thing I want to understand.';

/** Sections of a full interview that are a conversation. Long answers are normal in design and case questions. */
const TALK_SECTIONS = ['projects', 'skills', 'behaviour'];

export interface InterviewPart {
  /** `practice.kind`: "blueprint" for a full interview, empty for a mock interview about one topic. */
  kind?: string;
  /** The section of the open question (full interviews); unknown on an older server. */
  section?: string | null;
  /** The mock interview is a system design question. */
  design?: boolean;
  /** An editor is open. */
  coding: boolean;
}

export function isTalkSection(part: InterviewPart): boolean {
  if (part.coding || part.design) return false;
  return part.kind === 'blueprint' ? TALK_SECTIONS.includes(part.section ?? '') : !part.kind;
}

export function shouldCutIn(a: { talk: boolean; alreadyDone: boolean; talkedMs: number; quietMs: number }): boolean {
  if (!a.talk || a.alreadyDone || a.talkedMs < CUT_IN_AFTER_MS) return false;
  return a.quietMs >= BREATH_MS || a.talkedMs >= CUT_IN_AT_LATEST_MS;
}
