type Entry = { value?: unknown; updated: number; pending?: Promise<unknown> };

const resources = new Map<string, Entry>();
export const pageState = new Map<string, unknown>();
const listeners = new Map<string, Set<() => void>>();

export function subscribeResource(path: string, listener: () => void) {
  const group = listeners.get(path) ?? new Set();
  listeners.set(path, group);
  group.add(listener);
  return () => {
    group.delete(listener);
    if (!group.size && listeners.get(path) === group) listeners.delete(path);
  };
}

export function clearSessionCache() {
  resources.clear();
  pageState.clear();
  listeners.clear();
}

export function cachedValue<T>(path: string): T | undefined {
  return resources.get(path)?.value as T | undefined;
}

export function cachedRequest<T>(path: string, load: () => Promise<T>): Promise<T> {
  const previous = resources.get(path);
  if (previous?.pending) return previous.pending as Promise<T>;
  if (previous && Date.now() - previous.updated < 30_000) return Promise.resolve(previous.value as T);
  if (resources.size >= 128 && !previous) {
    const oldest = resources.keys().next().value;
    if (oldest !== undefined) resources.delete(oldest);
  }
  const entry: Entry = { value: previous?.value, updated: 0 };
  const pending = load().then(value => {
    if (resources.get(path) === entry) {
      entry.value = value;
      entry.updated = Date.now();
    }
    return value;
  }).finally(() => { entry.pending = undefined; });
  entry.pending = pending;
  resources.set(path, entry);
  return pending;
}

export function invalidateResources(paths: readonly string[], keepValue = false) {
  for (const key of new Set([...resources.keys(), ...listeners.keys()])) {
    if (!paths.some(path => path.endsWith('/') ? key.startsWith(path) : key === path || key.startsWith(path + '?'))) continue;
    const existing = resources.get(key);
    if (keepValue && existing) resources.set(key, { value: existing.value, updated: 0 });
    else resources.delete(key);
    listeners.get(key)?.forEach(notify => notify());
  }
}
