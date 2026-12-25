/** Skill map: what has been shown, per concept and in five ways, and what to practise next. */
import React, { useState } from 'react';
import { Button, Card, Collapse, Empty, Progress, Segmented, Select, Skeleton, Tag, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router-dom';
import { blueprintApi, type Level } from '@/api/blueprint';
import { coachApi, prepApi, type SkillArea, type SkillConcept } from '@/api/coach';
import { useFeature } from '@/lib/features';
import { DIFFICULTY_LABEL, lastSetup, LEVELS } from '@/pages/blueprint/setup';
import { useCandidateId } from '@/pages/local/practiceCandidate';
import {
  FAMILIES, familyLabel, FamilySign, Legend, MarkTags, openStart, practiseSetup, showDay, StateTag, STORY, Trouble, whenDue,
} from './parts';

const { Title, Text } = Typography;
const PEOPLE = 'people';
/** The score a good answer needs. */
const TARGET = 3.5;

type Show = 'job' | 'started' | 'all';
const started = (c: SkillConcept) => c.state !== 'new' || (c.marks?.length ?? 0) > 0;

const Trend: React.FC<{ area: SkillArea }> = ({ area: { first, latest } }) => {
  if (latest == null) return null;
  const change = first == null ? 0 : latest - first;
  const arrow = change >= 0.2 ? '↗' : change <= -0.2 ? '↘' : '→';
  return (
    <Text type="secondary" style={{ fontSize: 13 }}>
      {first == null || first === latest ? `Score ${latest.toFixed(1)}` : `First ${first.toFixed(1)} ${arrow} latest ${latest.toFixed(1)}`}
      {' · '}target {TARGET}
    </Text>
  );
};

const Details: React.FC<{ concept: SkillConcept }> = ({ concept: c }) => {
  const facts = [
    c.last && `Last asked ${showDay(c.last)}`,
    c.questions > 0 && `${c.questions} different question${c.questions === 1 ? '' : 's'}`,
    c.hardest && `Hardest level shown: ${DIFFICULTY_LABEL[c.hardest] ?? c.hardest}`,
  ].filter(Boolean);
  return (
    <div className="co-details">
      <div className="co-muted">{facts.length ? facts.join(' · ') : 'Buddy has not asked about this yet.'}</div>
      {c.openFamilies?.length > 0 && <div>Still open for your job: {c.openFamilies.map(familyLabel).join(', ')}</div>}
      {c.mistakes?.length > 0 && (
        <div>
          <b>Open mistakes</b>
          <ul>
            {c.mistakes.map((m, i) => <li key={i}>{m.text}{m.at && <span className="co-muted"> ({showDay(m.at)})</span>}</li>)}
          </ul>
        </div>
      )}
      {c.lessons?.length > 0 && (
        <div className="co-row">
          <b>Read about it</b>
          {c.lessons.map((l) => <Link key={l.path} to={l.path}>{l.page.replace(/-/g, ' ')}</Link>)}
        </div>
      )}
    </div>
  );
};

const ConceptRow: React.FC<{ concept: SkillConcept; people: boolean; onPractise: () => void }> = ({ concept: c, people, onPractise }) => {
  const [open, setOpen] = useState(false);
  return (
    <div className="co-concept">
      <div className="co-map-line">
        <button type="button" className="co-name co-cell-name" aria-expanded={open} onClick={() => setOpen(!open)}>
          <b>{c.label}</b>
          <div className="co-row" style={{ gap: 4 }}>
            <StateTag state={c.state} />
            <MarkTags marks={c.marks} />
            {c.mistakes?.length > 0 && (
              <Tag bordered={false} color="red" style={{ marginInlineEnd: 0 }}>
                {c.mistakes.length} open mistake{c.mistakes.length === 1 ? '' : 's'}
              </Tag>
            )}
          </div>
        </button>
        {people ? (
          <div className="co-story"><FamilySign family={STORY} shown={c.families?.story} needed={c.openFamilies?.includes('story')} /> Your story</div>
        ) : FAMILIES.map((f) => (
          <div key={f.key} className="co-cell">
            <FamilySign family={f} shown={c.families?.[f.key]} needed={c.openFamilies?.includes(f.key)} />
            <small>{f.label}</small>
          </div>
        ))}
        <div className="co-due">{c.due ? <><span className="co-muted">Review</span> {whenDue(c.due)}</> : <span className="co-muted">–</span>}</div>
        <div className="co-cell-go"><Button size="small" onClick={onPractise}>Practise this</Button></div>
      </div>
      {open && <Details concept={c} />}
    </div>
  );
};

export const SkillMapPage: React.FC = () => {
  const navigate = useNavigate();
  const me = useCandidateId();
  const memory = useFeature('memory');
  const planned = useFeature('pre_buddy');
  // The job of the running plan, else the last interview's.
  const prep = useQuery(['coach', me, 'prep'], prepApi.get, { enabled: planned === true, retry: false });
  const [picked, setPicked] = useState<{ role?: string; level?: Level }>({});
  const [last] = useState(lastSetup);
  const [show, setShow] = useState<Show>('job');
  const aim = prep.data?.plan?.aim;
  const role = picked.role ?? aim?.role ?? last.role;
  const level = picked.level ?? aim?.level ?? last.level;

  const options = useQuery(['blueprint-options'], blueprintApi.options, { staleTime: 5 * 60_000 });
  const map = useQuery(['coach', me, 'skills', role, level], () => coachApi.skills(role, level), {
    enabled: memory !== false && !(planned === true && prep.isLoading), keepPreviousData: true,
  });

  if (memory === false) return <Empty description="Memory is switched off, so there is no skill map." />;

  const visible = { job: (c: SkillConcept) => c.must, started, all: () => true }[show];
  const areas = (map.data?.areas ?? [])
    .map((a) => ({ ...a, concepts: (a.concepts ?? []).filter(visible) }))
    .filter((a) => a.concepts.length);
  const job = map.data?.job;

  return (
    <div className="co-page">
      <div className="co-head">
        <div>
          <Title level={3}>Skill map</Title>
          <Text type="secondary">Only what you were really asked. Pick a topic to see more.</Text>
        </div>
        <Link to="/memory">What Buddy remembers</Link>
      </div>

      <div className="co-between">
        <div className="co-row">
          <Select aria-label="Job" value={role} style={{ width: 220 }} showSearch optionFilterProp="label"
            options={options.data?.roles.map((r) => ({ value: r.key, label: r.label })) ?? [{ value: role, label: role.replace(/_/g, ' ') }]}
            onChange={(value) => setPicked({ ...picked, role: value })} />
          <Segmented value={level} options={LEVELS} onChange={(value) => setPicked({ ...picked, level: value as Level })} />
        </div>
        <Segmented value={show} onChange={(value) => setShow(value as Show)} options={[
          { value: 'job', label: 'For this job' }, { value: 'started', label: 'Started' }, { value: 'all', label: 'All' },
        ]} />
      </div>

      {map.error ? <Trouble error={map.error} onRetry={() => void map.refetch()} /> : null}
      {!map.data && !map.error && <Skeleton active paragraph={{ rows: 8 }} />}

      {map.data && (
        <>
          {map.data.advice && <div className="co-advice">{map.data.advice}</div>}
          {job && job.must > 0 && (
            <div>
              <div className="co-between">
                <Text strong>Job-ready: {job.jobReady} of {job.must} must-haves</Text>
                <Text type="secondary">{job.solid} solid</Text>
              </div>
              <Progress percent={Math.round((100 * job.jobReady) / job.must)} showInfo={false} size="small" />
            </div>
          )}
          <Legend />
          {!areas.length && (
            <Card>
              <Empty description={show === 'started' ? 'Nothing here yet. Your first interview fills this map.' : 'No topics to show.'}>
                {show === 'started' && <Button type="primary" onClick={() => navigate('/mock-interview')}>Start an interview</Button>}
              </Empty>
            </Card>
          )}
          {areas.length > 0 && (
            <Collapse key={show} defaultActiveKey={show === 'all' ? [] : areas.map((a) => a.id)} items={areas.map((a) => ({
              key: a.id,
              label: (
                <div className="co-between">
                  <b>{a.label}</b>
                  <Trend area={a} />
                </div>
              ),
              children: (
                <div>
                  {a.id !== PEOPLE && (
                    <div className="co-map-line co-map-head" aria-hidden>
                      <span />
                      {FAMILIES.map((f) => <span key={f.key}>{f.label}</span>)}
                      <span>Next review</span>
                      <span />
                    </div>
                  )}
                  {a.concepts.map((c) => (
                    <ConceptRow key={c.id} concept={c} people={a.id === PEOPLE}
                      onPractise={() => openStart(navigate, practiseSetup(c, a.id === PEOPLE, { role, level }))} />
                  ))}
                </div>
              ),
            }))} />
          )}
        </>
      )}
    </div>
  );
};

export default SkillMapPage;
