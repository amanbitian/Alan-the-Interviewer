// Parity shim for server/services/alan/brain/scoring/LocationV2.ts.
//
// LocationV2 reads the clock: `utcOffsetHours(tz, when = new Date())`, and
// every function above it (tolerance checks, the zone → country guess, the
// classifier) calls it with the default. Arguments cross the bridge as JSON,
// so a `Date` cannot be passed, and "now" cannot be pinned from Python. This
// shim does both:
//
//   __shim.utcOffsetHoursAt(tz, epochMs)   utcOffsetHours(tz, new Date(epochMs))
//   __shim.at(epochMs, name, args)         M[name](...args) with `new Date()`
//                                          and `Date.now()` pinned to epochMs
//   __shim.resolvedZone(tz)                Intl's canonical id for a zone name,
//                                          null where Intl throws its RangeError
//   __shim.supportedZones()                Intl.supportedValuesOf('timeZone')

export function makeHelpers(M: Record<string, any>) {
  const RealDate = Date;

  function withClock<T>(epochMs: number, fn: () => T): T {
    class PinnedDate extends RealDate {
      constructor(...args: any[]) {
        if (args.length === 0) super(epochMs);
        else super(...(args as [any]));
      }

      static now(): number {
        return epochMs;
      }
    }
    (globalThis as any).Date = PinnedDate;
    try {
      return fn();
    } finally {
      (globalThis as any).Date = RealDate;
    }
  }

  return {
    utcOffsetHoursAt(tz: any, epochMs: number): number | null {
      return M.utcOffsetHours(tz, new RealDate(epochMs));
    },
    at(epochMs: number, name: string, args: any[]): any {
      return withClock(epochMs, () => M[name](...args));
    },
    supportedZones(): string[] {
      return (Intl as any).supportedValuesOf('timeZone');
    },
    resolvedZone(tz: any): string | null {
      try {
        return new Intl.DateTimeFormat('en-US', { timeZone: tz }).resolvedOptions().timeZone;
      } catch {
        return null;
      }
    },
  };
}
