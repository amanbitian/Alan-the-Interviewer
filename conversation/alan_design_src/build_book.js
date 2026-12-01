const fs = require('fs');
const path = require('path');
const {
  Document, Packer, Paragraph, TextRun, HeadingLevel, Table, TableRow, TableCell, WidthType, ShadingType,
  ImageRun, AlignmentType, TableOfContents, Header, Footer, PageNumber, BorderStyle, LevelFormat, VerticalAlign,
} = require('docx');

const CH = [...require('./ch_a'), ...require('./ch_b'), ...require('./ch_c')];
const QA = require('./qa');
const OUT = process.argv[2];
const D = path.join(__dirname, 'diagrams');

// ── palette & type ────────────────────────────────────────────────────────
const NAVY = '1F3A5F', TEAL = '2A8C7A', PURPLE = '6B46B5', AMBER = 'B7791F', RED = 'B83B3B', GREY = '5F6B7A';
const FONT = 'Calibri', HFONT = 'Calibri', MONO = 'Consolas';
const W = 9746; // content width (A4, 1080 margins)

const run = (text, o = {}) => new TextRun({ text, font: o.font || FONT, size: o.size || 21, bold: o.bold, italics: o.italics, color: o.color, characterSpacing: o.spacing });
const para = (children, o = {}) => new Paragraph({ children, spacing: { after: o.after ?? 120, before: o.before ?? 0, line: o.line ?? 290 }, alignment: o.align, keepNext: o.keepNext, pageBreakBefore: o.pageBreak });
const p = (s, o = {}) => para([run(s, o)], o);
const H = (lvl, s, o = {}) => new Paragraph({
  heading: lvl === 1 ? HeadingLevel.HEADING_1 : lvl === 2 ? HeadingLevel.HEADING_2 : HeadingLevel.HEADING_3,
  outlineLevel: lvl - 1, children: [run(s, { size: lvl === 1 ? 40 : lvl === 2 ? 28 : 24, bold: true, color: lvl === 3 ? '2E4A6B' : NAVY, font: HFONT })],
  spacing: { before: lvl === 1 ? 120 : 260, after: lvl === 1 ? 120 : 110 }, keepNext: true, pageBreakBefore: o.pageBreak,
});
const bullets = (items) => items.map((s) => new Paragraph({ numbering: { reference: 'bul', level: 0 }, children: [run(s)], spacing: { after: 70, line: 280 } }));
let numRef = 0;
const numbered = (items) => { const ref = `n${numRef++}`; numCfg.push(ref); return items.map((s) => new Paragraph({ numbering: { reference: ref, level: 0 }, children: [run(s)], spacing: { after: 70, line: 280 } })); };
const numCfg = [];
const spacer = (after = 120) => new Paragraph({ children: [], spacing: { after } });

const none = { style: BorderStyle.NONE, size: 0, color: 'FFFFFF' };
function box(kind, title, lines) {
  const cfg = {
    simple: { fill: 'E7F5F1', bar: TEAL, icon: 'In simple words' },
    others: { fill: 'FFF5E1', bar: AMBER, icon: 'How other companies do it' },
    key: { fill: 'EAF1FB', bar: NAVY, icon: 'Key idea' },
    mistake: { fill: 'FCEBEB', bar: RED, icon: 'Watch out' },
    example: { fill: 'F3EEFC', bar: PURPLE, icon: 'Example' },
    check: { fill: 'F3EEFC', bar: PURPLE, icon: 'Check yourself: FAANG-style questions' },
  }[kind];
  const children = [para([run(title || cfg.icon, { bold: true, color: cfg.bar, size: 22 })], { after: 80 })];
  lines.forEach((l) => {
    if (typeof l === 'object' && l.q) {
      children.push(para([run('Q. ', { bold: true, color: cfg.bar }), run(l.q, { bold: true })], { after: 40 }));
      children.push(para([run('A. ', { bold: true, color: GREY }), run(l.a)], { after: 120 }));
    } else children.push(para([run(l)], { after: 70 }));
  });
  return [new Table({
    width: { size: W, type: WidthType.DXA }, columnWidths: [W],
    rows: [new TableRow({ children: [new TableCell({
      width: { size: W, type: WidthType.DXA }, shading: { type: ShadingType.CLEAR, color: 'auto', fill: cfg.fill },
      borders: { top: none, bottom: none, right: none, left: { style: BorderStyle.SINGLE, size: 36, color: cfg.bar } },
      margins: { top: 140, bottom: 100, left: 220, right: 200 }, children,
    })] })],
  }), spacer(160)];
}

