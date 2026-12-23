import React from 'react';
import { Tooltip } from 'antd';
import { CheckCircleFilled, ClockCircleFilled, MinusCircleOutlined } from '@ant-design/icons';
import type { Cheatsheet, Difficulty, Status, StudyList } from './types';
import './practice.css';

export const DifficultyPill: React.FC<{ value: Difficulty }> = ({ value }) => (
  <span className={`pr-pill pr-${value.toLowerCase()}`}>{value}</span>
);

export const StatusIcon: React.FC<{ status: Status }> = ({ status }) => {
  if (status === 'solved') {
    return (
      <Tooltip title="Solved">
        <CheckCircleFilled className="pr-status pr-status-solved" />
      </Tooltip>
    );
  }
  if (status === 'attempted') {
    return (
      <Tooltip title="Attempted">
        <ClockCircleFilled className="pr-status pr-status-attempted" />
      </Tooltip>
    );
  }
  return (
    <Tooltip title="Not started">
      <MinusCircleOutlined className="pr-status pr-status-todo" />
    </Tooltip>
  );
};

const LIST_INFO: Record<StudyList, string> = {
  'Blind 75': 'One of the Blind 75, the classic short list of interview questions',
  'Blind 150': 'One of the Blind 150 (also called NeetCode 150), which includes all of Blind 75',
};

export const ListTags: React.FC<{ lists?: StudyList[] }> = ({ lists }) => (
  <>
    {lists?.map((l) => (
      <Tooltip key={l} title={LIST_INFO[l]}>
        <span className={`pr-tag pr-list-tag${l === 'Blind 75' ? ' pr-list-75' : ''}`}>{l}</span>
      </Tooltip>
    ))}
  </>
);

/** Company logos are not bundled: show up to `max` names as small chips plus a +N. */
export const CompanyChips: React.FC<{ companies: string[]; max?: number }> = ({ companies, max = 3 }) => {
  const shown = companies.slice(0, max);
  const rest = companies.slice(max);
  return (
    <span className="pr-companies">
      {shown.map((c) => (
        <span key={c} className="pr-company">{c}</span>
      ))}
      {rest.length > 0 && (
        <Tooltip title={rest.join(', ')}>
          <span className="pr-company pr-company-more">+{rest.length}</span>
        </Tooltip>
      )}
    </span>
  );
};

/** SVG progress ring. `value` is 0..1. */
export const ProgressRing: React.FC<{
  value: number;
  size?: number;
  stroke?: number;
  color?: string;
  children?: React.ReactNode;
}> = ({ value, size = 132, stroke = 12, color = '#3b5bdb', children }) => {
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const v = Math.max(0, Math.min(1, value));
  return (
    <div className="pr-ring" style={{ width: size, height: size }}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={`${Math.round(v * 100)} percent complete`}>
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--pr-track)" strokeWidth={stroke} />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke={color}
          strokeWidth={stroke}
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={c * (1 - v)}
          transform={`rotate(-90 ${size / 2} ${size / 2})`}
          style={{ transition: 'stroke-dashoffset .6s ease' }}
        />
      </svg>
      <div className="pr-ring-center">{children}</div>
    </div>
  );
};

export const Bar: React.FC<{ value: number; total: number; color: string }> = ({ value, total, color }) => (
  <div className="pr-bar">
    <div className="pr-bar-fill" style={{ width: `${total ? (value / total) * 100 : 0}%`, background: color }} />
  </div>
);

/** The topic guide: used on the topic page and in the in-question drawer. */
export const CheatsheetView: React.FC<{ sheet: Cheatsheet; color: string }> = ({ sheet, color }) => (
  <div className="pr-sheet" style={{ ['--pr-accent' as string]: color }}>
    <p className="pr-sheet-summary">{sheet.summary}</p>

    <section className="pr-sheet-block">
      <h3>When to use this topic</h3>
      <ul className="pr-list">
        {sheet.recognise.map((x) => (
          <li key={x}>{x}</li>
        ))}
      </ul>
    </section>

    <section className="pr-sheet-block">
      <h3>Approaches and templates</h3>
      <div className="pr-pattern-grid">
        {sheet.patterns.map((p) => (
          <div key={p.name} className="pr-pattern">
            <div className="pr-pattern-name">{p.name}</div>
            <div className="pr-pattern-idea">{p.idea}</div>
            {p.code && <pre className="pr-code">{p.code}</pre>}
          </div>
        ))}
      </div>
    </section>

    <section className="pr-sheet-block">
      <h3>Methods worth knowing</h3>
      <div className="pr-table">
        {sheet.methods.map(([call, what]) => (
          <div key={call} className="pr-table-row">
            <code>{call}</code>
            <span>{what}</span>
          </div>
        ))}
      </div>
    </section>

    <section className="pr-sheet-block">
      <h3>Complexity cheat table</h3>
      <div className="pr-table">
        {sheet.complexity.map(([op, cost]) => (
          <div key={op} className="pr-table-row">
            <span>{op}</span>
            <code>{cost}</code>
          </div>
        ))}
      </div>
    </section>

    <section className="pr-sheet-block">
      <h3>Common pitfalls</h3>
      <ul className="pr-list pr-list-warn">
        {sheet.pitfalls.map((x) => (
          <li key={x}>{x}</li>
        ))}
      </ul>
    </section>

    <section className="pr-sheet-block">
      <h3>Suggested order</h3>
      <ol className="pr-steps">
        {sheet.roadmap.map((x) => (
          <li key={x}>{x}</li>
        ))}
      </ol>
    </section>
  </div>
);
