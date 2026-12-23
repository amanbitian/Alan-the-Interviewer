/**
 * System design and LLM practice: 9 topics, 100 questions.
 * Content: tools/practice_guides/design (generated into ./topics).
 */
import { useEffect, useState } from 'react';
import type { Diagram } from '@/pages/practice/GuideDiagram';
import type { GuideTable } from '@/pages/practice/guideParts';
import { DIFF, type PracticeQuestion, type PracticeTopic, type TopicMeta } from '@/pages/practice/types';
import metas from './topics/index.json';

export const BASE = '/design-practice';
export const METAS: TopicMeta[] = metas;

interface RawQuestion {
  title: string;
  level: 'E' | 'M' | 'H';
  tags: string[];
  minutes: number;
  ask: string;
  hint: string;
  /** What a good answer contains. */
  points: string[];
  show: ({ t: 'diagram'; d: Diagram } | ({ t: 'table' } & GuideTable))[];
  /** A short answer to say out loud. */
  say: string;
  watch: string;
  next: string;
}

export interface DesignQuestion extends PracticeQuestion, Pick<RawQuestion, 'points' | 'show' | 'say' | 'watch' | 'next'> {}
export interface DesignTopic extends PracticeTopic {
  questions: DesignQuestion[];
}

const FILES = import.meta.glob<{ default: RawQuestion[] }>(['./topics/*.json', '!./topics/index.json']);

/** Question ids are `<topicId>-<n>`: add new questions at the end of a topic. */
async function load(meta: TopicMeta): Promise<DesignTopic> {
  const raw = (await FILES[`./topics/${meta.id}.json`]()).default;
  const questions = raw.map(({ level, ask, ...q }, i) => ({
    ...q,
    id: `${meta.id}-${i + 1}`,
    topicId: meta.id,
    difficulty: DIFF[level],
    statement: ask,
    companies: [],
  }));
  return { ...meta, questions };
}

let all: Promise<DesignTopic[]> | null = null;

export function useDesignTopics() {
  const [state, setState] = useState<{ topics: DesignTopic[] | null; error?: string }>({ topics: null });
  useEffect(() => {
    let live = true;
    all ??= Promise.all(METAS.map(load));
    all.then(
      (topics) => live && setState({ topics }),
      (e: unknown) => {
        all = null; // so opening the page again tries again
        if (live) setState({ topics: null, error: e instanceof Error ? e.message : String(e) });
      }
    );
    return () => {
      live = false;
    };
  }, []);
  return state;
}
