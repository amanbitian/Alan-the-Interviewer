// Parity shim: read exported constants and call exported functions while also
// returning the (possibly mutated) arguments. Bound to the target module's
// namespace by the bundle entry; fn paths "__shim.value" / "__shim.call".

function plain(v: any): any {
  if (v instanceof Set) return { __set__: [...v].map(plain) };
  if (v instanceof Map) return Object.fromEntries([...v.entries()].map(([k, x]) => [k, plain(x)]));
  if (typeof v === 'function') return '__function__';
  if (Array.isArray(v)) return v.map(plain);
  if (v && typeof v === 'object') {
    if (typeof v._def === 'object' && typeof v.safeParse === 'function') return '__zod__';
    return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, plain(x)]));
  }
  return v;
}

export function makeHelpers(M: Record<string, any>) {
  return {
    names(): string[] {
      return Object.keys(M).filter((k) => k !== '__shim');
    },
    value(name: string): any {
      return plain(M[name]);
    },
    call(name: string, args: any[]): any {
      try {
        const r = M[name](...args);
        return { result: r === undefined ? null : r, args };
      } catch (e: any) {
        return { error: String((e && e.message) || e), args };
      }
    },
  };
}
