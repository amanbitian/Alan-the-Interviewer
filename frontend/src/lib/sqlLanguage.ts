/** SQL highlighting and completion for CodeMirror, without an extra package. */
import { StreamLanguage } from '@codemirror/language';

const words = (s: string) => s.split(' ');
const KEYWORDS = words(
  'select from where group by order having limit offset join left right inner outer full cross natural on using as and or not ' +
    'in is null like between case when then else end distinct union all intersect except exists with recursive over partition ' +
    'window rows range groups unbounded preceding following current row filter asc desc nulls first last values collate ' +
    'insert into update set delete replace returning conflict do nothing create table view index trigger temp if drop alter ' +
    'add column rename to primary key foreign references unique check default begin commit rollback explain query plan'
);
const FUNCTIONS = words(
  'count sum avg min max round abs ceil floor power sqrt coalesce ifnull nullif cast greatest least ' +
    'row_number rank dense_rank ntile percent_rank cume_dist lag lead first_value last_value nth_value ' +
    'median stddev variance group_concat string_agg concat substr instr replace trim ltrim rtrim upper lower length reverse ' +
    'repeat lpad rpad split_part printf date datetime time strftime julianday datediff date_trunc year month day quarter'
);
const HIGHLIGHT = new Set([...KEYWORDS, ...FUNCTIONS]);

export const sqlLanguage = StreamLanguage.define<{ comment: boolean }>({
  name: 'sql',
  startState: () => ({ comment: false }),
  languageData: { commentTokens: { line: '--', block: { open: '/*', close: '*/' } } },
  token(stream, state) {
    if (state.comment || stream.match('/*')) {
      state.comment = !stream.match(/^.*?\*\//);
      if (state.comment) stream.skipToEnd();
      return 'comment';
    }
    if (stream.eatSpace()) return null;
    if (stream.match('--')) {
      stream.skipToEnd();
      return 'comment';
    }
    if (stream.match(/^'([^']|'')*'?/)) return 'string';
    if (stream.match(/^"[^"]*"?/)) return 'variableName';
    if (stream.match(/^\d+(\.\d+)?/)) return 'number';
    if (stream.match(/^[A-Za-z_][A-Za-z0-9_]*/)) {
      return HIGHLIGHT.has(stream.current().toLowerCase()) ? 'keyword' : 'variableName';
    }
    stream.next();
    return 'operator';
  },
});

export interface SchemaTable {
  name: string;
  columns: { name: string; type: string }[];
}

/** The part of CodeMirror's CompletionContext used here. */
interface Context {
  state: { doc: { toString(): string } };
  explicit: boolean;
  matchBefore(expr: RegExp): { from: number; text: string } | null;
}
interface Option {
  label: string;
  type: string;
  detail?: string;
}

/** Suggest tables, columns (after `alias.` only that table's) and SQL words. */
export function sqlCompletion(tables: SchemaTable[]) {
  const columnsOf = (list: SchemaTable[]): Option[] =>
    list.flatMap((t) => t.columns.map((c) => ({ label: c.name, type: 'property', detail: t.name })));
  const source = (ctx: Context) => {
    const typed = ctx.matchBefore(/[A-Za-z_][\w]*\.\w*|\w+/);
    if (!typed) return null;
    const dot = typed.text.indexOf('.');
    if (dot > 0) {
      const owner = typed.text.slice(0, dot).toLowerCase();
      const from = [...ctx.state.doc.toString().matchAll(/\b(?:from|join|,)\s+(\w+)\s+(?:as\s+)?(\w+)/gi)];
      const names = [owner, ...from.filter((m) => m[2].toLowerCase() === owner).map((m) => m[1].toLowerCase())];
      const own = tables.filter((t) => names.includes(t.name.toLowerCase()));
      return own.length ? { from: typed.from + dot + 1, options: columnsOf(own), validFor: /^\w*$/ } : null;
    }
    if (/^\d/.test(typed.text) || (typed.text.length < 2 && !ctx.explicit)) return null;
    const seen = new Set<string>();
    const lower = typed.text === typed.text.toLowerCase();
    const sqlWords: Option[] = [
      ...KEYWORDS.map((k) => ({ label: lower ? k : k.toUpperCase(), type: 'keyword' })),
      ...FUNCTIONS.map((f) => ({ label: lower ? f : f.toUpperCase(), type: 'function' })),
    ];
    const options = [...tables.map((t) => ({ label: t.name, type: 'class', detail: 'table' })), ...columnsOf(tables), ...sqlWords].filter(
      (o) => !seen.has(o.label) && seen.add(o.label)
    );
    // A finished word needs no popup, which would swallow the next Enter.
    if (!ctx.explicit && seen.has(typed.text)) return null;
    return { from: typed.from, options };
  };
  return sqlLanguage.data.of({ autocomplete: source });
}
