import { ApiError, getAuth, loginAs, notifyAuthRequired, request, setAuth } from '@/api/client';
import type { LocalLoginResponse } from '@/api/types';

/** Who practises with Buddy: the signed-in person, or the shared practice account. */
export async function ensureCandidate() {
  const current = getAuth('candidate');
  if (current) return current;
  const admin = getAuth('admin');
  if (!admin) {
    try {
      return await loginAs({ email: 'practice@alan.local', admin: false }, 'candidate');
    } catch (e) {
      // This server wants a password (e.g. Buddy on the home network): open the sign-in page.
      if (e instanceof ApiError && e.status === 401) notifyAuthRequired('admin');
      throw e;
    }
  }

  const identity = await request<LocalLoginResponse>('POST', '/api/local/login', {
    body: { userId: admin.userId, admin: false },
    role: 'admin',
  });
  const candidate = { ...identity, email: admin.email, name: admin.name };
  setAuth(candidate, 'candidate');
  return candidate;
}