function code(lines) {
  return [new Table({ width: { size: W, type: WidthType.DXA }, columnWidths: [W], rows: [new TableRow({ children: [new TableCell({
    width: { size: W, type: WidthType.DXA }, shading: { type: ShadingType.CLEAR, color: 'auto', fill: 'F2F4F7' },
    borders: { top: none, bottom: none, right: none, left: { style: BorderStyle.SINGLE, size: 24, color: GREY } },
    margins: { top: 100, bottom: 100, left: 200, right: 200 },
    children: lines.map((l) => para([run(l, { font: MONO, size: 18 })], { after: 20, line: 260 })),
  })] })] }), spacer(160)];
}

function table(head, rows, widths) {
  const tot = widths.reduce((a, b) => a + b, 0);
  const w = widths.map((x) => Math.floor((x * W) / tot)); w[w.length - 1] += W - w.reduce((a, b) => a + b, 0);
  const line = { style: BorderStyle.SINGLE, size: 4, color: 'D5DEE9' };
  const cell = (text, i, head, zebra) => new TableCell({
    width: { size: w[i], type: WidthType.DXA }, verticalAlign: VerticalAlign.CENTER,
    borders: { top: line, bottom: line, left: none, right: none },
    shading: head ? { type: ShadingType.CLEAR, color: 'auto', fill: NAVY } : zebra ? { type: ShadingType.CLEAR, color: 'auto', fill: 'F5F8FC' } : undefined,
    margins: { top: 70, bottom: 70, left: 110, right: 110 },
    children: String(text).split('\n').map((s) => para([run(s, { size: 18, bold: head, color: head ? 'FFFFFF' : '222222' })], { after: 20, line: 260 })),
  });
  return [new Table({ width: { size: W, type: WidthType.DXA }, columnWidths: w, rows: [
    new TableRow({ tableHeader: true, children: head.map((h, i) => cell(h, i, true)) }),
    ...rows.map((r, ri) => new TableRow({ cantSplit: true, children: r.map((c, i) => cell(c, i, false, ri % 2 === 1)) })),
  ] }), spacer(160)];
}

function img(name, cap, maxH = 760) {
  const file = path.join(D, name + '.png'); const b = fs.readFileSync(file);
  const iw = b.readUInt32BE(16), ih = b.readUInt32BE(20);
  let w = 630, h = Math.round((ih / iw) * w); if (h > maxH) { h = maxH; w = Math.round((iw / ih) * h); }
  figNo += 1;
  return [
    new Paragraph({ alignment: AlignmentType.CENTER, keepNext: true, spacing: { before: 120, after: 60 }, children: [new ImageRun({ type: 'png', data: b, transformation: { width: w, height: h } })] }),
    para([run(`Figure ${figNo}. `, { bold: true, size: 18, color: GREY }), run(cap, { italics: true, size: 18, color: GREY })], { align: AlignmentType.CENTER, after: 220 }),
  ];
}
let figNo = 0;

function blocks(list) {
  const out = [];
  for (const b of list) {
    if (b.t === 'p') out.push(p(b.s));
    else if (b.t === 'h2') out.push(H(2, b.s));
    else if (b.t === 'h3') out.push(H(3, b.s));
    else if (b.t === 'b') out.push(...bullets(b.items), spacer(60));
    else if (b.t === 'n') out.push(...numbered(b.items), spacer(60));
    else if (b.t === 'tbl') out.push(...table(b.head, b.rows, b.w));
    else if (b.t === 'img') out.push(...img(b.name, b.cap, b.maxH));
    else if (b.t === 'box') out.push(...box(b.kind, b.title, b.lines));
    else if (b.t === 'code') out.push(...code(b.lines));
  }
  return out;
}

