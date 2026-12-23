/** Small diagrams for the walkthroughs. The data comes from tools/practice_guides/build.py. */
import React from 'react';
import './diagram.css';

export type Diagram = { cap?: string } & (
  | { k: 'array' | 'list'; cells: string[]; hi?: number[]; alt?: number[]; ptr?: [string, number][]; cycle?: number }
  | { k: 'grid'; cells: string[][]; hi?: number[][]; alt?: number[][]; rows?: string[]; cols?: string[] }
  | { k: 'bars'; cells: number[]; hi?: number[]; alt?: number[]; water?: number[]; box?: number[]; base?: number }
  | { k: 'intervals'; items: [number, number, string, boolean][]; plain?: number }
  | { k: 'stack'; frames: [string, string[]][] }
  | { k: 'flow'; steps: string[] }
  | {
      k: 'graph';
      w: number;
      h: number;
      nodes: { x: number; y: number; w: number; t: string; hi?: boolean }[];
      /** From, to, and for graphs: arrow (1) or plain line (0), label. */
      edges: [number, number, number?, string?][];
    }
);

type Of<K extends Diagram['k']> = Extract<Diagram, { k: K }>;

const mark = (hit?: boolean, alt?: boolean) => (hit ? ' is-hi' : alt ? ' is-alt' : '');

const Cells: React.FC<{ d: Of<'array' | 'list'> }> = ({ d }) => (
  <div className="gd-row">
    {d.cells.map((c, i) => {
      const names = (d.ptr ?? []).filter(([, at]) => at === i).map(([n]) => n);
      return (
        <React.Fragment key={i}>
          {d.k === 'list' && i > 0 && <span className="gd-arrow">→</span>}
          <div className="gd-cell-col">
            {d.ptr && <span className="gd-ptr">{names.length ? <>{names.join(', ')}<br />↓</> : null}</span>}
            <span className={`gd-cell${mark(d.hi?.includes(i), d.alt?.includes(i))}`}>{c}</span>
            {d.k === 'array' && <span className="gd-index">{i}</span>}
          </div>
        </React.Fragment>
      );
    })}
    {d.cycle != null && <span className="gd-arrow">↩ back to {d.cells[d.cycle]}</span>}
  </div>
);

