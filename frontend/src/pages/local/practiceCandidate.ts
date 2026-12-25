import { useEffect, useState } from 'react';
import {
  ApiError, fetchAuthDisabled, getAuth, loginAs, notifyAuthRequired, request, setAuth, type AuthInfo,
} from '@/api/client';
import type { LocalLoginResponse } from '@/api/types';

export interface ChosenProfile {
  userId: number;
  name: string;
  guest: boolean;
}

/** The profile picked at the top of the page. Nothing here = the person's own profile. */
const CHOSEN = 'alan.profile.chosen';
/** Whose profile "You" is in this browser, so that a new sign-in never lands on somebody else's. */
const MINE = 'alan.profile.mine';

/** Fired before a switch, so that open pages save what is not saved yet in the profile it belongs to. */
export const LEAVING_PROFILE = 'buddy-profile-leaving';
/** Fired when newer drafts or notes of the same profile arrived from the server. */
export const PROFILE_DATA = 'buddy-profile-data';

function stored<T>(key: string): T | null {
  try {
    return JSON.parse(localStorage.getItem(key) ?? 'null') as T | null;
  } catch {
    return null;
  }
}

function store(key: string, value: unknown) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* storage unavailable: the choice lasts as long as the sign-in */
  }
}

export const chosenProfile = () => stored<ChosenProfile>(CHOSEN);
export const myUserId = () => stored<number>(MINE);

/** A sign-in made here, not one from an invite or from the admin's "Start interview" (those carry another person's email). */
function looksLikeMine(auth: AuthInfo) {
  if (chosenProfile()?.userId === auth.userId) return false;
  return (!auth.email && !auth.name) || auth.email === getAuth('admin')?.email;
}

async function signInById(userId: number, extra: Partial<AuthInfo> = {}): Promise<AuthInfo> {
  // Sent with the admin token: a server with passwords lets only an admin open another profile.
  const identity = await request<LocalLoginResponse>('POST', '/api/local/login', { body: { userId, admin: false }, role: 'admin' });
  const auth: AuthInfo = { ...identity, ...extra };
  setAuth(auth, 'candidate');
  return auth;
}

async function signIn(): Promise<AuthInfo> {
  const chosen = chosenProfile();
  if (chosen) return signInById(chosen.userId, { name: chosen.name });
  const mine = myUserId();
  const admin = getAuth('admin');
  if (mine !== null) return signInById(mine, admin?.userId === mine ? { email: admin.email, name: admin.name } : {});
  let auth: AuthInfo;
  if (admin) {
    auth = await signInById(admin.userId, { email: admin.email, name: admin.name });
  } else {
    try {
      auth = await loginAs({ email: 'practice@alan.local', admin: false }, 'candidate');
    } catch (e) {
      // This server wants a password (e.g. Buddy on the home network): open the sign-in page.
      if (e instanceof ApiError && e.status === 401) notifyAuthRequired('admin');
      throw e;
    }
  }
  store(MINE, auth.userId);
  return auth;
}

let adminStart: Promise<unknown> | null = null;

/** The admin sign-in at the first start of the app. "You" waits for it, so that you are the same person every time. */
export function bootstrapAdmin(): void {
  if (getAuth('admin') || adminStart) return;
  adminStart = loginAs({ email: 'admin@alan.local', admin: true }, 'admin', { email: 'admin@alan.local' })
    .catch(() => {
      /* backend not up yet or auth disabled: token-less requests still work */
    })
    .finally(() => { adminStart = null; });
}

let signingIn: Promise<AuthInfo> | null = null;

/** Who practises with Buddy: the picked profile, else the signed-in person, or the shared practice account. */
export async function ensureCandidate(): Promise<AuthInfo> {
  const current = getAuth('candidate');
  if (current) {
    if (myUserId() === null && looksLikeMine(current)) store(MINE, current.userId);
    return current;
  }
  bootstrapAdmin();
  // Several parts of a page ask at the same moment: one sign-in is enough.
  signingIn ??= Promise.resolve(adminStart).then(signIn).finally(() => { signingIn = null; });
  return signingIn;
}

/** The same, for things that run by themselves: null instead of an error or the sign-in page. */
export async function candidateQuietly(): Promise<AuthInfo | null> {
  try {
    if (!getAuth('candidate') && !getAuth('admin') && (await fetchAuthDisabled()) !== true) return null;
    return await ensureCandidate();
  } catch {
    return null;
  }
}

/** Switch to a profile; null = back to "You". When the sign-in fails, everything stays as it was. */
export async function chooseProfile(profile: ChosenProfile | null): Promise<AuthInfo> {
  const before = chosenProfile();
  window.dispatchEvent(new Event(LEAVING_PROFILE));
  store(CHOSEN, profile);
  try {
    return await signIn();
  } catch (e) {
    store(CHOSEN, before);
    throw e;
  }
}

/** Is this sign-in the person's own or a picked profile (and not a candidate opened by an invite)? */
export const isOwnProfile = (userId: number) => userId === myUserId() || userId === chosenProfile()?.userId;

/** The signed-in candidate's id, kept up to date when somebody picks another profile here or in another tab. */
export function useCandidateId(): number | undefined {
  const [id, setId] = useState(() => getAuth('candidate')?.userId);
  useEffect(() => {
    const read = () => setId(getAuth('candidate')?.userId);
    read();
    window.addEventListener('buddy-auth-changed', read);
    window.addEventListener('storage', read);
    return () => {
      window.removeEventListener('buddy-auth-changed', read);
      window.removeEventListener('storage', read);
    };
  }, []);
  return id;
}

/** Goes up when the page shows another person's data than before. Used as a key, so that every open page starts fresh. */
export function useProfileVersion(): number {
  const [version, setVersion] = useState(0);
  useEffect(() => {
    let last = getAuth('candidate')?.userId;
    const again = () => setVersion((n) => n + 1);
    const check = () => {
      const now = getAuth('candidate')?.userId;
      // No candidate for a moment: an expired sign-in is being renewed.
      if (now === undefined || now === last) return;
      if (last !== undefined) again();
      last = now;
    };
    window.addEventListener('buddy-auth-changed', check);
    window.addEventListener('storage', check);
    window.addEventListener(PROFILE_DATA, again);
    return () => {
      window.removeEventListener('buddy-auth-changed', check);
      window.removeEventListener('storage', check);
      window.removeEventListener(PROFILE_DATA, again);
    };
  }, []);
  return version;
}
