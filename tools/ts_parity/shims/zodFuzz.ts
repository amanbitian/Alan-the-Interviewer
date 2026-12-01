// Parity shim: generate fuzz inputs for a zod schema by introspecting its
// definition, and run Schema.safeParse over a batch. Used by
// backend/tests/parity/test_parity_zod_schemas.py via ts_bridge (shim=...).
//
// makeHelpers(M) is bound to the target module's namespace by the bundle entry,
// so fn paths are "__shim.cases" / "__shim.parse".

type AnyZ = any;

function mulberry32(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const ODD_STRINGS = [
  '', ' ', '  x  ', 'abc', 'Hello World', 'yes', 'no', 'true', 'false', 'TRUE', '1', '0', '3', '2.5', '-1',
  '7abc', 'null', 'N/A', 'none', 'NONE', 'unknown', 'us', 'US', ' gb ', 'IND', 'u', ' pass ',
  '﻿PASS', 'x ', '\u0085y', '\u001cz', 'emoji 😀', 'İstanbul', 'ß', 'snake_case', 'camelCase',
  'employment0', 'employmentSkim3', 'employment', 'Excel', 'Power BI', 'SQL', 'opening', 'closing',
];

export function makeHelpers(M: Record<string, AnyZ>) {
  function typeName(s: AnyZ): string {
    return s?._def?.typeName ?? '';
  }

  // Collect every enum / literal string reachable, used as a string dictionary.
  function collectStrings(s: AnyZ, out: Set<string>, seen: Set<AnyZ>) {
    if (!s || typeof s !== 'object' || seen.has(s)) return;
    seen.add(s);
    const d = s._def ?? {};
    switch (typeName(s)) {
      case 'ZodEnum': d.values.forEach((v: string) => out.add(v)); break;
      case 'ZodNativeEnum': Object.values(d.values).forEach((v: any) => typeof v === 'string' && out.add(v)); break;
      case 'ZodLiteral': if (typeof d.value === 'string') out.add(d.value); break;
      case 'ZodObject': Object.entries(s.shape).forEach(([k, v]) => { out.add(k); collectStrings(v, out, seen); }); break;
      default:
        for (const key of ['innerType', 'schema', 'type', 'valueType', 'keyType', 'left', 'right', 'in', 'out'])
          if (d[key]) collectStrings(d[key], out, seen);
        if (Array.isArray(d.options)) d.options.forEach((o: AnyZ) => collectStrings(o, out, seen));
        if (d.options instanceof Map) [...d.options.values()].forEach((o: AnyZ) => collectStrings(o, out, seen));
        if (Array.isArray(d.items)) d.items.forEach((o: AnyZ) => collectStrings(o, out, seen));
        if (typeName(s) === 'ZodLazy') collectStrings(d.getter(), out, seen);
    }
  }

  function variants(str: string, rnd: () => number): string {
    const r = rnd();
    if (r < 0.15) return str.toUpperCase();
    if (r < 0.3) return str.toLowerCase();
    if (r < 0.4) return '  ' + str + ' ';
    if (r < 0.48) return str.replace(/([a-z])([A-Z])/g, '$1_$2').toLowerCase();
    if (r < 0.54) return str.replace(/_/g, ' ');
    if (r < 0.58) return str.replace(/[_\s]+/g, '-');
    if (r < 0.62) return str.charAt(0).toUpperCase() + str.slice(1).toLowerCase();
    return str;
  }

  function gen(s: AnyZ, rnd: () => number, dict: string[], depth: number): any {
    const d = s?._def ?? {};
    const pick = <T>(a: T[]): T => a[Math.floor(rnd() * a.length)];
    switch (typeName(s)) {
      case 'ZodString': {
        const checks = d.checks || [];
        const rx = checks.find((c: any) => c.kind === 'regex');
        if (rx && rnd() < 0.6) {
          const src = String(rx.regex.source);
          if (/employmentSkim/.test(src)) return 'employmentSkim' + Math.floor(rnd() * 4);
          if (/employment/.test(src)) return 'employment' + Math.floor(rnd() * 4);
        }
        const min = checks.find((c: any) => c.kind === 'min');
        const max = checks.find((c: any) => c.kind === 'max');
        let v: string;
        const r = rnd();
        if (r < 0.35) v = pick(dict);
        else if (r < 0.7) v = pick(ODD_STRINGS);
        else v = Array.from({ length: Math.floor(rnd() * 12) + 1 }, () => pick(['a', 'b', ' ', 'Z', '9', '.', 'é'])).join('');
        if (max && rnd() < 0.3) v = 'x'.repeat(max.value + (rnd() < 0.5 ? 0 : 1));
        if (min && rnd() < 0.2) v = 'y'.repeat(Math.max(0, min.value - 1));
        return rnd() < 0.15 ? variants(v, rnd) : v;
      }
      case 'ZodNumber': {
        const checks = d.checks || [];
        const isInt = checks.some((c: any) => c.kind === 'int');
        const min = checks.find((c: any) => c.kind === 'min');
        const max = checks.find((c: any) => c.kind === 'max');
        const lo = min ? min.value : -5;
        const hi = max ? max.value : 100;
        const r = rnd();
        if (r < 0.1) return lo;
        if (r < 0.2) return hi;
        if (r < 0.25) return lo - 1;
        if (r < 0.3) return hi + (isInt ? 1 : 0.5);
        if (r < 0.35) return 0;
        const v = lo + rnd() * (hi - lo);
        return isInt || rnd() < 0.4 ? Math.round(v) : Math.round(v * 1000) / 1000;
      }
      case 'ZodBoolean': return rnd() < 0.5;
      case 'ZodEnum': return pick(d.values);
      case 'ZodNativeEnum': return pick(Object.values(d.values));
      case 'ZodLiteral': return d.value;
      case 'ZodNull': return null;
      case 'ZodAny': case 'ZodUnknown':
        return pick([null, 1, 'x', true, [], {}, { a: 1 }, [1, 'b']]);
      case 'ZodOptional':
        return rnd() < 0.2 ? undefined : gen(d.innerType, rnd, dict, depth);
      case 'ZodNullable':
        return rnd() < 0.2 ? null : gen(d.innerType, rnd, dict, depth);
      case 'ZodDefault':
        return rnd() < 0.3 ? undefined : gen(d.innerType, rnd, dict, depth);
      case 'ZodCatch':
        return rnd() < 0.1 ? pick(ODD_STRINGS) : gen(d.innerType, rnd, dict, depth);
      case 'ZodEffects':
        return gen(d.schema, rnd, dict, depth);
      case 'ZodBranded': return gen(d.type, rnd, dict, depth);
      case 'ZodPipeline': return gen(d.in, rnd, dict, depth);
      case 'ZodLazy': return depth > 3 ? null : gen(d.getter(), rnd, dict, depth + 1);
      case 'ZodArray': {
        if (depth > 4) return [];
        const n = Math.floor(rnd() * (depth > 2 ? 2 : 4));
        const minL = d.minLength?.value ?? 0;
        return Array.from({ length: Math.max(n, minL) }, () => gen(d.type, rnd, dict, depth + 1)).filter((x) => x !== undefined);
      }
      case 'ZodTuple': return d.items.map((i: AnyZ) => gen(i, rnd, dict, depth + 1));
      case 'ZodUnion': return gen(pick(d.options), rnd, dict, depth);
      case 'ZodDiscriminatedUnion': return gen(pick(d.options), rnd, dict, depth);
      case 'ZodRecord': {
        const out: Record<string, any> = {};
        const n = Math.floor(rnd() * 4);
        for (let i = 0; i < n; i++) {
          const k = gen(d.keyType, rnd, dict, depth + 1);
          const v = gen(d.valueType, rnd, dict, depth + 1);
          if (typeof k === 'string' && v !== undefined) out[k] = v;
        }
        return out;
      }
      case 'ZodObject': {
        if (depth > 5) return {};
        const out: Record<string, any> = {};
        for (const [k, v] of Object.entries(s.shape)) {
          const x = gen(v, rnd, dict, depth + 1);
          if (x !== undefined) out[k] = x;
        }
        return out;
      }
      case 'ZodIntersection':
        return { ...gen(d.left, rnd, dict, depth), ...gen(d.right, rnd, dict, depth) };
      default:
        return pick([null, 'x', 1]);
    }
  }

  function wrongValue(v: any, rnd: () => number, dict: string[]): any {
    const pick = <T>(a: T[]): T => a[Math.floor(rnd() * a.length)];
    if (typeof v === 'string') {
      const r = rnd();
      if (r < 0.35) return variants(v, rnd);
      if (r < 0.5) return pick(ODD_STRINGS);
      if (r < 0.6) return pick(dict);
      if (r < 0.7) return Number.isFinite(Number(v)) && v.trim() !== '' ? Number(v) : 5;
      if (r < 0.8) return [v];
      return pick([null, true, 0, {}, v + v]);
    }
    if (typeof v === 'number') {
      return pick([String(v), ` ${v} `, v + 0.5, -v, v * 100, null, true, '', 'abc', 1e9, -0.0001, 1, 0, 2, 3, 4, 5, 6]);
    }
    if (typeof v === 'boolean') return pick([String(v), v ? 1 : 0, 'yes', 'no', null, 'TRUE', ' false ', 'y', 'on']);
    if (Array.isArray(v)) return pick([{}, 'a, b', 'single', null, [null], [1, 'x'], v.concat(v), [' ', 'ok']]);
    if (v && typeof v === 'object') return pick([[], 'obj', null, [v], {}]);
    return pick(['', 'x', 0, [], {}, false, ...dict.slice(0, 5)]);
  }

  function mutate(value: any, rnd: () => number, dict: string[]): any {
    const v = JSON.parse(JSON.stringify(value === undefined ? null : value));
    // collect paths
    const paths: Array<Array<string | number>> = [[]];
    const walk = (x: any, p: Array<string | number>) => {
      if (Array.isArray(x)) x.forEach((y, i) => { paths.push([...p, i]); walk(y, [...p, i]); });
      else if (x && typeof x === 'object') Object.keys(x).forEach((k) => { paths.push([...p, k]); walk(x[k], [...p, k]); });
    };
    walk(v, []);
    const p = paths[Math.floor(rnd() * paths.length)];
    if (p.length === 0) {
      const r = rnd();
      if (v && typeof v === 'object' && !Array.isArray(v)) { v['__extra'] = 1; v[dict[Math.floor(rnd() * dict.length)] || 'k'] = 'extra'; return v; }
      return r < 0.5 ? wrongValue(v, rnd, dict) : v;
    }
    let parent = v;
    for (const k of p.slice(0, -1)) parent = parent[k as any];
    const last = p[p.length - 1];
    const r = rnd();
    if (r < 0.2 && !Array.isArray(parent)) delete parent[last as any];
    else if (r < 0.35) parent[last as any] = null;
    else if (r < 0.45 && parent[last as any] && typeof parent[last as any] === 'object' && !Array.isArray(parent[last as any])) parent[last as any].extraKey = 'z';
    else parent[last as any] = wrongValue(parent[last as any], rnd, dict);
    return v;
  }

  return {
    cases(schemaName: string, seed: number, nValid: number, nMutated: number): any[] {
      const s = M[schemaName];
      if (!s) throw new Error('no schema ' + schemaName);
      const set = new Set<string>();
      collectStrings(s, set, new Set());
      const dict = [...set];
      if (dict.length === 0) dict.push('x');
      const rnd = mulberry32(seed);
      const out: any[] = [];
      const valid: any[] = [];
      for (let i = 0; i < nValid; i++) {
        const g = gen(s, rnd, dict, 0);
        const x = g === undefined ? null : JSON.parse(JSON.stringify(g));
        valid.push(x);
        out.push(x);
      }
      for (let i = 0; i < nMutated; i++) {
        let x = valid[Math.floor(rnd() * valid.length)];
        const times = 1 + Math.floor(rnd() * 3);
        for (let t = 0; t < times; t++) x = mutate(x, rnd, dict);
        out.push(x);
      }
      // global edge cases
      out.push(null, {}, [], 'str', 0, true, { __extra: 1 });
      return out;
    },
    parse(schemaName: string, inputs: any[]): any[] {
      const s = M[schemaName];
      return inputs.map((x) => {
        const r = s.safeParse(x);
        return r.success ? { success: true, data: r.data === undefined ? null : r.data } : { success: false };
      });
    },
    // Run a module function on each arg list but return {ok, value} so throws compare too.
    exportedNames(): string[] { return Object.keys(M); },
  };
}
