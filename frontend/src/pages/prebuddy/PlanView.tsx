/** The calendar of a plan, week by week. Also the preview while the setup is filled in. */
import React, { useMemo, useState } from 'react';
import { Modal, Tag, Typography } from 'antd';
import dayjs from 'dayjs';
import type { DayKind, PrepDay, PrepPlan } from '@/api/coach';

const { Text } = Typography;

const KINDS: Record<DayKind, string> = {
  normal: '', gaps: 'Find the gaps', checkpoint: 'Checkpoint', rehearsal: 'Rehearsal', light: 'Light day', off: 'Free',
};
/** Where a company's rounds come from. */
const LABELS: Record<string, { label: string; color?: string }> = {
  official: { label: 'Official', color: 'green' },
  reports: { label: 'From candidate reports', color: 'blue' },
  estimate: { label: 'Estimate' },
  yours: { label: 'Your list' },
};
const STATUS: Record<string, string> = { done: 'Done', missed: 'Missed', moved: 'Moved', skipped: 'Skipped' };
/** The kind says it already when the theme has the same words. */
const theme = (day: PrepDay) => (day.kind !== 'off' && day.theme && !day.theme.startsWith(KINDS[day.kind] || '\n') ? day.theme : '');

interface Week { key: string; cells: (PrepDay | null)[]; theme: string }

/** Rows from Monday to Sunday. The theme of a week is the one most of its days have. */
function toWeeks(days: PrepDay[]): Week[] {
  const weeks = new Map<string, Week>();
  for (const day of days) {
    const date = dayjs(day.date);
    const column = (date.day() + 6) % 7;
    const key = date.subtract(column, 'day').format('YYYY-MM-DD');
    if (!weeks.has(key)) weeks.set(key, { key, cells: Array(7).fill(null), theme: '' });
    weeks.get(key).cells[column] = day;
  }
  for (const week of weeks.values()) {
    const count = new Map<string, number>();
    week.cells.forEach((d) => { if (d?.kind === 'normal' && d.theme) count.set(d.theme, (count.get(d.theme) ?? 0) + 1); });
    week.theme = [...count].sort((a, b) => b[1] - a[1])[0]?.[0] ?? '';
  }
  return [...weeks.values()].sort((a, b) => a.key.localeCompare(b.key));
}

export const PlanView: React.FC<{ plan: PrepPlan }> = ({ plan }) => {
  const [open, setOpen] = useState<PrepDay>();
  const weeks = useMemo(() => toWeeks(plan.days ?? []), [plan.days]);
  const today = dayjs().format('YYYY-MM-DD');
  const missing = plan.notEnoughTimeFor ?? [];
  const rounds = plan.rounds ?? [];

  return (
    <div style={{ display: 'grid', gap: 16 }}>
      {rounds.length > 0 && (
        <div className="co-row">
          <b>Rounds</b>
          {rounds.map((r) => (
            <span key={r.name}>{r.name} <Tag bordered={false} color={LABELS[r.label]?.color}>{LABELS[r.label]?.label ?? r.label}</Tag></span>
          ))}
        </div>
      )}
      {weeks.map((week, i) => (
        <section key={week.key}>
          <div style={{ marginBottom: 6 }}><b>Week {i + 1}</b>{week.theme && <Text type="secondary"> · {week.theme}</Text>}</div>
          <div className="co-week">
            {week.cells.map((day, column) => (day ? (
              <button key={day.date} type="button" onClick={() => setOpen(day)}
                className={`co-day co-day-${day.kind}${day.date === today ? ' co-day-today' : ''}${day.date < today ? ' co-day-past' : ''}`}>
                <b>{dayjs(day.date).format('ddd D')}</b>
                {KINDS[day.kind] && <div>{KINDS[day.kind]}</div>}
                {theme(day) && theme(day) !== week.theme && <div>{theme(day)}</div>}
                {day.kind !== 'off' && day.minutes > 0 && <div className="co-muted">{day.minutes} min</div>}
              </button>
            ) : <span key={column} className="co-day co-day-none" />))}
          </div>
        </section>
      ))}
      {missing.length > 0 && (
        <div>
          <b>Not enough time for</b>
          <ul style={{ margin: '4px 0 0', paddingLeft: 18 }}>
            {missing.map((m) => <li key={m.concept}>{m.label}{m.why && <Text type="secondary">: {m.why}</Text>}</li>)}
          </ul>
        </div>
      )}
      <Modal open={Boolean(open)} footer={null} onCancel={() => setOpen(undefined)}
        title={open && `${dayjs(open.date).format('dddd D MMMM')}${KINDS[open.kind] ? ` · ${KINDS[open.kind]}` : ''}`}>
        {open && theme(open) && <Text type="secondary">{theme(open)}</Text>}
        {open?.tasks?.length ? open.tasks.map((t) => (
          <div key={t.id} className="co-item">
            <div>
              <div>{t.title} {STATUS[t.status] && <Tag bordered={false}>{STATUS[t.status]}</Tag>}</div>
              {t.reason && <Text type="secondary" style={{ fontSize: 13 }}>{t.reason}</Text>}
            </div>
            <Text type="secondary" style={{ whiteSpace: 'nowrap' }}>{t.minutes} min</Text>
          </div>
        )) : <p>{open?.kind === 'off' ? 'A free day. Rest is part of the plan.' : 'Nothing planned.'}</p>}
      </Modal>
    </div>
  );
};