function partPage(label, title, blurb) {
  return [
    new Paragraph({ children: [], pageBreakBefore: true, spacing: { before: 3200 } }),
    para([run(label.toUpperCase(), { size: 24, bold: true, color: TEAL, spacing: 60 })], { align: AlignmentType.CENTER, after: 160 }),
    new Paragraph({ heading: HeadingLevel.HEADING_1, outlineLevel: 0, alignment: AlignmentType.CENTER, children: [run(title, { size: 56, bold: true, color: NAVY })], spacing: { after: 240 } }),
    para([run(blurb, { size: 24, italics: true, color: GREY })], { align: AlignmentType.CENTER }),
  ];
}

// ── assemble ──────────────────────────────────────────────────────────────
const C = [];

// Cover
C.push(
  new Table({ width: { size: W, type: WidthType.DXA }, columnWidths: [W], rows: [new TableRow({ children: [new TableCell({
    width: { size: W, type: WidthType.DXA }, shading: { type: ShadingType.CLEAR, color: 'auto', fill: NAVY },
    borders: { top: none, bottom: none, left: none, right: none }, margins: { top: 900, bottom: 900, left: 600, right: 600 },
    children: [
      para([run('THE ALAN BOOK', { size: 22, bold: true, color: '9CC9BF', spacing: 80 })], { after: 200 }),
      para([run('Alan Design', { size: 80, bold: true, color: 'FFFFFF' })], { after: 160 }),
      para([run('How an AI interviewer is built, from the first resume to the final verdict', { size: 30, color: 'DCE6F2' })], { after: 400 }),
      para([run('A weekend study guide · production and local Alan · the brain · data · prompts · models · latency · integrity · voice · testing · deployment · the future tech interview round · 60+ FAANG-level questions', { size: 20, color: 'B9C9DD' })], { after: 0 }),
    ],
  })] })] }),
  spacer(600),
  para([run('Written for: ', { bold: true, color: GREY }), run('anyone who wants to understand Alan in one weekend, from a curious student to a senior engineer.', { color: GREY })], { align: AlignmentType.CENTER }),
  para([run('Owner: Aman Anand  ·  Edition 1  ·  30 October 2026', { color: GREY, size: 19 })], { align: AlignmentType.CENTER }),
  para([run('Sources: the vetting_engine code (evidence), the local Alan port, and the session record conversation_1.md', { color: GREY, size: 18, italics: true })], { align: AlignmentType.CENTER }),
);

// Contents
C.push(para([run('Contents', { size: 40, bold: true, color: NAVY })], { pageBreak: true, after: 200 }));
C.push(new TableOfContents('Contents', { hyperlink: true, headingStyleRange: '1-1', useAppliedParagraphOutlineLevel: true }));
C.push(p('If this list is empty, right-click it and choose "Update Field" (Word) or use References → Update Table.', { italics: true, color: GREY, size: 18 }));

