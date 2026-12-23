/**
 * Group challenges by role family for pickers (local addition). The group is
 * read from the challenge name, first match wins, so a new challenge lands in
 * the right group without any setup ("HR Operations Analyst" is HR, not Analyst).
 */
export interface ChallengeLike {
  challengeId: number;
  challengeName: string;
}

const RULES: Array<[group: string, pattern: RegExp]> = [
  ['Quant', /\bquant/i],
  ['HR and people', /\bHR\b|people|talent|recruit|learning and development/i],
  ['Data science', /data scientist/i],
  ['Analyst', /analyst/i],
  ['Product', /product manager/i],
  ['Consulting', /consultant/i],
  ['AI data and evaluation', /annotation|instruction data|llm response|preference data|data reviewer|data trainer/i],
  ['AI and ML engineering', /\bML\b|\bAI\b.*engineer|applied ai|frontier engineer|inference/i],
  ['Science', /chemist|physicist|mathematician|materials|scientist/i],
  ['Software engineering', /engineer|developer/i],
];
export const ROLE_GROUP_ORDER = [...RULES.map(([g]) => g), 'Demos and tests'];

/** "Buddy Interview — Growth Data Analyst" → "Growth Data Analyst". */
export function shortChallengeName(name: string): string {
  return name.replace(/^Buddy (Interview|Tech)\s*[—-]\s*/i, '').trim() || name;
}

export function roleGroupOf(name: string): string {
  const short = shortChallengeName(name);
  if (/\b(demo|test|check)\b/i.test(short)) return 'Demos and tests';
  return RULES.find(([, re]) => re.test(short))?.[0] ?? 'Demos and tests';
}

/** antd Select options grouped by role; each label keeps the role words, so typing still finds it. */
export function groupedChallengeOptions(challenges: ChallengeLike[]) {
  const groups = new Map<string, ChallengeLike[]>();
  for (const c of challenges) {
    const g = roleGroupOf(c.challengeName);
    groups.set(g, [...(groups.get(g) ?? []), c]);
  }
  return ROLE_GROUP_ORDER.filter((g) => groups.has(g)).map((g) => {
    const items = groups.get(g)!.sort((a, b) => shortChallengeName(a.challengeName).localeCompare(shortChallengeName(b.challengeName)));
    return {
      label: `${g} (${items.length})`,
      title: g,
      options: items.map((c) => ({
        value: c.challengeId,
        label: `${shortChallengeName(c.challengeName)}${/^Buddy Tech/i.test(c.challengeName) ? ' · coding' : ''}  #${c.challengeId}`,
      })),
    };
  });
}
