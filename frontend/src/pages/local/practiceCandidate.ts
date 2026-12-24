import { getAuth, loginAs, request, setAuth } from '@/api/client';
import type { LocalLoginResponse } from '@/api/types';

/** Who practises with Buddy: the signed-in person, or the shared practice account. */
export async function ensureCandidate() {
  const current = getAuth('candidate');
  if (current) return current;
  const admin = getAuth('admin');
  if (!admin) return loginAs({ email: 'practice@alan.local', admin: false }, 'candidate');

  const identity = await request<LocalLoginResponse>('POST', '/api/local/login', {
    body: { userId: admin.userId, admin: false },
    role: 'admin',
  });
  const candidate = { ...identity, email: admin.email, name: admin.name };
  setAuth(candidate, 'candidate');
  return candidate;
}