// Introduction
C.push(H(1, 'Introduction: how to read this book', { pageBreak: true }));
C.push(p('This book explains one real system, Alan, from top to bottom. Every chapter starts with a one-sentence summary and a plain-language picture, then goes deep enough for a senior engineer. Each chapter ends with how other companies solve the same problem and a few FAANG-style questions to check yourself. The last chapter has 60 interview questions with full answers.'));
C.push(...img('c33_weekend', 'A weekend plan', 300));
C.push(...table(['When', 'Chapters', 'You will be able to…'], [
  ['Saturday morning', '1–4', 'Explain what Alan is, how hiring works, the architecture and an interview\'s life'],
  ['Saturday afternoon', '5–7', 'Explain the brain: plan, turn-by-turn decisions, scoring'],
  ['Sunday morning', '8–12', 'Explain data, prompts, models and latency'],
  ['Sunday afternoon', '13–19', 'Explain integrity, voice, testing, deployment, the tech round and the roadmap'],
  ['Sunday evening', '20', 'Answer 60 interview questions out loud'],
], [2300, 1500, 5900]));
C.push(H(2, 'The colour code in every diagram'));
C.push(...table(['Colour', 'Means'], [
  ['Purple', 'An LLM call (a model thinks)'], ['Teal', 'Deterministic code (rules, always the same answer)'], ['Amber', 'A data store'],
  ['Blue', 'The browser or a person'], ['Grey', 'An external service'], ['Green', 'A good outcome'], ['Red', 'A failure or risk'],
], [2200, 7500]));
C.push(H(2, 'The cast of characters'));
C.push(...table(['Character', 'Plays the role of'], [
  ['SessionService', 'The receptionist: creates the session, checks consent and devices'],
  ['ClaimExtraction worker', 'The researcher: reads the resume and finds checkable claims'],
  ['Chronology engine', 'The calendar checker: finds gaps and overlaps'],
  ['M1 (PlanGenerator)', 'The planner: writes questions and backup questions'],
  ['OrchestratorService', 'The stage manager: runs each turn, saves everything'],
  ['BrainOrchestrator', 'The interviewer\'s mind: decides what to say next'],
  ['M4 (ResponseEvaluator)', 'The listener: judges each answer in one fast thought'],
  ['Tone gate', 'The editor: removes rude or empty phrases'],
  ['M5 + rules', 'The judge: scores claims, locks the verdict'],
  ['Summary writer', 'The clerk: explains the verdict in words'],
  ['BrainLlmClient', 'The switchboard: places every call to a model, with backups'],
], [3200, 6500]));
C.push(H(2, 'What this book adds to the earlier notes'));
C.push(p('Earlier documents covered the architecture, flows, latency, verification and roadmap. A review against the code found brain details that were not yet explained; they are now in Chapters 5–7:'));
C.push(...bullets(['The acknowledgement planner: five shapes, target mix, connector and nod lists, caps and gaps.', 'The tone gate\'s eight rules.', 'EvalConfig: turn and follow-up limits, classification thresholds, routing bands.', 'Hold ladders: silence, wait, answer-then-wait, closing caps.', 'The 11 chronology issue types.', 'The three-tier verdict (D1–D5, the lightweight tier, the aggregate) and counter rules.', 'The fraud-signal list and the routing engine\'s order.', 'Turn-detection profiles and the role resolver.']));
C.push(...table(['Earlier document', 'Now covered in'], [
  ['conversation_1.md (session record)', 'Whole book; decision log in Appendix C'],
  ['alan-vetting-vs-local.md', 'Chapters 3, 4'],
  ['production-alan-data-and-latency-queries.md', 'Chapters 8, 12'],
  ['local-alan-roadmap.md', 'Chapter 18'],
  ['tech_interview.md', 'Chapter 17'],
  ['reduce_latency.md', 'Chapter 12'],
  ['interview_ready.docx', 'Chapter 20'],
], [5200, 4500]));

// Parts and chapters
const FROM = process.env.FROM ? Number(process.env.FROM) : null;
if (FROM !== null) C.length = 0;
const PARTS = [
  [0, 'Part I', 'The big picture', 'What Alan is, how hiring works, and how the system is built'],
  [4, 'Part II', 'The brain', 'Before, during and after the interview'],
  [7, 'Part III', 'Data, prompts and models', 'How information is stored, cleaned, asked for and computed'],
  [11, 'Part IV', 'Making it fast, safe and human', 'Latency, integrity and voice'],
  [14, 'Part V', 'Engineering practice and the future', 'Testing, deployment, the tech round, the roadmap and responsibility'],
];
CH.forEach((ch, i) => {
  if (FROM !== null && i !== FROM) return;
  const part = PARTS.find((x) => x[0] === i);
  if (part) C.push(...partPage(`${part[1]}`, part[2], part[3]));
  C.push(para([run(`CHAPTER ${i + 1}`, { size: 20, bold: true, color: TEAL, spacing: 60 })], { pageBreak: true, after: 40 }));
  C.push(H(1, ch.title));
  C.push(para([run('In one sentence: ', { bold: true, color: NAVY }), run(ch.one, { italics: true })], { after: 200 }));
  C.push(...box('simple', null, [ch.simple]));
  C.push(...blocks(ch.blocks));
  if (ch.others?.length) C.push(...box('others', null, ch.others));
  if (ch.qs?.length) C.push(...box('check', null, ch.qs));
});

