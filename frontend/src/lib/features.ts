/** Which feature switches are on (Admin → Feature switches). */
import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import type { FeatureKey } from '@/api/types';

export const FEATURES_KEY = ['features-on'];

/** Undefined until known, and when the server is older than the switches. */
export function useFeature(key: FeatureKey): boolean | undefined {
  const { data, isError } = useQuery(FEATURES_KEY, api.featuresOn, { staleTime: 30_000, retry: false });
  return isError ? false : data?.[key];
}
