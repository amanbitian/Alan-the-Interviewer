/** Which questions belong to the Blind 75 / Blind 150 lists and have a walkthrough. */
import index from './guides/index.json';
import type { StudyList } from './types';

/** Walkthrough id -> [file in ./guides, 1 if it is in Blind 75]. Every entry is in Blind 150. */
const GUIDES = index.guides as unknown as Record<string, [string, number]>;
/** Question id -> walkthrough id. The same problem can appear in several topics. */
const IDS = index.ids as Record<string, string>;

export const STUDY_LISTS: StudyList[] = ['Blind 75', 'Blind 150'];

export const guideGroup = (guide: string) => GUIDES[guide][0];

export function studyInfo(questionId: string): { guide?: string; lists?: StudyList[] } {
  const guide = IDS[questionId];
  if (!guide) return {};
  return { guide, lists: GUIDES[guide][1] ? ['Blind 75', 'Blind 150'] : ['Blind 150'] };
}
