/** Small pieces the skill map, the memory page, the Today card and Pre Buddy share. */
import React from 'react';
import { Alert, Button, Tag, Tooltip } from 'antd';
import dayjs from 'dayjs';
import type { NavigateFunction } from 'react-router-dom';
import { friendly, type Family, type Focus, type Shown, type SkillMark, type SkillState, type StartSetup } from '@/api/coach';
import './coach.css';

export const FAMILIES: { key: Family; label: string; help: string }[] = [
  { key: 'explain', label: 'Explain', help: 'Do you understand it?' },
  { key: 'build', label: 'Build', help: 'Can you make it?' },
  { key: 'fix', label: 'Fix', help: 'Can you find the fault?' },
  { key: 'choose', label: 'Choose', help: 'Can you compare?' },
  { key: 'run', label: 'Run', help: 'Does it survive real life?' },
];
export const STORY = { key: 'story' as Family, label: 'Your story', help: 'A real example from your work' };
export const familyLabel = (key: string) => [...FAMILIES, STORY].find((f) => f.key === key)?.label ?? '';

const SHOWN: Record<Shown, { sign: string; word: string }> = {
  good: { sign: '●', word: 'good' },
  partly: { sign: '◐', word: 'partly' },
  miss: { sign: '✕', word: 'missed' },
};

export const FamilySign: React.FC<{ family: { label: string; help: string }; shown?: Shown; needed?: boolean }> = ({ family, shown, needed }) => {
  const { sign, word } = SHOWN[shown] ?? { sign: '–', word: 'not asked' };
  const text = `${family.label}: ${word}${needed ? '. Your job needs this' : ''}`;
  return (
    <Tooltip title={`${text}. ${family.help}`}>
      <span className={`co-sign co-sign-${shown ?? 'none'}${needed ? ' co-needed' : ''}`} role="img" aria-label={text}>{sign}</span>
    </Tooltip>
  );
};

export const Legend: React.FC = () => (
  <div className="co-legend">
    {(Object.keys(SHOWN) as Shown[]).map((key) => (
      <span key={key}><span className={`co-sign co-sign-${key}`}>{SHOWN[key].sign}</span> {SHOWN[key].word}</span>
    ))}
    <span><span className="co-sign co-sign-none">–</span> not asked</span>
    <span><span className="co-sign co-needed">–</span> your job needs this</span>
  </div>
);

export const STATES: Record<SkillState, { label: string; color?: string; help: string }> = {
  new: { label: 'New', help: 'Nothing shown yet' },
  learning: { label: 'Learning', color: 'gold', help: 'Something shown, not solid yet' },
  solid: { label: 'Solid', color: 'blue', help: 'Good answers in two different ways, some days apart' },
  job_ready: { label: 'Job-ready', color: 'green', help: 'Solid, and good in everything your job needs' },
};

const MARKS: Record<SkillMark, { label: string; help: string }> = {
  due: { label: 'Due', help: 'Time for a review' },
  check_again: { label: 'Check again', help: 'One miss after it was solid. The next question decides' },
  not_shown: { label: 'Not shown', help: 'On your resume or read in a lesson, but not shown yet' },
};

export const StateTag: React.FC<{ state: SkillState }> = ({ state }) => {
  const s = STATES[state] ?? STATES.new;
  return <Tooltip title={s.help}><Tag color={s.color} style={{ marginInlineEnd: 0 }}>{s.label}</Tag></Tooltip>;
};

export const MarkTags: React.FC<{ marks?: SkillMark[] }> = ({ marks }) => (
  <>
    {(marks ?? []).filter((m) => MARKS[m]).map((m) => (
      <Tooltip key={m} title={MARKS[m].help}>
        <Tag bordered={false} color={m === 'check_again' ? 'orange' : undefined} style={{ marginInlineEnd: 0 }}>{MARKS[m].label}</Tag>
      </Tooltip>
    ))}
  </>
);

/** "today", "tomorrow", "in 5 days". A date that has passed is simply due today. */
export function whenDue(date: string | null | undefined): string {
  if (!date || !dayjs(date).isValid()) return '–';
  const days = dayjs(date).startOf('day').diff(dayjs().startOf('day'), 'day');
  if (days <= 0) return 'today';
  return days === 1 ? 'tomorrow' : `in ${days} days`;
}

export const showDay = (date: string | null | undefined) => (date && dayjs(date).isValid() ? dayjs(date).format('D MMM YYYY') : '');

/** Something could not be loaded or saved. */
export const Trouble: React.FC<{ error: unknown; onRetry?: () => void }> = ({ error, onRetry }) => (
  <Alert type="warning" showIcon message={friendly(error)}
    action={onRetry && <Button size="small" onClick={onRetry}>Try again</Button>} />
);

/** Open the start page of an interview with these choices filled in. */
export const openStart = (navigate: NavigateFunction, setup: StartSetup) => navigate('/mock-interview', { state: { setup } });

/** "Practise this": the families the job still needs come first, else the ones that went wrong, else a first question. */
export function practiseSetup(
  concept: { id: string; label: string; openFamilies?: Family[]; families?: Partial<Record<Family, Shown>> },
  people: boolean, base: StartSetup = {},
): StartSetup {
  const weak = (Object.keys(concept.families ?? {}) as Family[]).filter((f) => concept.families[f] !== 'good');
  const open = concept.openFamilies ?? [];
  const families = [...new Set([...open.filter((f) => weak.includes(f)), ...open, ...weak])].slice(0, 2);
  const wanted = families.length ? families : [people ? 'story' : 'explain'];
  const focus: Focus[] = wanted.map((family) => ({ concept: concept.id, label: concept.label, family, reason: `You picked ${concept.label} on your skill map.` }));
  return { ...base, focus, interviewMode: 'coach' };
}
