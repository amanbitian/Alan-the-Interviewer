/**
 * Topic registry. Each topic's questions and cheatsheet live in their own
 * module under ./data and load on demand, so the practice chunk stays small
 * until a topic is opened.
 */
import type { PracticeTopic } from './types';

export interface TopicMeta {
  id: string;
  label: string;
  blurb: string;
  color: string;
  load: () => Promise<PracticeTopic>;
}

const t = (id: string, label: string, color: string, blurb: string, load: () => Promise<{ default: PracticeTopic }>): TopicMeta => ({
  id,
  label,
  color,
  blurb,
  load: () => load().then((m) => m.default),
});

export const TOPICS: TopicMeta[] = [
  t('arrays', 'Arrays', '#3b5bdb', 'Indexing, prefix sums, in-place tricks and matrix walks.', () => import('./data/arrays')),
  t('strings', 'Strings', '#0ca678', 'Parsing, palindromes, anagrams and pattern matching.', () => import('./data/strings')),
  t('loops', 'Loops & Patterns', '#f08c00', 'Nested loops, number patterns and simulation.', () => import('./data/loops')),
  t('data', 'Data Manipulation', '#d6336c', 'Hash maps, grouping, counting, merging and cleaning records.', () => import('./data/data')),
  t('two-pointers', 'Two Pointers & Window', '#7048e8', 'Pairs, partitions and sliding windows over sequences.', () => import('./data/twoPointers')),
  t('binary-search', 'Binary Search', '#1098ad', 'Search on sorted data and on the answer itself.', () => import('./data/binarySearch')),
  t('sorting', 'Sorting', '#e8590c', 'Custom comparators, intervals and order statistics.', () => import('./data/sorting')),
  t('linked-list', 'Linked List', '#2f9e44', 'Pointer rewiring, cycles, merging and reversing.', () => import('./data/linkedList')),
  t('stacks-queues', 'Stacks & Queues', '#c2255c', 'Monotonic stacks, parsing, deques and design.', () => import('./data/stacksQueues')),
  t('trees', 'Trees', '#5f3dc4', 'Traversals, BST rules, paths and construction.', () => import('./data/trees')),
  t('graphs', 'Graphs', '#1971c2', 'BFS, DFS, topological sort, union-find and shortest paths.', () => import('./data/graphs')),
  t('heaps', 'Heaps', '#e67700', 'Top-K, streaming medians and merging sorted streams.', () => import('./data/heaps')),
  t('greedy', 'Greedy', '#087f5b', 'Locally best choices that add up to a global optimum.', () => import('./data/greedy')),
  t('dp', 'Dynamic Programming', '#a61e4d', 'Overlapping subproblems, memoisation and tabulation.', () => import('./data/dp')),
  t('backtracking', 'Backtracking', '#862e9c', 'Choose, explore, undo: subsets, permutations and boards.', () => import('./data/backtracking')),
  t('bits-math', 'Bits & Math', '#495057', 'Bit tricks, number theory and arithmetic edge cases.', () => import('./data/bitsMath')),
  t('oop', 'OOP & Design', '#1864ab', 'Class design, SOLID, and low-level design problems.', () => import('./data/oop')),
];

export const TOPIC_BY_ID: Record<string, TopicMeta> = Object.fromEntries(TOPICS.map((x) => [x.id, x]));

let all: Promise<PracticeTopic[]> | null = null;

/** Every topic, loaded once and cached. */
export function loadAllTopics(): Promise<PracticeTopic[]> {
  if (!all) all = Promise.all(TOPICS.map((x) => x.load()));
  return all;
}

export function loadTopic(id: string): Promise<PracticeTopic> {
  const meta = TOPIC_BY_ID[id];
  if (!meta) return Promise.reject(new Error(`Unknown topic ${id}`));
  return meta.load();
}
