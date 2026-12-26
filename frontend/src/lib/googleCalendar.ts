import dayjs from 'dayjs';

export interface CalendarEvent {
  title: string;
  /** Start in ISO form, with its time zone. */
  startAt: string;
  minutes: number;
  sessionId: string;
}

const stamp = (time: dayjs.Dayjs) => time.toISOString().replace(/[-:]|\.\d{3}/g, '');

/**
 * A link that opens Google Calendar with the interview filled in. The person looks at it there and saves it, so Buddy
 * needs no Google account and never sees the calendar.
 */
export function googleCalendarUrl({ title, startAt, minutes, sessionId }: CalendarEvent, origin = window.location.origin): string {
  const start = dayjs(startAt);
  const onlyHere = /\/\/(localhost|127\.|\[::1\])/.test(origin);
  const details = [
    `Open the interview: ${origin}/interview/mock/${sessionId}`,
    'You can join from 10 minutes before the start until 15 minutes after it.',
    onlyHere ? 'The link works on the computer Buddy runs on.' : '',
  ].filter(Boolean).join('\n');
  return `https://calendar.google.com/calendar/render?${new URLSearchParams({
    action: 'TEMPLATE',
    text: `Interview with Buddy: ${title}`,
    dates: `${stamp(start)}/${stamp(start.add(minutes, 'minute'))}`,
    details,
  })}`;
}
