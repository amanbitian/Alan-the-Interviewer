// The Google Calendar link: right time in UTC, right length, and the way back to the interview.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { build } from 'vite';

const root = fileURLToPath(new URL('..', import.meta.url));
const out = await build({
  root, logLevel: 'silent', configFile: false,
  build: { write: false, minify: false, lib: { entry: 'src/lib/googleCalendar.ts', formats: ['es'] } },
});
const { googleCalendarUrl } = await import(`data:text/javascript;base64,${Buffer.from(out[0].output[0].code).toString('base64')}`);
const event = { title: 'AI engineer & RAG', startAt: '2026-12-31T23:30:00+05:30', minutes: 45, sessionId: 'abc-1' };

test('the event has the start and end in UTC', () => {
  const url = new URL(googleCalendarUrl(event, 'https://interviewbuddy.local'));
  assert.equal(url.origin + url.pathname, 'https://calendar.google.com/calendar/render');
  assert.equal(url.searchParams.get('action'), 'TEMPLATE');
  assert.equal(url.searchParams.get('dates'), '20261231T180000Z/20261231T184500Z');
  assert.equal(url.searchParams.get('text'), 'Interview with Buddy: AI engineer & RAG');
});

test('the note links back, and says when the link only works here', () => {
  const note = (origin) => new URL(googleCalendarUrl(event, origin)).searchParams.get('details');
  assert.match(note('https://interviewbuddy.local'), /https:\/\/interviewbuddy\.local\/interview\/mock\/abc-1/);
  assert.doesNotMatch(note('https://interviewbuddy.local'), /only|computer Buddy runs on/);
  assert.match(note('http://127.0.0.1'), /works on the computer Buddy runs on/);
});