// Chapter 20: 60 questions
if (FROM === null || process.env.QA) {
C.push(...partPage('Part VI', 'Interview practice', 'Sixty questions with complete answers'));
C.push(para([run(`CHAPTER ${CH.length + 1}`, { size: 20, bold: true, color: TEAL, spacing: 60 })], { pageBreak: true, after: 40 }));
C.push(H(1, 'The 60 questions'));
C.push(p('Say the short answer first. Then expand with the detail, give the Alan example, and be ready for the follow-ups. Questions 1–50 are FAANG-level design and engineering questions; 51–60 are about local Alan.'));
let lastCat = '';
QA.forEach((q, i) => {
  if (q.cat !== lastCat) { C.push(H(2, q.cat)); lastCat = q.cat; }
  C.push(new Paragraph({ keepNext: true, spacing: { before: 220, after: 80 }, children: [run(`Q${i + 1}  `, { bold: true, color: TEAL, size: 24 }), run(q.q, { bold: true, size: 23, color: NAVY })] }));
  C.push(...box('key', 'Short answer', [q.short]));
  C.push(para([run('Detailed answer', { bold: true, color: NAVY })], { after: 40, keepNext: true }));
  C.push(...bullets(q.detail));
  if (q.alan?.length) { C.push(para([run('In Alan', { bold: true, color: TEAL })], { before: 80, after: 40, keepNext: true })); C.push(...bullets(q.alan)); }
  if (q.followups?.length) { C.push(para([run('Likely follow-ups', { bold: true, color: PURPLE })], { before: 80, after: 40, keepNext: true })); C.push(...bullets(q.followups)); }
  if (q.pitfalls?.length) { C.push(para([run('Pitfalls', { bold: true, color: RED })], { before: 80, after: 40, keepNext: true })); C.push(...bullets(q.pitfalls)); }
});

}
// Appendices
if (FROM === null) {
C.push(H(1, 'Appendix A: Glossary', { pageBreak: true }));
C.push(...table(['Term', 'Meaning'], [
  ['Claim', 'One checkable statement from the resume'], ['Plan / stage / branch', 'Interview structure written before the interview'],
  ['M0 / M1 / M4 / M5', 'Claim extraction / plan / per-turn evaluator / scoring'], ['M2, M3', 'Do not exist in the code'], ['M6', 'Planned specificity gate'],
  ['decideNext', 'Code that chooses the next question'], ['Hold', 'A special turn: silence, pause, answer-then-wait, closing'],
  ['Ack', 'The short acknowledgement before a question'], ['Tone gate', 'Removes filler and accusatory wording'],
  ['Tier 1/2/3', 'Rule tier, lightweight LLM tier, aggregate tier of the verdict'], ['Counter rules', 'Rules that escalate on integrity concerns'],
  ['Prefill / decode', 'Reading the prompt / writing the answer'], ['Prefix cache', 'Reuse of an unchanged prompt start'],
  ['MTP', 'Multi-token prediction for faster decoding'], ['MoE', 'Mixture of experts: few parameters active per token'],
  ['Parity test', 'Original and port run on the same input; outputs compared'], ['Fidelity mode', 'Proposed switch between production and improved behaviour'],
  ['Human → AI latency', 'End of candidate speech → Alan\'s first audio'],
], [2800, 6900]));
C.push(H(1, 'Appendix B: Key numbers', { pageBreak: true }));
C.push(...table(['Fact', 'Value', 'Label'], [
  ['Production Alan services', '88 files, ~32,000 lines TypeScript', 'Verified'], ['Alan tables', '28', 'Verified'], ['API routes', '54', 'Verified'],
  ['Domain stages', '17', 'Verified'], ['Deep-mode limits', '4 per claim, 11 per interview, 17 turns', 'Verified'],
  ['Identity thresholds', '0.92 / 0.82 / 0.68 / 0.50; ≥0.78 confidence lifts 4→5', 'Verified'],
  ['Local code', '~41,400 lines Python, ~11,600 lines TypeScript UI', 'Verified'], ['Local tests', '898 (~850 parity)', 'Verified'],
  ['Deviations fixed', '~150', 'Verified'], ['Local live turn', '21.6 s average', 'Measured'], ['Prefill hit / miss', '3–4 s / 23–31 s', 'Measured'],
  ['Tokens per 20-min interview', '~115k in / ~7k out', 'Estimate'], ['Cost per interview', '~$1', 'Estimate'],
], [3600, 4300, 1800]));
C.push(H(1, 'Appendix C: Decision log', { pageBreak: true }));
C.push(...table(['ID', 'Decision', 'Why'], [
  ['D1', 'Stand-in prompts + import script', 'Production prompts exist only in the production database'],
  ['D2–D10', 'FastAPI, SQLite, sync code, thread queue, React/antd, 1:1 file map, dicts, column names, one LLM client', 'Simplicity, fidelity, parallel work'],
  ['D11', 'Copy production bugs', '"Exactly like Alan"'], ['D12', 'No production database access by the assistant', 'Personal data; owner decides'],
  ['D13', 'Fidelity mode switch (proposal)', 'Keep parity and allow fixes'], ['D14', 'Ollama native API', '/v1 ignored num_ctx'],
  ['D15', 'Seed refreshes untouched prompts only', 'Fixes reach old installs; edits stay safe'], ['D16', 'Tone-gate lock', 'Python threads vs single-threaded Node'],
  ['D18', 'Never commit or push', 'Owner\'s rule'], ['D19', 'Strong model for M1/M5, fast for M4', 'Latency vs quality'], ['D20', 'Code is the evidence', 'Owner\'s feedback'],
], [1100, 4300, 4300]));
C.push(H(1, 'Appendix D: Where things are', { pageBreak: true }));
C.push(...table(['Path', 'What'], [
  ['vetting_engine/server/services/alan', 'Production Alan code (the evidence)'], ['Alan/backend/alan', 'Local Python backend'], ['Alan/frontend', 'Local React UI'],
  ['Alan/backend/prompts/defaults', '15 stand-in prompts'], ['Alan/backend/tests (+ parity/)', '898 tests'], ['Alan/tools/ts_parity', 'TypeScript parity harness'],
  ['Alan/PORTING.md', 'Porting rules and fidelity checklist'], ['Alan/docs/*', 'Comparison, production queries, roadmap, ER diagrams'],
  ['Alan/conversation/*', 'Session record, tech interview design, latency plan, interview_ready, this book'],
], [4300, 5400]));

}
// ── document ──────────────────────────────────────────────────────────────
const numbering = { config: [
  { reference: 'bul', levels: [{ level: 0, format: LevelFormat.BULLET, text: '•', alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 420, hanging: 260 } }, run: { color: TEAL } } }] },
  ...numCfg.map((ref) => ({ reference: ref, levels: [{ level: 0, format: LevelFormat.DECIMAL, text: '%1.', alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 420, hanging: 300 } }, run: { color: NAVY, bold: true } } }] })),
] };

