import { useEffect } from 'react';
import { coachApi } from '@/api/coach';
import { useFeature } from '@/lib/features';

/** The server takes a minute or less as only a look. */
const COUNTS_AFTER_SECONDS = 120;

/** Tells the skill map that a lesson was read: after two minutes on the page, once for each visit. */
export function useLessonRead(page: string | undefined) {
  const memory = useFeature('memory');
  useEffect(() => {
    if (!page || !memory) return undefined;
    let seconds = 0;
    const tick = window.setInterval(() => {
      if (document.visibilityState === 'visible') seconds += 1;
      if (seconds !== COUNTS_AFTER_SECONDS) return;
      window.clearInterval(tick);
      // A lost note about a lesson is not worth an error message.
      coachApi.lessonRead(page, COUNTS_AFTER_SECONDS / 60).catch(() => undefined);
    }, 1000);
    return () => window.clearInterval(tick);
  }, [page, memory]);
}
