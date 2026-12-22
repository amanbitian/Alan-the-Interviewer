/** Shared types for the Coding practice and SQL practice sections. */

export type Difficulty = 'Easy' | 'Medium' | 'Hard';
export type Status = 'todo' | 'attempted' | 'solved';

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
  /** Typical time to solve, in minutes. */
  minutes: number;
  statement: string;
  /** One nudge, shown on demand. */
  hint?: string;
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
  cheatsheet: Cheatsheet;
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

const DIFF: Record<'E' | 'M' | 'H', Difficulty> = { E: 'Easy', M: 'Medium', H: 'Hard' };
const MINUTES: Record<Difficulty, number> = { Easy: 20, Medium: 35, Hard: 50 };

export function rowsToQuestions(topicId: string, rows: Row[]): PracticeQuestion[] {
  return rows.map(([title, d, tags, companies, statement, hint], i) => {
    const difficulty = DIFF[d];
    return {
      id: `${topicId}-${i + 1}`,
      topicId,
      title,
      difficulty,
      tags: tags.split(',').map((t) => t.trim()).filter(Boolean),
      companies: companies.split(',').map((t) => t.trim()).filter(Boolean),
      minutes: MINUTES[difficulty],
      statement,
      hint,
    };
  });
}
