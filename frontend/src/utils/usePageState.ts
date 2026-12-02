import { useEffect, useState } from 'react';
import { pageState } from '../api/cache';

export function usePageState<T>(key: string, initial: () => T) {
  const [value, setValue] = useState(() => pageState.has(key) ? pageState.get(key) as T : initial());
  useEffect(() => { pageState.set(key, value); }, [key, value]);
  return [value, setValue] as const;
}
