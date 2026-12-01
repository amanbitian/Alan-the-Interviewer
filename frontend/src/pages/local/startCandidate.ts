import { loginAs } from '@/api/client';
import type { LocalCandidate } from '@/api/types';

/**
 * Logs in as the candidate (POST /api/local/login {userId}) — stored as the
 * *candidate* identity so the admin console keeps its own token — and returns
 * the candidate-flow URL for the track challenge.
 */
export async function startAsCandidate(
  userId: number,
  trackChallengeId: number,
  candidate?: Pick<LocalCandidate, 'email' | 'fullName'> | null
): Promise<string> {
  await loginAs({ userId }, 'candidate', {
    email: candidate?.email,
    name: candidate?.fullName,
  });
  return `/interview/${trackChallengeId}`;
}