const Grid: React.FC<{ d: Of<'grid'> }> = ({ d }) => {
  const has = (list: number[][] | undefined, r: number, c: number) => !!list?.some(([a, b]) => a === r && b === c);
  return (
    <table className="gd-grid">
      {d.cols && (
        <thead>
          <tr>
            {d.rows && <th />}
            {d.cols.map((c, i) => <th key={i}>{c}</th>)}
          </tr>
        </thead>
      )}
      <tbody>
        {d.cells.map((row, r) => (
          <tr key={r}>
            {d.rows && <th>{d.rows[r]}</th>}
            {row.map((v, c) => (
              <td key={c}><span className={`gd-cell${mark(has(d.hi, r, c), has(d.alt, r, c))}`}>{v}</span></td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
};

const Bars: React.FC<{ d: Of<'bars'> }> = ({ d }) => {
  const base = d.base ?? 0;
  const unit = 96 / Math.max(1, ...d.cells.map((v) => v - base));
  const [from, to, height] = d.box ?? [1, 0, 0];
  return (
    <div className="gd-bars">
      {d.cells.map((v, i) => (
        <div key={i} className="gd-bar-col">
          <div className="gd-bar-area">
            {!!d.water?.[i] && <div className="gd-water" style={{ height: d.water[i] * unit }} />}
            <div className={`gd-bar${mark(d.hi?.includes(i), d.alt?.includes(i))}`} style={{ height: (v - base) * unit }} />
            {i >= from && i <= to && <div className="gd-box" style={{ height: height * unit }} />}
          </div>
          <span>{v}</span>
        </div>
      ))}
    </div>
  );
};

const Intervals: React.FC<{ d: Of<'intervals'> }> = ({ d }) => {
  const min = Math.min(...d.items.map((x) => x[0]));
  const span = Math.max(1, Math.max(...d.items.map((x) => x[1])) - min);
  return (
    <div className="gd-intervals">
      {d.items.map(([a, b, label, hi], i) => (
        <React.Fragment key={i}>
          <span>{d.plain || label === `${a}–${b}` ? label : `${label} (${a}–${b})`}</span>
          <div className="gd-track">
            <div className={`gd-span${mark(hi)}`} style={{ left: `${((a - min) / span) * 100}%`, width: `${((b - a) / span) * 100}%` }} />
          </div>
        </React.Fragment>
      ))}
    </div>
  );
};

const Stacks: React.FC<{ d: Of<'stack'> }> = ({ d }) => (
  <div className="gd-row gd-stacks">
    {d.frames.map(([label, items], i) => (
      <div key={i} className="gd-stack">
        <div className="gd-stack-box">
          {items.length === 0 && <span className="gd-index">empty</span>}
          {[...items].reverse().map((x, j) => (
            <span key={j} className={`gd-cell${mark(j === 0)}`}>{x}</span>
          ))}
        </div>
        <span className="gd-stack-label">{label}</span>
      </div>
    ))}
  </div>
);

const Flow: React.FC<{ d: Of<'flow'> }> = ({ d }) => (
  <div className="gd-row gd-flow">
    {d.steps.map((s, i) => (
      <React.Fragment key={i}>
        {i > 0 && <span className="gd-arrow">→</span>}
        <span className="gd-step">{s}</span>
      </React.Fragment>
    ))}
  </div>
);

const H = 28;

const Graph: React.FC<{ d: Of<'graph'> }> = ({ d }) => {
  const id = React.useId();
  /** Where the line from the centre of `n` towards (x, y) leaves its box. */
  const border = (n: { x: number; y: number; w: number }, x: number, y: number) => {
    const dx = x - n.x;
    const dy = y - n.y;
    const s = Math.min(dx ? n.w / 2 / Math.abs(dx) : Infinity, dy ? H / 2 / Math.abs(dy) : Infinity);
    return [n.x + dx * s, n.y + dy * s];
  };
  const both = (a: number, b: number) => d.edges.some(([x, y]) => x === b && y === a);
  return (
    <svg width={d.w} height={d.h} viewBox={`0 0 ${d.w} ${d.h}`} className="gd-svg" role="img" aria-label={d.cap || 'Diagram'}>
      <defs>
        <marker id={id} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
          <path d="M0 0L8 4L0 8z" />
        </marker>
      </defs>
      {d.edges.map(([a, b, arrow, label], i) => {
        const p = d.nodes[a];
        const q = d.nodes[b];
        const len = Math.hypot(q.x - p.x, q.y - p.y) || 1;
        // Two edges between the same nodes are bent apart.
        const bend = arrow && both(a, b) ? 16 : 0;
        const mx = (p.x + q.x) / 2 - ((q.y - p.y) / len) * bend;
        const my = (p.y + q.y) / 2 + ((q.x - p.x) / len) * bend;
        const [x1, y1] = border(p, mx, my);
        const [x2, y2] = border(q, mx, my);
        return (
          <g key={i}>
            <path d={`M${x1} ${y1}Q${mx} ${my} ${x2} ${y2}`} className="gd-edge" markerEnd={arrow ? `url(#${id})` : undefined} />
            {label && <text x={mx} y={my} className="gd-edge-label">{label}</text>}
          </g>
        );
      })}
      {d.nodes.map((n, i) => (
        <g key={i} className={`gd-node${mark(n.hi)}`}>
          <rect x={n.x - n.w / 2} y={n.y - H / 2} width={n.w} height={H} rx={H / 2} />
          <text x={n.x} y={n.y}>{n.t}</text>
        </g>
      ))}
    </svg>
  );
};

export const GuideDiagram: React.FC<{ d: Diagram }> = ({ d }) => (
  <figure className="gd">
    <div className="gd-scroll">
      {(d.k === 'array' || d.k === 'list') && <Cells d={d} />}
      {d.k === 'grid' && <Grid d={d} />}
      {d.k === 'bars' && <Bars d={d} />}
      {d.k === 'intervals' && <Intervals d={d} />}
      {d.k === 'stack' && <Stacks d={d} />}
      {d.k === 'flow' && <Flow d={d} />}
      {d.k === 'graph' && <Graph d={d} />}
    </div>
    {d.cap && <figcaption>{d.cap}</figcaption>}
  </figure>
);
