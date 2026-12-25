import { useEffect, useState } from 'react';
import dayjs from 'dayjs';
import type {
  BlueprintSetup, Difficulty, FocusTopic, InterviewerStyle, InterviewMode, Level, SectionChoice,
} from '@/api/blueprint';

export const DIFFICULTY_LABEL: Record<Difficulty, string> = { easy: 'Easy', medium: 'Medium', hard: 'Hard' };
export const DIFFICULTIES = (Object.keys(DIFFICULTY_LABEL) as Difficulty[])
  .map((value) => ({ value, label: DIFFICULTY_LABEL[value] }));
export const LEVELS: { value: Level; label: string }[] = [
  { value: 'junior', label: 'Junior' }, { value: 'mid', label: 'Mid' }, { value: 'senior', label: 'Senior' },
];

export const MODES: { value: InterviewMode; label: string; help: string }[] = [
  { value: 'learn', label: 'Learn', help: 'One new idea in about 10 minutes, without a score.' },
  { value: 'coach', label: 'Coach', help: 'Practice with hints and a score, on what you need most.' },
  { value: 'real', label: 'Real', help: 'Like the real thing: no hints, and a clear result.' },
];
export const STYLES: { value: InterviewerStyle; label: string }[] = [
  { value: '', label: 'My usual style' },
  { value: 'mentor', label: 'Mentor: do you understand it?' },
  { value: 'senior', label: 'Senior engineer: how does it work?' },
  { value: 'sceptic', label: 'Sceptic: can you prove it?' },
  { value: 'manager', label: 'Hiring manager: what was your part?' },
];

export const DEFAULT_SETUP: BlueprintSetup = {
  mode: 'practice', inputCase: 'role', resumeText: '', jdText: '',
  role: 'software_developer', roleTitle: '', topic: '', level: 'mid',
  company: null, companyName: '', companyGroup: '',
  durationMinutes: 45, questionSource: 'random', codingTopics: [], difficulty: 'medium', sections: [],
  interviewMode: 'coach', interviewerStyle: '', noMemory: false, focus: [], prepTask: '',
};

export const hasResume = (setup: BlueprintSetup) => setup.inputCase === 'resume' || setup.inputCase === 'resume_jd';
export const hasJd = (setup: BlueprintSetup) => setup.inputCase === 'jd' || setup.inputCase === 'resume_jd';

/** The three fields the server expects, whatever else came with a suggestion. */
export const sectionChoice = ({ section, difficulty, choice }: SectionChoice): SectionChoice =>
  ({ section, difficulty, choice: choice ?? null });

/** `kv-cache` → "Kv cache", for a topic that came without its name. */
export const focusLabel = ({ label, concept }: FocusTopic) =>
  label || `${concept.charAt(0).toUpperCase()}${concept.slice(1).replace(/-/g, ' ')}`;

/** Tells a setup for the full interview (from the Skill map or Pre Buddy) from one for the quick practice. */
export const isFullSetup = (setup: unknown): setup is Partial<BlueprintSetup> =>
  Boolean(setup) && typeof setup === 'object'
  && ['interviewMode', 'prepTask', 'inputCase', 'role', 'sections'].some((key) => key in (setup as object));

/** What is sent for a lesson: one idea needs no company, sections or length. */
export const asLesson = (setup: BlueprintSetup): BlueprintSetup => ({
  ...setup, mode: 'practice', inputCase: 'role', resumeText: '', jdText: '', company: null, companyName: '', companyGroup: '',
  durationMinutes: 15, difficulty: 'medium', questionSource: 'random', codingTopics: [], interviewerStyle: '',
  sections: [{ section: 'skills', difficulty: 'medium', choice: null }],
});

/** A saved or suggested setup on top of the defaults. The resume and job texts are never part of it. */
export function prefill(saved: Partial<BlueprintSetup> | null | undefined): BlueprintSetup {
  const setup: BlueprintSetup = { ...DEFAULT_SETUP };
  if (saved && typeof saved === 'object') {
    for (const key of Object.keys(DEFAULT_SETUP) as (keyof BlueprintSetup)[]) {
      if (saved[key] !== undefined && saved[key] !== null) Object.assign(setup, { [key]: saved[key] });
    }
  }
  return { ...setup, mode: 'practice', resumeText: '', jdText: '', sections: setup.sections.map(sectionChoice) };
}

const LAST_SETUP = 'alan.blueprint.setup';

export function lastSetup(): BlueprintSetup {
  try {
    return prefill(JSON.parse(localStorage.getItem(LAST_SETUP) ?? 'null'));
  } catch {
    return prefill(null);
  }
}

export function rememberSetup(setup: BlueprintSetup): void {
  try {
    // What to ask about, and the task it belongs to, are for one interview only. So is leaving the memory out.
    const { resumeText: _resume, jdText: _jd, focus: _focus, prepTask: _task, noMemory: _memory, ...rest } = setup;
    localStorage.setItem(LAST_SETUP, JSON.stringify(rest));
  } catch {
    // The interview works without it.
  }
}

/** The mock interview the start screen offers to reopen (also used by the quick practice). */
export function rememberSession(userId: number, sessionId: string): void {
  try {
    localStorage.setItem(`alan.mock.last.${userId}`, sessionId);
  } catch {
    // The interview works without it.
  }
}

export const TIME_ZONE = Intl.DateTimeFormat().resolvedOptions().timeZone;

export const showTime = (iso: string) => dayjs(iso).format('ddd D MMM YYYY, HH:mm');

/** What is wrong with a chosen start time, or undefined. `local` is a datetime-local value. */
export function timeProblem(local: string): string | undefined {
  if (!local || !dayjs(local).isValid()) return 'Pick a date and time.';
  return dayjs(local).isBefore(dayjs()) ? 'This time has passed. Pick a later one.' : undefined;
}

export const toIso = (local: string) => dayjs(local).toISOString();

/** The current time, updated every few seconds, for "opens at" states. */
export function useNow(everyMs = 5000): number {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), everyMs);
    return () => window.clearInterval(timer);
  }, [everyMs]);
  return now;
}
