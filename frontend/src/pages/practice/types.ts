/** Shared types for the Coding practice and SQL practice sections. */
import { studyInfo } from './lists';

export type Difficulty = 'Easy' | 'Medium' | 'Hard';
export type Status = 'todo' | 'attempted' | 'solved';
/** "Blind 150" is the NeetCode 150, which contains all of Blind 75. */
export type StudyList = 'Blind 75' | 'Blind 150';

export interface PracticeQuestion {
  /** `<topicId>-<n>`; stable, used as the progress key. */
  id: string;
  topicId: string;
  title: string;
  difficulty: Difficulty;
  /** Sub-topic / technique tags (e.g. "Prefix sum", "Kadane"). */
  tags: string[];
  /** Companies that commonly ask it (community-reported, not official). */
  companies: string[];
  /** In how many of 11 public question lists it is (design questions only). */
  asked?: number;
  /** Typical time to solve, in minutes. */
  minutes: number;
  statement: string;
  /** One nudge, shown on demand. */
  hint?: string;
  /** Well-known lists that contain this problem. */
  lists?: StudyList[];
  /** Id of the full walkthrough; the same problem in another topic shares it. */
  guide?: string;
}

export interface CheatPattern {
  name: string;
  idea: string;
  code?: string;
}

export interface Cheatsheet {
  /** Two-line summary of the topic. */
  summary: string;
  /** Signals in a problem statement that point to this topic. */
  recognise: string[];
  /** Approaches / templates to reach for. */
  patterns: CheatPattern[];
  /** Language methods and built-ins worth knowing: [call, what it does]. */
  methods: [string, string][];
  /** Typical complexities: [operation, cost]. */
  complexity: [string, string][];
  /** Mistakes that cost interviews. */
  pitfalls: string[];
  /** Suggested order to attack the questions. */
  roadmap: string[];
}

export interface TopicMeta {
  id: string;
  label: string;
  blurb: string;
  /** Accent colour for the topic card. */
  color: string;
}

export interface PracticeTopic extends TopicMeta {
  /** The dense revision page; the design topics only have a lesson. */
  cheatsheet?: Cheatsheet;
  questions: PracticeQuestion[];
}

/** Compact row used by the data files: title, difficulty, tags, companies, statement, hint. */
export type Row = [
  title: string,
  difficulty: 'E' | 'M' | 'H',
  tags: string,
  companies: string,
  statement: string,
  hint?: string,
];

export const DIFF: Record<'E' | 'M' | 'H', Difficulty> = { E: 'Easy', M: 'Medium', H: 'Hard' };
const MINUTES: Record<Difficulty, number> = { Easy: 20, Medium: 35, Hard: 50 };

export function rowsToQuestions(topicId: string, rows: Row[]): PracticeQuestion[] {
  return rows.map(([title, d, tags, companies, statement, hint], i) => {
    const difficulty = DIFF[d];
    const id = `${topicId}-${i + 1}`;
    return {
      id,
      topicId,
      title,
      difficulty,
      tags: tags.split(',').map((t) => t.trim()).filter(Boolean),
      companies: companies.split(',').map((t) => t.trim()).filter(Boolean),
      minutes: MINUTES[difficulty],
      statement,
      hint,
      ...studyInfo(id),
    };
  });
}
