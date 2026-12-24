import { Button, Select, Space, Switch, Typography } from 'antd';
import type {
  BlueprintOptions, BlueprintSetup, Difficulty, QuestionSource, SectionChoice, SectionKey, TopicCounts,
} from '@/api/blueprint';
import { DIFFICULTIES, DIFFICULTY_LABEL, hasResume } from './setup';

const { Text } = Typography;

const SOURCES: { value: QuestionSource; label: string }[] = [
  { value: 'company', label: 'Company, recent questions' },
  { value: 'random', label: 'Random' },
  { value: 'blind75', label: 'Blind 75' },
  { value: 'blind150', label: 'Blind 150' },
  { value: 'topics', label: 'My topics' },
];

/** Which sections run, how hard each is, and what the coding question is about. */
export function SectionsEditor({ options, setup, sections, custom, counts, onSections, onReset, onChange }: {
  options: BlueprintOptions;
  setup: BlueprintSetup;
  /** What runs now: the person's own choice, or what Buddy suggests. */
  sections: SectionChoice[];
  custom: boolean;
  /** Coding questions per topic for the chosen source; undefined while loading. */
  counts?: TopicCounts;
  onSections: (sections: SectionChoice[]) => void;
  onReset: () => void;
  onChange: (change: Partial<BlueprintSetup>) => void;
}) {
  const chosen = (key: SectionKey) => sections.find((s) => s.section === key);
  const edit = (key: SectionKey, change: Partial<SectionChoice>) =>
    onSections(sections.map((s) => (s.section === key ? { ...s, ...change } : s)));
  const toggle = (key: SectionKey, on: boolean) =>
    onSections(on ? [...sections, { section: key, difficulty: setup.difficulty, choice: null }]
      : sections.filter((s) => s.section !== key));
  const choices = (key: SectionKey) =>
    key === 'case_study' ? options.caseTypes.map((t) => ({ value: t.key, label: t.label }))
      : key === 'design' ? options.designTopics.map((t) => ({ value: t.id, label: t.label }))
        : null;

  const codingDifficulty: Difficulty = chosen('coding')?.difficulty ?? setup.difficulty;
  const pickTopics = (codingTopics: string[]) => onChange({
    codingTopics,
    // Random means every topic, so choosing one is no longer random.
    ...(codingTopics.length && setup.questionSource === 'random' ? { questionSource: 'topics' as const } : {}),
  });

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Text type="secondary">
        {custom ? 'You chose these sections.' : 'Buddy chose these sections for you.'}
        {custom && <Button type="link" size="small" onClick={onReset}>Use Buddy&apos;s choice</Button>}
      </Text>
      {options.sections.map(({ key, label, minMinutes, help }) => {
        const section = chosen(key);
        const needsResume = key === 'projects' && !hasResume(setup);
        const extra = choices(key);
        return (
          <div key={key}>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
              <Space style={{ minWidth: 150 }}>
                <Switch size="small" checked={Boolean(section)} disabled={needsResume && !section} aria-label={label}
                  onChange={(on) => toggle(key, on)} />
                <Text strong={Boolean(section)}>{label}</Text>
              </Space>
              {section && (
                <Select size="small" value={section.difficulty} options={DIFFICULTIES} style={{ width: 100 }}
                  aria-label={`${label} difficulty`} onChange={(difficulty) => edit(key, { difficulty })} />
              )}
              {section && extra && (
                <Select size="small" showSearch optionFilterProp="label" value={section.choice ?? ''}
                  options={[{ value: '', label: 'Random' }, ...extra]} style={{ width: 200, maxWidth: '100%' }}
                  aria-label={`${label} type`} onChange={(value) => edit(key, { choice: value || null })} />
              )}
            </div>
            <Text type="secondary" style={{ fontSize: 12 }}>
              {needsResume ? 'Needs a resume.' : `${help ? `${help} ` : ''}At least ${minMinutes} min.`}
            </Text>
          </div>
        );
      })}
      {(chosen('coding') || setup.codingTopics.length > 0) && (
        <div>
          <Text strong>Coding questions from</Text>
          <Select value={setup.questionSource} style={{ width: '100%', margin: '4px 0 12px' }}
            aria-label="Coding question source"
            options={SOURCES.map((s) => ({ ...s, disabled: s.value === 'company' && !setup.company }))}
            onChange={(questionSource) =>
              onChange({ questionSource, ...(questionSource === 'random' ? { codingTopics: [] } : {}) })} />
          <Space style={{ width: '100%', justifyContent: 'space-between' }}>
            <Text strong>Coding topics</Text>
            <Button size="small" type="link" disabled={!setup.codingTopics.length} onClick={() => pickTopics([])}>
              Random
            </Button>
          </Space>
          <Select mode="multiple" allowClear optionFilterProp="label" value={setup.codingTopics} onChange={pickTopics}
            placeholder="Random: any topic" aria-label="Coding topics" style={{ width: '100%', marginTop: 4 }}
            options={options.topics.map((t) => {
              const count = counts ? counts[t.key]?.[codingDifficulty] ?? 0 : undefined;
              return {
                value: t.key,
                label: count === undefined ? t.label : `${t.label} (${count})`,
                // A picked one stays clickable, so it can be taken out again.
                disabled: count === 0 && !setup.codingTopics.includes(t.key),
              };
            })} />
          <Text type="secondary" style={{ fontSize: 12 }}>
            The number is how many {DIFFICULTY_LABEL[codingDifficulty].toLowerCase()} questions Buddy has.
          </Text>
        </div>
      )}
    </Space>
  );
}