const doc = new Document({
  creator: 'Aman Anand', title: 'Alan Design', description: 'A weekend study guide to the Alan AI interviewer',
  features: { updateFields: true },
  styles: { default: {
    document: { run: { font: FONT, size: 21, color: '222222' } },
    heading1: { run: { font: HFONT, size: 40, bold: true, color: NAVY } },
    heading2: { run: { font: HFONT, size: 28, bold: true, color: NAVY } },
    heading3: { run: { font: HFONT, size: 24, bold: true, color: '2E4A6B' } },
  } },
  numbering,
  sections: [{
    properties: { page: { margin: { top: 1080, bottom: 1080, left: 1080, right: 1080 } }, titlePage: true },
    headers: { default: new Header({ children: [para([run('Alan Design  ·  a weekend guide', { size: 16, color: '8A96A8' })], { align: AlignmentType.RIGHT, after: 0 })] }), first: new Header({ children: [] }) },
    footers: {
      default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER, children: [new TextRun({ children: [PageNumber.CURRENT], font: FONT, size: 18, color: '8A96A8' })] })] }),
      first: new Footer({ children: [] }),
    },
    children: C,
  }],
});
Packer.toBuffer(doc).then((buf) => { fs.writeFileSync(OUT, buf); console.log('wrote', OUT, (buf.length / 1e6).toFixed(1) + ' MB', 'chapters', CH.length + 1, 'figures', figNo, 'questions', QA.length); });
